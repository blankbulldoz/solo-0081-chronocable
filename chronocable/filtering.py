from .intervals import Interval

# Existing representative ranking: smallest doubled round-trip delay, then the
# more recently collected exchange, then lexicographically smaller exchange id.
RANK = lambda row: (row['delay_x2'], -row['at'], row['id'])

FAILURE_TEXT = {
    'timeout': '采集器未收到响应（timeout）',
    'unsynchronized': '上游未同步（unsynchronized）',
    'negative_delay': '往返延时为负，测量被拒绝（negative_delay）',
}
# Rejection categories surfaced to source details and to API consumers.
CATEGORY = {
    'intra_batch_retry': '批内重试竞争落选',
    'cross_batch_rank': '批次代表跨批排序落后',
    'freshness_expired': '刚到期退出新鲜资格',
    'response_unavailable': '响应失败，批次仍占位',
    'late_report_outside_window': '窗口外补报',
    'batch_evicted': '批次已被挤出窗口',
}


def _rank_key(row):
    return RANK(row)


def _aged_interval(measurement, age, drift):
    return Interval(*measurement['interval_x2']).expanded(2 * drift * age).pair()


def _base_row(item, at, fresh, drift):
    """Row shape shared with the historical per-exchange source view."""
    exchange = item['exchange']
    age = at - exchange['at']
    measurement = item['measurement']
    status = measurement['status']
    interval = None
    if status == 'usable':
        status = 'eligible' if age < fresh else 'stale'
        interval = _aged_interval(measurement, age, drift)
    return {
        'id': exchange['id'],
        'at': exchange['at'],
        'age': age,
        'status': status,
        'delay_x2': measurement['delay_x2'],
        'interval_x2': interval,
    }


def source_view(index, peer, at, policy):
    if peer in index.batch_peers:
        return _batch_view(index, peer, at, policy)
    return _legacy_view(index, peer, at, policy)


def _legacy_view(index, peer, at, policy):
    rows = []
    for item in index.window(peer, at, policy['window']):
        rows.append(_base_row(item, at, policy['fresh'], policy['drift']))
    chosen = min((row for row in rows if row['status'] == 'eligible'),
                 key=_rank_key, default=None)
    return {'peer': index.peers[peer], 'at': at, 'batch_mode': False,
            'window': rows, 'chosen': chosen}


def _batch_row(item, at, policy, batch, attempt):
    row = _base_row(item, at, policy['fresh'], policy['drift'])
    row.update({
        'batch': batch['id'],
        'batch_id': batch['id'],
        'batch_first_at': batch['first_at'],
        'batch_attempt': attempt,
        'batch_winner': False,
        'source_chosen': False,
        'in_window': True,
        'reject': None,
    })
    return row


def _rejection(code, row, message, **extra):
    rejection = {
        'code': code,
        'category': CATEGORY[code],
        'exchange': row['id'],
        'batch': row['batch'],
        'at': row['at'],
        'age': row['age'],
        'status': row['status'],
        'message': message,
    }
    rejection.update(extra)
    row['reject'] = rejection
    return rejection


def _batch_summary(batch, slot, limit, rows, winner, visible_order):
    if winner is not None:
        state = 'represented'
    elif any(row['status'] == 'stale' for row in rows):
        state = 'expired'
    elif rows:
        state = 'failed'
    else:
        state = 'empty'
    return {
        'id': batch['id'],
        'batch_id': batch['id'],
        'first_at': batch['first_at'],
        'order': visible_order,
        'slot': slot,
        'slot_limit': limit,
        'attempts': len(rows),
        'recorded_attempts': len(batch['items']),
        'winner': winner['id'] if winner is not None else None,
        'state': state,
    }


