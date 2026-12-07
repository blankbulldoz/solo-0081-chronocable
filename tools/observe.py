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
EXTEND_TICKS = [1, 2, 6, 8, 10, 20, 24, 25]
EXTEND_BASE = 10_000_000
EXTEND_HALF = 400


def extend_recording():
    """构造覆盖单峰延续、端点相接、双峰命中与过期的合成录制。"""
    peers = [
        {'id': 'alpha', 'label': '甲北一', 'upstream': 'north', 'link': 'west'},
        {'id': 'bravo', 'label': '乙北二', 'upstream': 'north', 'link': 'east'},
        {'id': 'cedar', 'label': '丙南一', 'upstream': 'south', 'link': 'west'},
        {'id': 'delta', 'label': '丁南二', 'upstream': 'south', 'link': 'east'},
    ]
    ids = [peer['id'] for peer in peers]

    def reply(exid, source, at, center):
        # 统一延时的 x2 闭区间 [center-400, center+400]，保证选择器取最新样本
        lo, hi = center - EXTEND_HALF, center + EXTEND_HALF
        carry = hi % 2
        delay = (hi - lo) // 2
        forward = (hi - carry) // 2
        t1, t4 = EXTEND_BASE, EXTEND_BASE + delay
        t2, t3 = t1 + forward, t1 + forward + carry
        return {'id': exid, 'source': source, 'at': at, 'status': 'reply',
                't1': t1, 't2': t2, 't3': t3, 't4': t4, 'upstream_error': 0}

    consensus = [1400, 1420, 1380, 1410]
    single = [1200, 2300, 1240, 2340]
    touch = [400, 2222, 440, 2222]
    both = [1200, 2100, 1240, 2140]

    def centers(at):
        if at in (1, 2, 24, 25):
            return consensus
        if at == 6:
            return single
        if at == 8:
            return touch
        if at == 10:
            return both
        return single

    exchanges = []
    for at in range(1, 26):
        for peer, center in zip(ids, centers(at)):
            exchanges.append(reply(f'{peer}-{at}', peer, at, center))
    return {'format': 1, 'label': '分歧延续合成录制', 'horizon': 30,
            'peers': peers, 'exchanges': exchanges}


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
    if workflow == 'extend':
        extended = {**policy, 'extend': True}
        strict = {**policy, 'extend': False}
        capture = request(base, 'captures', body=extend_recording())['id']
        on_run = request(base, 'replay', body={'capture': capture, 'ticks': EXTEND_TICKS, 'policy': extended})
        off_run = request(base, 'replay', body={'capture': capture, 'ticks': EXTEND_TICKS, 'policy': strict})
        on = {frame['at']: frame for frame in on_run['frames']}
        off = {frame['at']: frame for frame in off_run['frames']}

        # 先按原获取规则建立锚点：两帧共识后锁定
        assert [on[1]['state'], on[2]['state']] == ['acquiring', 'locked']
        anchor = on[2]['anchor']
        assert anchor['at'] == 2 and on[2]['interval_x2'] == [1000, 1810]

        # 刻度 6：单峰延续，沿用旧锚点的过期刻度，实际区间是扩张锚点与命中峰的交集
        frame = on[6]
        cont = frame['continuation']
        assert frame['state'] == 'holding' and frame['anchor']['at'] == 2 and frame['streak'] == 0
        assert cont['held_anchor_x2'] == [992, 1818] and cont['peak_x2'] == [840, 1600]
        assert frame['interval_x2'] == [992, 1600] == cont['actual_x2']
        assert len(cont['contributors']) == 2 and frame['candidate']['status'] == 'ambiguous'
        # 关闭开关时同帧退回普通保持，没有延续记录
        assert off[6]['continuation'] is None and off[6]['interval_x2'] == [992, 1818]

        # 刻度 8：仅端点相接也算命中，交集是单点
        touch = on[8]
        assert touch['state'] == 'holding' and touch['interval_x2'] == [1822, 1822]
        assert touch['continuation']['actual_x2'] == [1822, 1822]
        assert touch['continuation']['peak_x2'] == [1822, 2622]
        assert off[8]['interval_x2'] == [988, 1822]

        # 刻度 10：扩张后同时碰到两个峰，拒绝延续，退回普通保持
        double = on[10]
        assert double['state'] == 'holding' and double['continuation'] is None
        assert double['interval_x2'] == [984, 1826]

        # 刻度 20：旧锚点过期，继续走原规则失步，不能靠分歧续期
        expired = on[20]
        assert expired['state'] == 'unsynchronized' and expired['interval_x2'] is None
        assert expired['continuation'] is None and expired['anchor']['at'] == 2

        # 随后普通共识按原获取门槛重新建立锚点
        assert [on[24]['state'], on[25]['state']] == ['acquiring', 'locked']
        assert on[24]['streak'] == 1 and on[25]['anchor']['at'] == 25
        assert on[25]['interval_x2'] == [1000, 1810]

        # 证据页能复现原峰、筛选旧锚与延续交换；CSV 明细保留延续区间
        proof = request(base, 'evidence', {'run': on_run['id'], 'at': 6})
        assert proof['frame']['candidate']['peaks_x2'] == [[840, 1600], [1940, 2700]]
        assert {item['exchange']['id'] for item in proof['continuation_exchanges']} == {'alpha-6', 'cedar-6'}
        assert {item['exchange']['id'] for item in proof['anchor_exchanges']} == {
            'alpha-2', 'bravo-2', 'cedar-2', 'delta-2'}
        report = request(base, 'report', {'run': on_run['id']}, csv_body=True)
        rows = list(csv.DictReader(io.StringIO(report)))
        line = next(row for row in rows if row['tick'] == '6')
        assert line['continuation_x2'] == '992|1600' and line['held_anchor_x2'] == '992|1818'
        assert line['continuation_sources'] == 'alpha|cedar'

        # 复核件可独立重放并得到相同结果
        bundle = request(base, 'bundle', {'run': on_run['id']})
        restored = request(base, 'verify', body=bundle)
        assert restored['result_digest'] == on_run['result_digest']
        return '分歧延续覆盖单峰、端点相接、双峰拒绝与过期，并按原规则重新获取'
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
