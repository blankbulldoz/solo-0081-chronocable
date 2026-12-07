"""维护窗口断链演练的端到端核对。

通过公开 HTTP 接口在临时实例上演练，覆盖：
- east 链路中断时 ford、mole 同时消失，reed 保留且与 ford 只共用一个上游票；
- 左闭右开区间、重叠中断命中同一交换只消失一次且保留全部命中原因；
- 原第一名代表被隐藏后由窗口内旧样本接替；
- 中断结束后仍需积满连续获取次数才能重新锁定；
- 未恢复（含从未锁定）的右删失解释与并排失锁/重锁刻度；
- 演练内容地址幂等、演练录制与证据可回查。
"""
import argparse
import json
import threading
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from chronocable.server import Server
from chronocable.service import Service
from chronocable.store import Store

TICKS = [1, 4, 8, 13, 17, 23, 24, 25, 29, 34, 40, 45]
POLICY = {'window': 4, 'fresh': 9, 'quorum': 2, 'acquire': 2, 'hold': 10, 'drift': 1}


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


def request(base, path, params=None, body=None, expected=200):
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
        return json.loads(value)


def by_at(frames):
    return {frame['at']: frame for frame in frames}


def example_recording(base):
    return request(base, 'example')


def east_cut_check(base, capture):
    """仓库示例：east 链路整体断开。"""
    plan = {'outages': [{'target': 'east', 'kind': 'link', 'begin': 1, 'end': 45}]}
    result = request(base, 'drills', body={'capture': capture, 'ticks': TICKS,
                                           'policy': POLICY, 'plan': plan})
    hidden = {row['exchange']: row for row in result['suppressed']}
    # ford 与 mole 的所有 east 链路上交换都被隐藏；reed（west）与 buoy（south）保留。
    assert set(hidden) == {'ford-1', 'mole-1', 'ford-4', 'mole-4', 'mole-11', 'ford-24', 'mole-24'}
    assert all(row['link'] == 'east' for row in hidden.values())
    drill_capture = request(base, 'capture', {'id': result['drill_capture']})
    surviving_ids = {exchange['id'] for exchange in drill_capture['exchanges']}
    assert {'reed-1', 'reed-4', 'reed-24', 'reed-12', 'buoy-1', 'buoy-4', 'buoy-12', 'buoy-24'} <= surviving_ids
    assert not surviving_ids & set(hidden)

    drill = by_at(result['drill']['frames'])
    base_frames = by_at(result['baseline']['frames'])
    # 刻度 4：原回放三来源覆盖 delta/ridge 达成 2 票；演练只剩 reed(delta)、buoy(islet) 各一票。
    assert base_frames[4]['state'] == 'locked'
    assert drill[4]['candidate']['votes'] == 1 and drill[4]['candidate']['status'] == 'insufficient'
    sources4 = {w['source'] for w in drill[4]['candidate']['witnesses']}
    assert sources4 == {'reed', 'buoy'}
    # reed 还在；ford 与 reed 本来只共用一个上游票（delta），隐藏 ford 后 reed 的 delta 票依旧只有一票。
    assert 'reed' in sources4 and 'ford' not in sources4 and 'mole' not in sources4
    # 演练全程未锁定：gaps 不含曾锁定后的失锁段，never_locked 给出结构化原因。
    assert result['drill']['first_lock_at'] is None
    assert result['drill']['gaps'] == []
    assert result['drill']['never_locked']['code'] == 'never_locked'
    assert result['drill']['never_locked']['candidate_status'] == 'insufficient'
    never = result['side_by_side'][0]['baseline']
    assert never['first_loss_at'] == 13 and never['relock_at'] == 25
    return result


def half_open_and_overlap_check(base, capture):
    """左闭右开边界，以及重叠中断命中同一交换只消失一次。"""
    plan = {'outages': [
        {'target': 'ridge', 'kind': 'upstream', 'begin': 1, 'end': 24},
        {'target': 'east', 'kind': 'link', 'begin': 4, 'end': 25},
    ]}
    result = request(base, 'drills', body={'capture': capture, 'ticks': TICKS,
                                           'policy': POLICY, 'plan': plan})
    hidden = {row['exchange']: row for row in result['suppressed']}
    # 左闭右开：at=24 不落在 [1,24)，但落在 [4,25)。
    assert 'mole-4' in hidden and 'mole-11' in hidden
    # 重叠中断同时命中 mole-4/mole-11，台账只列一次但记录两个命中原因。
    for exchange in ('mole-4', 'mole-11'):
        hits = hidden[exchange]['hit_outages']
        assert len(hits) == 2 and {hit['ordinal'] for hit in hits} == {0, 1}
    # 台账内交换 ID 唯一（样本只消失一次）。
    assert len(result['suppressed']) == len({row['exchange'] for row in result['suppressed']})
    # 结束刻度 24 不被 ridge 上游区间 [1,24) 隐藏；mole-24 仅因 east [4,25) 消失。
    mole24 = hidden['mole-24']
    assert [hit['ordinal'] for hit in mole24['hit_outages']] == [1]
    # 精确边界 [4,24)：隐藏 at=4，保留 at=24 与 at=1。
    edge = request(base, 'drills', body={
        'capture': capture, 'ticks': TICKS, 'policy': POLICY,
        'plan': {'outages': [{'target': 'east', 'kind': 'link', 'begin': 4, 'end': 24}]}})
    edge_hidden = {row['exchange'] for row in edge['suppressed']}
    assert 'ford-4' in edge_hidden and 'ford-24' not in edge_hidden and 'ford-1' not in edge_hidden
    return result


