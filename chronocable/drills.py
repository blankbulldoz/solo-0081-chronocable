"""维护窗口断链演练：按链路或上游隐藏交换后，用剩余记录完整重算。

中断区间为左闭右开 ``[begin, end)``：收集刻度落在区间内的交换视为当时
完全没有被采集。同一条交换可被多段中断命中，但样本只消失一次，命中清单
保留全部命中原因，便于回查。
"""
from . import gaps as gaps_mod
from .canonical import digest
from .policy import policy
from .runs import assemble
from .timeline import ticks
from .values import InputError, array, fields, identifier, integer

MAX_OUTAGES = 64

# 候选不足时的失步原因，供右删失段与从未锁定场景解释使用。
CANDIDATE_REASON = {
    'insufficient': '独立域票数不足',
    'ambiguous': '峰值区间分歧',
}


def outage_plan(raw, capture):
    """校验一段或多段按链路/上游标记的计划中断。"""
    fields(raw, 'outages', '中断演练输入')
    rows = []
    known_links = {peer['link'] for peer in capture['peers']}
    known_upstreams = {peer['upstream'] for peer in capture['peers']}
    known_sources = {peer['id'] for peer in capture['peers']}
    for item in array(raw['outages'], 1, MAX_OUTAGES, '计划中断'):
        fields(item, 'target kind begin end', '计划中断')
        kind = item['kind']
        if kind not in ('link', 'upstream'):
            raise InputError('中断类型只能是 link 或 upstream')
        target = identifier(item['target'], '中断标记')
        if target in known_sources:
            raise InputError('中断按链路或上游标记，不能直接指定来源')
        if kind == 'link' and target not in known_links:
            raise InputError(f'录制内没有该链路标签：{target}')
        if kind == 'upstream' and target not in known_upstreams:
            raise InputError(f'录制内没有该上游相关域：{target}')
        begin = integer(item['begin'], 0, capture['horizon'], '中断起点')
        end = integer(item['end'], 0, capture['horizon'] + 1, '中断终点')
        if begin >= end:
            raise InputError('中断区间需为非空左闭右开区间，起点须小于终点')
        rows.append({'target': target, 'kind': kind, 'begin': begin, 'end': end})
    return rows


def _outage_hit(peer, exchange_at, outage):
    """左闭右开判定：begin <= at < end，且来源持有对应链路或上游标签。"""
    if not (outage['begin'] <= exchange_at < outage['end']):
        return False
    label = peer['link'] if outage['kind'] == 'link' else peer['upstream']
    return label == outage['target']


def suppress(capture, plan):
    """返回演练录制（去掉被隐藏交换）与逐条命中台账。"""
    peers = {peer['id']: peer for peer in capture['peers']}
    ledger = []
    surviving = []
    for exchange in capture['exchanges']:
        peer = peers[exchange['source']]
        hits = [index for index, outage in enumerate(plan)
                if _outage_hit(peer, exchange['at'], outage)]
        if hits:
            # 重叠中断可命中同一交换；样本只消失一次，原因全部列出。
            ledger.append({
                'exchange': exchange['id'], 'source': exchange['source'],
                'link': peer['link'], 'upstream': peer['upstream'],
                'collected_at': exchange['at'],
                'hit_outages': [dict(plan[index], ordinal=index) for index in hits],
            })
        else:
            surviving.append(exchange)
    drill_capture = {**capture, 'exchanges': surviving}
    ledger.sort(key=lambda row: (row['collected_at'], row['exchange']))
    return drill_capture, ledger


def first_locked(frames):
    return next((frame['at'] for frame in frames if frame['state'] == 'locked'), None)


def _active_outages(plan, at):
    return [index for index, outage in enumerate(plan)
            if outage['begin'] <= at < outage['end']]


def censor_reason(frames, plan):
    """解释结束时仍未恢复（或从未锁定）的原因。"""
    locked_ticks = [frame['at'] for frame in frames if frame['state'] == 'locked']
    if not locked_ticks:
        at = frames[-1]['at']
        candidate = frames[-1]['candidate']
        return {
            'code': 'never_locked',
            'message': '整个演练窗口内未连续取得足够共识，从未进入锁定',
            'at': at,
            'active_outages': [dict(plan[index], ordinal=index)
                               for index in _active_outages(plan, at)],
            'candidate_status': candidate['status'],
            'candidate_reason': CANDIDATE_REASON.get(candidate['status']),
            'votes': candidate['votes'],
        }
    last = frames[-1]
    if last['state'] == 'holding':
        return {
            'code': 'hold_budget',
            'message': '最后锚点仍在保持上限内，继续保持但尚未重新取得共识',
            'at': last['at'],
            'active_outages': [dict(plan[index], ordinal=index)
                               for index in _active_outages(plan, last['at'])],
            'candidate_status': last['candidate']['status'],
            'candidate_reason': CANDIDATE_REASON.get(last['candidate']['status']),
            'votes': last['candidate']['votes'],
        }
    return {
        'code': 'acquire_incomplete',
        'message': '中断结束后仍需积满连续获取次数才能重新锁定',
        'at': last['at'],
        'active_outages': [dict(plan[index], ordinal=index)
                           for index in _active_outages(plan, last['at'])],
        'candidate_status': last['candidate']['status'],
        'candidate_reason': CANDIDATE_REASON.get(last['candidate']['status']),
        'votes': last['candidate']['votes'],
        'streak': last['streak'],
    }