def _batch_view(index, peer, at, policy):
    fresh = policy['fresh']
    drift = policy['drift']
    limit = policy['window']
    selected, evicted = index.batch_window(peer, at, limit)

    rows = []
    batches = []
    for slot, batch in enumerate(selected, start=1):
        observable = [
            (attempt, item)
            for attempt, item in enumerate(batch['items'], start=1)
            if item['exchange']['at'] <= at
        ]
        brows = [_batch_row(item, at, policy, batch, attempt)
                 for attempt, item in observable]
        eligible = [row for row in brows if row['status'] == 'eligible']
        winner = min(eligible, key=_rank_key, default=None)
        if winner is not None:
            winner['batch_winner'] = True

        for row in brows:
            if row['status'] == 'stale':
                boundary = row['age'] == fresh
                _rejection(
                    'freshness_expired', row,
                    f"响应 {row['id']} 按自己的收集刻度 {row['at']} 计算，"
                    f"在刻度 {at} 年龄为 {row['age']}，已达到新鲜上限 {fresh}"
                    f"（资格要求年龄严格小于 {fresh}），{'正好到期' if boundary else '已超期'}，"
                    '不能参与本批竞争。',
                    fresh=fresh, boundary=boundary)
            elif row['status'] in FAILURE_TEXT:
                _rejection(
                    'response_unavailable', row,
                    f"交换 {row['id']}：{FAILURE_TEXT[row['status']]}。"
                    '同一探测批次仍占一个窗口名额，但该响应不能提供区间。',
                    measurement_status=row['status'])
            elif winner is not None and row['id'] != winner['id']:
                same_delay = row['delay_x2'] == winner['delay_x2']
                tie = ('延时相同，按收集刻度更新、再按交换 ID 字典序破同分，'
                       f"{winner['id']} 胜出" if same_delay
                       else f"往返延时 x2 {row['delay_x2']} 高于批次代表 "
                            f"{winner['id']} 的 {winner['delay_x2']}")
                _rejection(
                    'intra_batch_retry', row,
                    f"批次 {batch['id']} 内的重试响应 {row['id']} 与同批可用响应 "
                    f"{winner['id']} 按现有延时和破同分规则竞争，{tie}，因此作为批内重试落选。",
                    beaten_by=winner['id'],
                    candidate_rank=[row['delay_x2'], -row['at'], row['id']],
                    winner_rank=[winner['delay_x2'], -winner['at'], winner['id']])
        rows.extend(brows)
        batches.append(_batch_summary(batch, slot, limit, brows, winner,
                                      len(evicted) + slot - 1))

    chosen = min((row for row in rows if row['status'] == 'eligible'),
                 key=_rank_key, default=None)
    if chosen is not None:
        chosen['source_chosen'] = True
        for row in rows:
            if (row['status'] == 'eligible' and row['batch_winner']
                    and row['id'] != chosen['id']):
                _rejection(
                    'cross_batch_rank', row,
                    f"批次 {row['batch']} 的代表 {row['id']} 已是本批最优，"
                    f"但在窗口内全部批次中按（延时、收集刻度、ID）排序落后于来源代表 "
                    f"{chosen['id']}，故本来源本轮选用 {chosen['id']}。",
                    beaten_by=chosen['id'])

    outside_rows = []
    outside_batches = []
    for outside_order, batch in enumerate(evicted):
        observable = [
            (attempt, item)
            for attempt, item in enumerate(batch['items'], start=1)
            if item['exchange']['at'] <= at
        ]
        obrows = [_batch_row(item, at, policy, batch, attempt)
                  for attempt, item in observable]
        outside_batches.append({
            'id': batch['id'],
            'batch_id': batch['id'],
            'first_at': batch['first_at'],
            'order': outside_order,
            'reports': len(obrows),
        })
        for row in obrows:
            row['in_window'] = False
            if row['at'] > batch['first_at']:
                _rejection(
                    'late_report_outside_window', row,
                    f"补报交换 {row['id']} 属于批次 {batch['id']}（首次观测刻度 "
                    f"{batch['first_at']}，本报告收集刻度 {row['at']}）。该批按首次观测刻度与"
                    f"批次 ID 的同刻顺序排在 {limit} 个窗口名额之外，补报不刷新批次次序，"
                    '不能跳回窗口参与选样。',
                    first_at=batch['first_at'])
            else:
                _rejection(
                    'batch_evicted', row,
                    f"批次 {batch['id']} 首次观测于刻度 {batch['first_at']}，"
                    f"已被次序更新的批次挤出每来源 {limit} 批的窗口；其交换 {row['id']} "
                    '属于窗口外证据，不参与本轮竞争。',
                    first_at=batch['first_at'])
            outside_rows.append(row)

    rejections = [row['reject'] for row in rows + outside_rows if row['reject']]
    summary = {
        'sampling': 'batch',
        'window_slots': limit,
        'batches_in_window': len(selected),
        'batches_outside_window': len(evicted),
        'window_responses': len(rows),
        'outside_responses': len(outside_rows),
        'intra_batch_retry': sum(r['code'] == 'intra_batch_retry' for r in rejections),
        'late_report_outside_window': sum(
            r['code'] == 'late_report_outside_window' for r in rejections),
        'freshness_expired': sum(r['code'] == 'freshness_expired' for r in rejections),
        'response_unavailable': sum(r['code'] == 'response_unavailable' for r in rejections),
        'cross_batch_rank': sum(r['code'] == 'cross_batch_rank' for r in rejections),
        'batch_evicted': sum(r['code'] == 'batch_evicted' for r in rejections),
    }
    return {
        'peer': index.peers[peer],
        'at': at,
        'batch_mode': True,
        'ordering': 'batch order by (first observed tick, batch id ascending)',
        'window': rows,
        'chosen': chosen,
        'batches': batches,
        'outside_window': outside_rows,
        'outside_batches': outside_batches,
        'rejections': rejections,
        'summary': summary,
    }
