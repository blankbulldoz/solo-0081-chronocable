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
    if workflow == 'calibrate':
        east = {'id': 'east-a', 'link': 'east', 'from': 0, 'until': 10, 'forward': [3, 6], 'reverse': [3, 6]}
        body = {'capture': capture, 'ticks': TICKS, 'policy': policy}
        # 收紧：标定后共识与生效锚点收窄，有效期外沿用现有界
        result = request(base, 'calibrate', body={**body, 'calibrations': [east]})
        frames = {row['at']: row for row in result['frames']}
        assert frames[4]['left']['candidate']['interval_x2'] == [18, 34]
        assert frames[4]['right']['candidate']['interval_x2'] == [24, 32] and frames[4]['candidate_changed']
        assert frames[13]['output_changed'] and frames[13]['right']['interval_x2'] == [6, 50]
        assert not frames[24]['candidate_changed']
        tightened = frames[4]['right']['candidate']['calibration']['tightened']
        assert {item['exchange'] for item in tightened} == {'ford-4', 'mole-4'}
        solo = request(base, 'replay', body={**body, 'calibrations': [east]})
        assert solo['id'] == result['calibrated'] != result['plain']
        data = request(base, 'evidence', {'run': result['calibrated'], 'at': 13})
        assert data['frame']['anchor']['at'] == 8
        assert {item['exchange']['id'] for item in data['anchor_exchanges']} == {'reed-4', 'ford-4', 'mole-4'}
        # 混合：冲突样本不投票、不改选同来源次优，其余收紧同时生效
        mixed = [east,
                 {'id': 'west-a', 'link': 'west', 'from': 0, 'until': 10, 'forward': [2, 4], 'reverse': [2, 4]},
                 {'id': 'west-b', 'link': 'west', 'from': 0, 'until': 10, 'forward': [0, 1], 'reverse': [4, 6]}]
        result = request(base, 'calibrate', body={**body, 'calibrations': mixed})
        frames = {row['at']: row for row in result['frames']}
        candidate = frames[4]['right']['candidate']
        assert candidate['interval_x2'] == [24, 28] and candidate['votes'] == 2
        assert {w['exchange'] for w in candidate['witnesses']} == {'ford-4', 'mole-4', 'buoy-4'}
        conflict = candidate['calibration']['conflicts'][0]
        assert conflict['exchange'] == 'reed-4' and conflict['calibrations'] == ['west-a', 'west-b']
        assert conflict['clash']['kind'] == 'between' and conflict['clash']['calibration'] == 'west-b'
        data = request(base, 'evidence', {'run': result['calibrated'], 'at': 4})
        reed = next(view for view in data['sources'] if view['peer']['id'] == 'reed')
        assert reed['chosen']['id'] == 'reed-4' and reed['chosen']['interval_x2'] is None
        assert reed['chosen']['calibration']['status'] == 'conflict'
        frozen = request(base, 'bundle', {'run': result['calibrated']})
        with instance(root / 'calibrated.sqlite3') as receiver:
            restored = request(receiver, 'verify', body=frozen)
            assert restored['replay'] == result['calibrated']
        # 矛盾标定使共识崩塌：轨迹状态与生效锚点改变
        collapse = [east, {'id': 'east-d', 'link': 'east', 'from': 0, 'until': 10, 'forward': [6, 8], 'reverse': [0, 2]}]
        result = request(base, 'calibrate', body={**body, 'calibrations': collapse})
        frames = {row['at']: row for row in result['frames']}
        assert frames[4]['left']['state'] == 'locked' and frames[4]['right']['state'] == 'seeking'
        assert frames[13]['left']['state'] == 'holding' and frames[13]['right']['state'] == 'seeking'
        exchanges = {item['exchange'] for item in frames[4]['right']['candidate']['calibration']['conflicts']}
        assert exchanges == {'ford-4', 'mole-4'}
        # 有效期左闭右开：按交换收集刻度选择生效标定
        boundary = [
            {'id': 'east-lo', 'link': 'east', 'from': 0, 'until': 4, 'forward': [3, 6], 'reverse': [3, 6]},
            {'id': 'east-hi', 'link': 'east', 'from': 4, 'until': 10, 'forward': [4, 7], 'reverse': [4, 7]},
        ]
        result = request(base, 'calibrate', body={**body, 'calibrations': boundary})
        frames = {row['at']: row for row in result['frames']}
        assert frames[1]['right']['candidate']['interval_x2'] == [24, 32]
        assert frames[4]['right']['candidate']['interval_x2'] == [26, 30]
        applied = lambda at: {cal for item in frames[at]['right']['candidate']['calibration']['tightened']
                              for cal in item['calibrations']}
        assert applied(1) == {'east-lo'} and applied(4) == {'east-hi'}
        request(base, 'calibrate', body={**body, 'calibrations': [{**east, 'link': 'nowhere'}]}, expected=400)
        request(base, 'calibrate', body={**body, 'calibrations': [{**east, 'until': 0}]}, expected=400)
        request(base, 'calibrate', body={**body, 'calibrations': [{**east, 'forward': [6, 3]}]}, expected=400)
        request(base, 'replay', body={**body, 'calibrations': []}, expected=400)
        return '标定收紧、冲突与有效期边界均可复算；冲突样本不投票且不改选'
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
