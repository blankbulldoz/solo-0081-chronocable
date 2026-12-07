"""Run a bounded public HTTP workflow against temporary instance storage."""
import argparse
import csv
import io
import json
import threading
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from chronocable.canonical import digest
from chronocable.compare import acquisition_segments, resolve_reference
from chronocable.paths import EXAMPLES_DIR
from chronocable.server import Server
from chronocable.service import Service
from chronocable.store import Store

TICKS = [1, 4, 8, 13, 17, 23, 24, 25, 29, 34, 40, 45]


@contextmanager
def instance(path):
    with Server(('127.0.0.1', 0), Service(Store(path))) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


def request(base, path, params=None, body=None, expected=200, csv_body=False):
    url = f'{base}/api/{path}'
    if params:
        url += '?' + urlencode(params)
    req = Request(url, data=None if body is None else json.dumps(body).encode(),
                  headers={'Content-Type': 'application/json'})
    try:
        response = urlopen(req, timeout=5)
    except HTTPError as exc:
        response = exc
    with response:
        value = response.read().decode()
        if response.status != expected:
            raise RuntimeError(f'{path} returned {response.status}, expected {expected}: {value[:400]}')
        return value if csv_body else json.loads(value)


def observe_two_side(base):
    """两份录制、不同采样间距、一侧锁定附近漏采的端到端核对。"""
    scenario = json.loads((EXAMPLES_DIR / 'two-side-scenario.json').read_text(encoding='utf-8'))
    recordings = {
        name: json.loads((EXAMPLES_DIR / f'side-{name}.json').read_text(encoding='utf-8'))
        for name in ('west', 'east')
    }
    served = request(base, 'two-side-example')
    assert set(served['recordings']) == {'west', 'east'}
    assert served['scenario']['checks'] == scenario['checks']

    ids = {name: request(base, 'captures', body=recordings[name])['id'] for name in recordings}
    file_ids = {f'side-{name}.json': key for name, key in ids.items()}
    left_cap = file_ids[scenario['sides']['left']['recording']]
    right_cap = file_ids[scenario['sides']['right']['recording']]

    def side_body(side_name, capture_id):
        spec = scenario['sides'][side_name]
        return {'capture': capture_id, 'ticks': spec['ticks'], 'policy': spec['policy'],
                'shift': spec['shift'], 'gaps': spec['gaps']}

    body = {'checks': scenario['checks'], 'max_age': scenario['max_age'],
            'sides': {'left': side_body('left', left_cap), 'right': side_body('right', right_cap)}}
    result = request(base, 'compare-sides', body=body)
    assert result['summary'] == {'check_count': 29, 'comparable_count': 19,
                                 'incomparable_count': 10, 'divergent_count': 10}, result['summary']

    first = result['first_divergence']
    assert first['at'] == 6 and first['index'] == 3 and first['kinds'] == ['state', 'interval']
    assert first['left'] == {'ref_at': 4, 'common_at': 4, 'age': 2, 'state': 'locked',
                             'interval_x2': [-22, 22]}
    assert first['right']['ref_at'] == 0 and first['right']['state'] == 'acquiring'
    assert first['right']['interval_x2'] is None
    assert result['divergence_ranges'] == [
        {'start_at': 6, 'end_at': 24, 'count': 10, 'indexes': list(range(3, 13))}]

    ranges = result['incomparable_ranges']
    assert ranges[0] == {'start_at': 0, 'end_at': 4, 'count': 3, 'indexes': [0, 1, 2],
                         'sides': ['right'], 'reasons': ['outside_domain'],
                         'reason_labels': ['检查位置超出该侧录制的原生刻度范围']}
    assert ranges[1]['start_at'] == 32 and ranges[1]['end_at'] == 44
    assert ranges[1]['sides'] == ['right']
    assert set(ranges[1]['reasons']) == {'crosses_gap', 'in_gap'}

    rows = {row['at']: row for row in result['rows']}
    assert rows[32]['right']['reason'] == 'in_gap'
    assert rows[32]['right']['gap'] == {'start': 26, 'end': 34}
    assert rows[42]['right']['reason'] == 'crosses_gap'
    assert rows[42]['right']['ref_at'] == 20
    assert rows[46]['comparable'] and rows[46]['right']['ref_at'] == 40
    assert rows[46]['right']['state'] == 'locked'
    assert rows[56]['comparable'] and rows[56]['left']['ref_at'] == 52
    assert rows[56]['right']['ref_at'] == 50
    for row in result['rows']:
        for name in ('left', 'right'):
            ref = row[name]
            if ref.get('ok'):
                assert ref['age'] == row['at'] - ref['common_at']
                assert ref['common_at'] == ref['ref_at'] + result['sides'][name]['shift']

    run_ids = {name: result['sides'][name]['run'] for name in ('left', 'right')}

    # 补充（甚至加密到逐刻度的）公共检查刻度只进入对齐层，不改变任一侧回放指纹。
    sparse = {'checks': [6, 26, 46], 'max_age': 12,
              'sides': {'left': side_body('left', left_cap), 'right': side_body('right', right_cap)}}
    sparse_result = request(base, 'compare-sides', body=sparse)
    assert {n: sparse_result['sides'][n]['run'] for n in ('left', 'right')} == run_ids
    dense = json.loads(json.dumps(body))
    dense['checks'] = list(range(0, 57))
    dense_result = request(base, 'compare-sides', body=dense)
    assert {n: dense_result['sides'][n]['run'] for n in ('left', 'right')} == run_ids

    # 两侧回放与独立 /api/replay 完全一致，状态轨迹只由各自原生刻度推进。
    for side_name, cap, spec_name in (('left', left_cap, 'left'), ('right', right_cap, 'right')):
        spec = scenario['sides'][spec_name]
        replay = request(base, 'replay',
                         body={'capture': cap, 'ticks': spec['ticks'], 'policy': spec['policy']})
        assert replay['id'] == run_ids[side_name]
        stored = request(base, 'run', {'id': run_ids[side_name]})
        assert stored['frames'] == replay['frames']

    west_run = request(base, 'run', {'id': run_ids['left']})
    east_run = request(base, 'run', {'id': run_ids['right']})
    assert [frame['at'] for frame in west_run['frames']][:3] == [0, 4, 8]
    assert [frame['state'] for frame in west_run['frames'][:3]] == ['acquiring', 'locked', 'locked']
    assert all(frame['state'] == 'locked' for frame in west_run['frames'][1:])
    assert [frame['at'] for frame in east_run['frames']] == [0, 10, 20, 40, 50]
    assert [frame['state'] for frame in east_run['frames']] == [
        'acquiring', 'acquiring', 'locked', 'locked', 'locked']

    # 最大引用年龄：c=14 时东乙引用刻度 0，年龄 8 > 3，记 too_old；甲侧年龄 2 仍可比。
    aged = request(base, 'compare-sides', body={
        'checks': [14], 'max_age': 3,
        'sides': {'left': side_body('left', left_cap), 'right': side_body('right', right_cap)}})
    aged_row = aged['rows'][0]
    assert not aged_row['comparable']
    assert aged_row['left']['ok'] and aged_row['left']['ref_at'] == 12 and aged_row['left']['age'] == 2
    assert not aged_row['right']['ok'] and aged_row['right']['reason'] == 'too_old'
    assert aged_row['right']['ref_at'] == 0 and aged_row['right']['age'] == 8

    # 对齐核心对其余原因码的直接覆盖。
    west_side = {'frames': west_run['frames'], 'gaps': [],
                 'segments': acquisition_segments(56, []), 'shift': 0, 'horizon': 56}
    ref = resolve_reference(west_side, 10, 12)
    assert ref['ok'] and ref['ref_at'] == 8 and ref['age'] == 2
    synthetic_frame = {'at': 20, 'state': 'locked', 'streak': 2, 'interval_x2': [0, 0],
                       'anchor': None, 'anchor_age': 0, 'candidate': {'status': 'consensus'}}
    synthetic = {'frames': [synthetic_frame], 'gaps': [],
                 'segments': acquisition_segments(100, []), 'shift': 0, 'horizon': 100}
    assert resolve_reference(synthetic, 10, 5)['reason'] == 'no_reference'
    assert resolve_reference(synthetic, -5, 5)['reason'] == 'outside_domain'
    gapped = {'frames': east_run['frames'], 'gaps': [{'start': 26, 'end': 34}],
              'segments': acquisition_segments(60, [{'start': 26, 'end': 34}]),
              'shift': 6, 'horizon': 60}
    assert resolve_reference(gapped, 36, 12)['reason'] == 'in_gap'
    assert resolve_reference(gapped, 42, 12)['reason'] == 'crosses_gap'

    # 请求合同：缺字段与非递增检查刻度均拒绝。
    request(base, 'compare-sides', body={'checks': [1], 'max_age': 5}, expected=400)
    bad_checks = json.loads(json.dumps(body))
    bad_checks['checks'] = [5, 5]
    request(base, 'compare-sides', body=bad_checks, expected=400)
    return ('两份录制按各自原生刻度推进；密采样甲侧刻度 4 锁定、疏采样漏采的乙侧刻度 20 锁定；'
            '首歧见于公共刻度 6，缺口 [32,44] 公共区间不可比，补充检查不改变两侧锁定轨迹')


