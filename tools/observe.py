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

# A paired fixture for the window-access demo.  Tick 2 carries four replies
# of source ``a`` at the same collected tick (ordered by exchange ID inside
# the window), and source ``b`` has samples at ticks 1 and 2 so its
# representative crosses the freshness limit exactly at tick 5 (age == fresh).
NEAR = {
    'format': 1, 'label': '窗口访问演示', 'horizon': 5,
    'peers': [
        {'id': 'a', 'label': '甲', 'upstream': 'u1', 'link': 'l1'},
        {'id': 'b', 'label': '乙', 'upstream': 'u2', 'link': 'l2'},
    ],
    'exchanges': [
        {'id': 'a-1', 'source': 'a', 'at': 1, 'status': 'timeout'},
        {'id': 'a-2a', 'source': 'a', 'at': 2, 'status': 'reply', 't1': 0, 't2': 10, 't3': 12, 't4': 2, 'upstream_error': 0},
        {'id': 'a-2b', 'source': 'a', 'at': 2, 'status': 'reply', 't1': 0, 't2': 12, 't3': 14, 't4': 4, 'upstream_error': 0},
        {'id': 'a-2c', 'source': 'a', 'at': 2, 'status': 'reply', 't1': 0, 't2': 10, 't3': 12, 't4': 2, 'upstream_error': 0},
        {'id': 'a-2d', 'source': 'a', 'at': 2, 'status': 'reply', 't1': 0, 't2': 15, 't3': 17, 't4': 2, 'upstream_error': 0},
        {'id': 'a-3', 'source': 'a', 'at': 3, 'status': 'reply', 't1': 0, 't2': 10, 't3': 12, 't4': 2, 'upstream_error': 0},
        {'id': 'b-1', 'source': 'b', 'at': 1, 'status': 'reply', 't1': 0, 't2': 10, 't3': 12, 't4': 2, 'upstream_error': 0},
        {'id': 'b-2', 'source': 'b', 'at': 2, 'status': 'reply', 't1': 0, 't2': 10, 't3': 12, 't4': 2, 'upstream_error': 0},
    ],
}
NEAR_TICKS = [1, 2, 3, 5]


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
    if workflow == 'windows':
        return observe_windows(root, base)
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