def representative_check(base):
    """原第一名代表被隐藏后，窗口内旧样本接替，重算窗口与共识。"""
    recording = {
        'format': 1, 'label': '代表接替演练', 'horizon': 10,
        'peers': [
            {'id': 'reed', 'label': '芦湾', 'upstream': 'delta', 'link': 'west'},
            {'id': 'ford', 'label': '浅滩', 'upstream': 'ridge', 'link': 'east'},
        ],
        'exchanges': [
            {'id': 'reed-2', 'source': 'reed', 'at': 2, 'status': 'reply',
             't1': 2000, 't2': 2010, 't3': 2012, 't4': 2004, 'upstream_error': 0},
            {'id': 'reed-3', 'source': 'reed', 'at': 3, 'status': 'reply',
             't1': 3000, 't2': 3010, 't3': 3012, 't4': 3004, 'upstream_error': 0},
            {'id': 'ford-2', 'source': 'ford', 'at': 2, 'status': 'reply',
             't1': 2000, 't2': 2012, 't3': 2014, 't4': 2004, 'upstream_error': 0},
            {'id': 'ford-3', 'source': 'ford', 'at': 3, 'status': 'reply',
             't1': 3000, 't2': 3009, 't3': 3011, 't4': 3004, 'upstream_error': 0},
        ],
    }
    capture = request(base, 'captures', body=recording)['id']
    result = request(base, 'drills', body={
        'capture': capture, 'ticks': [2, 3], 'policy': POLICY,
        'plan': {'outages': [{'target': 'east', 'kind': 'link', 'begin': 3, 'end': 10}]}})
    assert [row['exchange'] for row in result['suppressed']] == ['ford-3']
    base3 = by_at(result['baseline']['frames'])[3]
    drill3 = by_at(result['drill']['frames'])[3]
    # 原回放 ford 的第一名是更低延时的 ford-3；隐藏后由窗口内旧样本 ford-2 接替。
    assert {w['exchange'] for w in base3['candidate']['witnesses']} == {'reed-3', 'ford-3'}
    assert {w['exchange'] for w in drill3['candidate']['witnesses']} == {'reed-3', 'ford-2'}
    # 代表切换后共识区间随之改变，且两侧都仍能锁定（同刻度同策略）。
    assert base3['candidate']['interval_x2'] == [16, 18]
    assert drill3['candidate']['interval_x2'] == [18, 20]
    assert base3['state'] == drill3['state'] == 'locked'
    # 来源窗口证据可回查：演练录制里 ford 只剩 ford-2。
    view = request(base, 'source', {'capture': result['drill_capture'], 'peer': 'ford',
                                    'at': 3, 'policy': json.dumps(POLICY)})
    assert [row['id'] for row in view['window']] == ['ford-2'] and view['chosen']['id'] == 'ford-2'
    return result