def observe(workflow, root, base):
    source = request(base, 'example')
    policy = request(base, 'defaults')
    capture = request(base, 'captures', body=source)['id']
    args = {'capture': capture, 'ticks': TICKS, 'policy': policy}
    source_args = {'capture': capture, 'at': 4}
    if workflow == 'ingest':
        source['exchanges'].reverse()
        duplicate = request(base, 'captures', body=source)
        assert duplicate['id'] == capture
        source['exchanges'].append(source['exchanges'][0])
        request(base, 'captures', body=source, expected=400)
        assert len(request(base, 'captures')) == 1
        return '乱序导入复用内容地址；重复交换拒绝写入录制库'
    if workflow == 'estimate':
        read = lambda id: request(base, 'exchange', {'capture': capture, 'exchange': id})['measurement']
        assert read('reed-1') == {'status': 'usable', 'delay_x2': 12, 'offset_x2': 24, 'interval_x2': [16, 32]}
        assert read('mole-11')['offset_x2'] is None and read('buoy-12')['status'] == 'negative_delay'
        return '四时间戳偏移 12 μs；未响应及负往返延时分别留证'
    if workflow == 'source':
        current = request(base, 'source', {**source_args, 'peer': 'reed'})
        expired = request(base, 'source', {**source_args, 'peer': 'reed', 'at': 13})
        assert current['chosen']['id'] == 'reed-4' and expired['chosen'] is None
        assert any(row['id'] == 'reed-4' and row['status'] == 'stale' for row in expired['window'])
        return '同往返延时时采用更新交换；年龄等于上限退出资格'
    if workflow == 'agree':
        current = request(base, 'decision', source_args)
        strict = request(base, 'decision', {**source_args, 'policy': json.dumps({**policy, 'quorum': 3})})
        point = request(base, 'decision', {**source_args, 'at': 24})
        assert current['interval_x2'] == [18, 34] and current['votes'] == 2
        assert strict['status'] == 'insufficient' and strict['interval_x2'] is None
        assert point['interval_x2'] == [0, 0]
        return '相关域去重后共识 [9,17] μs；零宽闭区间有效'
    if workflow == 'compare':
        request(base, 'compare', body={'capture': capture, 'ticks': [46], 'left': policy, 'right': policy}, expected=400)
        result = request(base, 'compare', body={'capture': capture, 'ticks': TICKS,
                                               'left': policy, 'right': {**policy, 'hold': 3}})
        edge = result['frames'][3]
        assert edge['at'] == 13 and edge['left']['state'] == 'holding' and edge['right']['state'] == 'unsynchronized'
        assert not edge['candidate_changed'] and edge['output_changed']
        return '固定输入下候选一致，保持策略造成刻度 13 的授时差异'
    if workflow == 'twoside':
        return observe_two_side(base)
    run = request(base, 'replay', body=args)
    run_args = {'run': run['id']}
    frames = {frame['at']: frame for frame in run['frames']}
    if workflow == 'replay':
        assert [frames[at]['state'] for at in (1, 4, 13, 23, 24, 25)] == [
            'acquiring', 'locked', 'holding', 'unsynchronized', 'acquiring', 'locked']
        assert frames[13]['interval_x2'] == [0, 52]
        request(base, 'replay', body={**args, 'ticks': [4, 4]}, expected=400)
        return '获取 → 锁定 → 保持 → 失步 → 重新锁定'
    if workflow == 'explain':
        data = request(base, 'evidence', {**run_args, 'at': 13})
        assert data['frame']['anchor']['at'] == 8 and not data['frame']['candidate']['contributors']
        assert {item['exchange']['id'] for item in data['anchor_exchanges']} == {'reed-4', 'mole-4', 'ford-4'}
        request(base, 'evidence', {**run_args, 'at': 14}, expected=404)
        return '保持读取旧锚点而非当轮样本；缺失刻度返回 404'
    if workflow == 'outage':
        spans = request(base, 'gaps', run_args)
        assert spans[0]['began_at'] == 13 and spans[0]['recovered_at'] == 25
        assert spans[-1]['right_censored'] and spans[-1]['recovered_at'] is None
        return '一个失锁段重新锁定；最终失锁段未恢复'
    if workflow == 'handoff':
        stable = request(base, 'replay', body={**args, 'ticks': [24], 'policy': {**policy, 'acquire': 1}})
        point = request(base, 'report', {'run': stable['id']}, csv_body=True)
        assert next(csv.DictReader(io.StringIO(point)))['lower_x2'] == '0'
        report = request(base, 'report', run_args, csv_body=True)
        rows = list(csv.DictReader(io.StringIO(report)))
        assert len(rows) == len(TICKS) and rows[0]['lower_x2'] == '' and rows[-1]['replay'] == run['id']
        return '零偏移输出数值 0，无授时界保留空值，并携带回放指纹'
    frozen = request(base, 'bundle', run_args)
    if workflow == 'seal':
        assert frozen['digest'] == digest({k: v for k, v in frozen.items() if k != 'digest'})
        assert frozen['replay']['result_digest'] == digest(run['frames'])
        request(base, 'bundle', {'run': '0' * 64}, expected=404)
        return '录制、策略和结果均进入封存摘要；未知回放不可封存'
    if workflow == 'restore':
        with instance(root / 'receiver.sqlite3') as receiver:
            changed = json.loads(json.dumps(frozen))
            changed['replay']['frames'][0]['streak'] = 999
            changed['digest'] = digest({k: v for k, v in changed.items() if k != 'digest'})
            request(receiver, 'verify', body=changed, expected=400)
            assert request(receiver, 'captures') == []
            restored = request(receiver, 'verify', body=frozen)
            assert restored['result_digest'] == run['result_digest']
            assert request(receiver, 'run', {'id': restored['replay']}) == run
        return '篡改件自带有效摘要仍未写入录制库；原件在空实例获得相同结果'
    raise ValueError(f'unknown workflow: {workflow}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workflow')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='chronocable-observe-') as name:
        root = Path(name)
        with instance(root / 'origin.sqlite3') as base:
            print(observe(args.workflow, root, base))


if __name__ == '__main__':
    main()