def gap_summary(frames, plan):
    spans = gaps_mod.gaps(frames)
    summary = []
    for span in spans:
        row = dict(span)
        if span['right_censored']:
            row['not_recovered'] = censor_reason(frames, plan)
        summary.append(row)
    return summary


def _side_row(span):
    return {
        'first_loss_at': span['began_at'],
        'first_without_interval_at': span['first_without_interval'],
        'relock_at': span['recovered_at'],
        'right_censored': span['right_censored'],
        'not_recovered': span.get('not_recovered'),
    }


def _pair_gaps(base_gaps, drill_gaps):
    """按失锁出现顺序并排；长度不同时缺失侧记 None，并标注未配对段。"""
    rows = []
    total = max(len(base_gaps), len(drill_gaps))
    for index in range(total):
        base = base_gaps[index] if index < len(base_gaps) else None
        drill = drill_gaps[index] if index < len(drill_gaps) else None
        rows.append({
            'ordinal': index,
            'baseline': None if base is None else _side_row(base),
            'drill': None if drill is None else _side_row(drill),
            'paired': base is not None and drill is not None,
        })
    return rows


def _side_summary(frames, gaps, plan):
    first_lock = first_locked(frames)
    summary = {
        'run': None,
        'first_lock_at': first_lock,
        'gaps': gaps,
        'frames': frames,
    }
    if first_lock is None:
        # gaps() 只归并曾锁定后的失锁段；从未锁定时单独给出结构化原因。
        summary['never_locked'] = censor_reason(frames, plan)
    else:
        summary['never_locked'] = None
    return summary


def run_drill(capture, raw_ticks, raw_policy, raw_plan):
    """同一组刻度与策略下，并排给出原回放与演练回放。"""
    parsed_policy = policy(raw_policy)
    timeline = ticks(raw_ticks, capture['horizon'])
    plan = outage_plan(raw_plan, capture)
    drill_capture, ledger = suppress(capture, plan)

    base_run = assemble(digest(capture), _index(capture), timeline, parsed_policy)
    drill_run = assemble(digest(drill_capture), _index(drill_capture), timeline, parsed_policy)

    base_gaps = gap_summary(base_run['frames'], plan)
    drill_gaps = gap_summary(drill_run['frames'], plan)
    comparison = _comparison(base_run['frames'], drill_run['frames'], plan, ledger)
    baseline = _side_summary(base_run['frames'], base_gaps, plan)
    drill = _side_summary(drill_run['frames'], drill_gaps, plan)
    baseline['run'] = base_run['id']
    drill['run'] = drill_run['id']
    result = {
        'id': digest({
            'capture': base_run['capture'], 'ticks': timeline,
            'policy': parsed_policy, 'plan': plan,
        }),
        'capture': base_run['capture'],
        'drill_capture': drill_run['capture'],
        'ticks': timeline,
        'policy': parsed_policy,
        'plan': plan,
        'baseline': baseline,
        'drill': drill,
        'side_by_side': _pair_gaps(base_gaps, drill_gaps),
        'frames': comparison,
        'suppressed': ledger,
        'surviving_exchanges': len(drill_capture['exchanges']),
    }
    return result, drill_capture, base_run, drill_run


def _index(capture):
    from .indexing import RecordingIndex
    return RecordingIndex(capture)


def _comparison(base_frames, drill_frames, plan, ledger):
    """逐刻度并排，并附上当刻生效中断与当刻被隐藏交换，支持回查。"""
    hidden_at = {}
    for row in ledger:
        hidden_at.setdefault(row['collected_at'], []).append(row['exchange'])
    rows = []
    for base, drill in zip(base_frames, drill_frames, strict=True):
        at = base['at']
        active = [dict(outage, ordinal=index)
                  for index, outage in enumerate(plan) if outage['begin'] <= at < outage['end']]
        rows.append({
            'at': at,
            'active_outages': active,
            'hidden_exchanges': hidden_at.get(at, []),
            'baseline': base,
            'drill': drill,
            'state_changed': base['state'] != drill['state'],
            'candidate_changed': any(base['candidate'][key] != drill['candidate'][key]
                                     for key in ('status', 'interval_x2', 'votes', 'peaks_x2')),
            'output_changed': base['interval_x2'] != drill['interval_x2'],
        })
    return rows