def reacquire_check(base):
    """中断结束后仍需积满 acquire 次共识才能重新锁定。"""
    recording = example_recording(base)
    recording['exchanges'] += [
        {'id': 'mole-29', 'source': 'mole', 'at': 29, 'status': 'reply',
         't1': 129000, 't2': 129000, 't3': 129002, 't4': 129002, 'upstream_error': 0},
        {'id': 'mole-34', 'source': 'mole', 'at': 34, 'status': 'reply',
         't1': 134000, 't2': 134000, 't3': 134002, 't4': 134002, 'upstream_error': 0},
        {'id': 'ford-34', 'source': 'ford', 'at': 34, 'status': 'reply',
         't1': 134000, 't2': 134002, 't3': 134004, 't4': 134005, 'upstream_error': 1},
    ]
    capture = request(base, 'captures', body=recording)['id']
    plan = {'outages': [{'target': 'ridge', 'kind': 'upstream', 'begin': 4, 'end': 29}]}
    result = request(base, 'drills', body={'capture': capture, 'ticks': TICKS,
                                           'policy': POLICY, 'plan': plan})
    # 中断区间左闭右开，mole-29（at=29）保留并作为恢复后的首个 ridge 证据。
    assert {row['exchange'] for row in result['suppressed']} == {'mole-4', 'mole-11', 'mole-24'}
    drill = by_at(result['drill']['frames'])
    base_frames = by_at(result['baseline']['frames'])
    # 原回放在 25 重新锁定；演练在 29 只积到第 1 次获取（acquiring），34 第 2 次才锁定。
    assert base_frames[25]['state'] == 'locked'
    assert drill[29]['state'] == 'acquiring' and drill[29]['streak'] == 1
    assert drill[34]['state'] == 'locked' and drill[34]['streak'] == 2
    gap = result['drill']['gaps'][0]
    assert gap['began_at'] == 13 and gap['recovered_at'] == 34 and not gap['right_censored']
    pair = result['side_by_side'][0]
    assert pair['baseline']['relock_at'] == 25 and pair['drill']['relock_at'] == 34
    # 触发变化的交换与中断区间可回查。
    evidence = request(base, 'evidence', {'run': result['drill']['run'], 'at': 29})
    assert evidence['frame']['streak'] == 1
    return result


def unrecovered_check(base, capture):
    """结束仍未恢复：给出右删失原因，并保留从未锁定场景。"""
    plan = {'outages': [{'target': 'east', 'kind': 'link', 'begin': 1, 'end': 46}]}
    result = request(base, 'drills', body={'capture': capture, 'ticks': TICKS,
                                           'policy': POLICY, 'plan': plan})
    assert result['drill']['first_lock_at'] is None and result['drill']['gaps'] == []
    reason = result['drill']['never_locked']
    assert reason['code'] == 'never_locked'
    # [1,46) 在末刻度 45 仍生效，原因里可回看命中的中断区间。
    assert reason['active_outages'][0]['target'] == 'east'
    # 并排结果里原回放的右删失段带结构化未恢复原因。
    censored = [row['baseline'] for row in result['side_by_side']
                if row['baseline'] and row['baseline']['right_censored']]
    assert censored[0]['not_recovered']['code'] == 'acquire_incomplete'
    assert censored[0]['not_recovered']['votes'] == 0
    # 非法计划被拒：空区间、未知标签、直接指定来源。
    for bad in (
        {'outages': [{'target': 'east', 'kind': 'link', 'begin': 5, 'end': 5}]},
        {'outages': [{'target': 'north', 'kind': 'link', 'begin': 0, 'end': 4}]},
        {'outages': [{'target': 'mole', 'kind': 'link', 'begin': 0, 'end': 4}]},
        {'outages': [{'target': 'ridge', 'kind': 'upstream', 'begin': 0, 'end': 47}]},
    ):
        request(base, 'drills', body={'capture': capture, 'ticks': TICKS,
                                      'policy': POLICY, 'plan': bad}, expected=400)
    return result


def idempotency_check(base, capture):
    """同一组刻度与策略、同一计划得到同一内容地址，可按 id 取回。"""
    body = {'capture': capture, 'ticks': TICKS, 'policy': POLICY,
            'plan': {'outages': [{'target': 'east', 'kind': 'link', 'begin': 1, 'end': 45}]}}
    first = request(base, 'drills', body=body)
    second = request(base, 'drills', body=body)
    assert first['id'] == second['id']
    fetched = request(base, 'drill', {'id': first['id']})
    assert fetched['id'] == first['id']
    assert fetched['ticks'] == TICKS and fetched['policy'] == POLICY
    request(base, 'drill', {'id': '0' * 64}, expected=404)
    return first


def run(root, base):
    capture = request(base, 'captures', body=example_recording(base))['id']
    east = east_cut_check(base, capture)
    half_open_and_overlap_check(base, capture)
    representative_check(base)
    reacquire_check(base)
    unrecovered_check(base, capture)
    idempotency_check(base, capture)
    return east


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workflow', nargs='?', default='all')
    args = parser.parse_args()
    if args.workflow not in ('all', 'drill'):
        raise SystemExit(f'未知核对项：{args.workflow}')
    with TemporaryDirectory(prefix='chronocable-drill-') as name:
        with instance(Path(name) / 'drill.sqlite3') as base:
            result = run(Path(name), base)
    hidden = len(result['suppressed'])
    print(f'维护演练核对通过：east 断链隐藏 {hidden} 条交换，演练首锁 {result["drill"]["first_lock_at"]}，'
          f'原回放首锁 {result["baseline"]["first_lock_at"]}；左闭右开、重叠命中、代表接替、'
          '重新获取门槛与右删失原因均已验证。')


if __name__ == '__main__':
    main()