def observe_windows(root, base):
    """Exercise one shared access layer through ordered and arbitrary modes."""
    from chronocable.indexing import RecordingIndex
    from chronocable.policy import policy
    from chronocable.runs import assemble

    x = policy({'window': 4, 'fresh': 3, 'quorum': 2, 'acquire': 1, 'hold': 20, 'drift': 1})
    y = policy({**dict(x), 'acquire': 2})
    recording_id = request(base, 'captures', body=NEAR)['id']
    capture = request(base, 'capture', {'id': recording_id})

    # The demonstration reaches the same access layer the HTTP service derives
    # per request, so we can inspect both modes without private test hooks.
    windows = RecordingIndex(capture).windows()

    # Ordered mode: one replay owns its cursor and its Discipline, and a
    # second replay over the same shared layer must not disturb it.
    left = assemble(recording_id, windows, NEAR_TICKS, x)
    right = assemble(recording_id, windows, NEAR_TICKS, y)
    twice = assemble(recording_id, windows, NEAR_TICKS, x)
    assert left['frames'] == twice['frames'], 'independent replays must agree'
    assert right['frames'][1]['state'] == 'acquiring' and left['frames'][1]['state'] == 'locked'

    # Ordered replay over HTTP, then arbitrary lookups in both directions.
    published = request(base, 'replay', body={'capture': recording_id, 'ticks': NEAR_TICKS, 'policy': x})
    frames = {frame['at']: frame for frame in published['frames']}
    for at in (3, 1, 2, 2, 3, 1):
        views = [request(base, 'source', {'capture': recording_id, 'peer': peer, 'at': at, 'policy': json.dumps(x)})
                 for peer in ('a', 'b')]
        decision = request(base, 'decision', {'capture': recording_id, 'at': at, 'policy': json.dumps(x)})
        evidence = request(base, 'evidence', {'run': published['id'], 'at': at})
        assert views == [windows.view(peer, at, x) for peer in ('a', 'b')]
        assert decision == frames[at]['candidate'], f'arbitrary tick {at} differs from ordered replay'
        assert evidence['sources'] == views and evidence['frame'] == frames[at]

    # Same-tick ordering: exchanges at tick 2 follow ID order, the whole
    # window is the four tick-2 replies, and the tie on delay is broken by
    # the smallest ID.  A window narrower than the same-tick group must not
    # leak earlier exchanges into it.
    assert [row['id'] for row in windows.view('a', 2, x)['window']] == ['a-2a', 'a-2b', 'a-2c', 'a-2d']
    assert windows.view('a', 2, x)['chosen']['id'] == 'a-2a'
    assert [row['id'] for row in windows.view('a', 2, {**x, 'window': 2})['window']] == ['a-2c', 'a-2d']
    assert [row['id'] for row in windows.view('a', 2, {**x, 'window': 6})['window']] == \
        ['a-1', 'a-2a', 'a-2b', 'a-2c', 'a-2d']

    # Freshness boundary: with ``fresh`` 3, source ``b`` is represented at
    # tick 4 by its tick-2 sample (age 2) and loses that sample at tick 5
    # where its age is exactly 3.  Source ``a`` keeps the fresh tick-3 sample
    # even though the tick-2 group has just crossed the limit, proving the
    # boundary is per-exchange age and not the window end.
    assert [row['status'] for row in windows.view('a', 5, x)['window']] == ['stale', 'stale', 'stale', 'eligible']
    assert windows.view('a', 5, x)['chosen']['id'] == 'a-3'
    assert windows.view('b', 4, x)['chosen']['id'] == 'b-2'
    assert windows.view('b', 5, x)['chosen'] is None
    reachable = windows.view('b', 5, {**x, 'fresh': 4})
    assert reachable['chosen']['id'] == 'b-2'
    assert [row['status'] for row in reachable['window']] == ['stale', 'eligible']

    # Cross-policy lookup after the same layer was walked: only the policy
    # bound to the call matters, and a narrower window still trims to the
    # same last-two group without inheriting state from the earlier lookups.
    assert windows.view('a', 2, y) == windows.view('a', 2, x)
    assert [row['id'] for row in windows.view('b', 5, {**x, 'window': 2})['window']] == ['b-1', 'b-2']
    assert windows.view('b', 5, {**x, 'window': 2})['chosen'] is None

    # Ordered cursor: a cursor it shares a recording with must not be
    # disturbed (``twice`` already re-ran after ``right``), skipping and
    # rewinding ticks still answers exactly, and two cursors over the same
    # layer never share positions.
    ahead = windows.walk(x)
    behind = windows.walk({**x, 'window': 2})
    assert ahead.views(1) == [windows.view(peer, 1, x) for peer in ('a', 'b')]
    assert behind.views(5) == [windows.view(peer, 5, {**x, 'window': 2}) for peer in ('a', 'b')]
    assert ahead.views(5) == [windows.view(peer, 5, x) for peer in ('a', 'b')]
    assert ahead.views(2) == [windows.view(peer, 2, x) for peer in ('a', 'b')]
    assert ahead.views(5) == [windows.view(peer, 5, x) for peer in ('a', 'b')]

    # Restart: a fresh instance over a new database ingests the sealed
    # review file; its independently rebuilt window layer must agree with the
    # origin instance for both the stored run and arbitrary ticks.
    with instance(root / 'windows-restart.sqlite3') as receiver:
        sealed = request(base, 'bundle', {'run': published['id']})
        stored = request(receiver, 'verify', body=sealed)
        reparsed = RecordingIndex(request(receiver, 'capture', {'id': stored['capture']})).windows()
        assert request(receiver, 'run', {'id': stored['replay']}) == published
        assert request(receiver, 'evidence', {'run': stored['replay'], 'at': 2})['sources'] == \
            [reparsed.view(peer, 2, x) for peer in ('a', 'b')]
        assert request(receiver, 'decision', {'capture': stored['capture'], 'at': 2, 'policy': json.dumps(x)}) == \
            frames[2]['candidate']
        assert request(receiver, 'decision', {'capture': stored['capture'], 'at': 5, 'policy': json.dumps(x)}) == \
            frames[5]['candidate']
        assert request(receiver, 'evidence', {'run': stored['replay'], 'at': 5})['frame'] == frames[5]
        assert request(receiver, 'decision', {'capture': stored['capture'], 'at': 2, 'policy': json.dumps(y)}) == \
            assemble(stored['capture'], reparsed, [2], y)['frames'][0]['candidate']
    return '有序回放与任意刻度查证共用窗口层；同刻、鲜度界限、双回放及重启后均一致'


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
