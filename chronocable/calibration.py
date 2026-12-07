from .intervals import Interval
from .values import InputError, array, fields, identifier, integer, unique


def span(value, label):
    if not isinstance(value, list) or len(value) != 2:
        raise InputError(f'{label}需要 [下界, 上界] 两个整数')
    low = integer(value[0], 0, 10**9, label)
    high = integer(value[1], low, 10**9, label)
    return [low, high]


def calibrations(raw, links, horizon):
    rows = []
    for item in array(raw, 1, 64, '标定'):
        fields(item, 'id link from until forward reverse', '标定')
        row = dict(item)
        row['id'] = identifier(row['id'], '标定 ID')
        row['link'] = identifier(row['link'], '标定链路')
        if row['link'] not in links:
            raise InputError(f"未知标定链路：{row['link']}")
        row['from'] = integer(row['from'], 0, horizon, '标定起始刻度')
        row['until'] = integer(row['until'], row['from'] + 1, horizon + 1, '标定结束刻度')
        row['forward'] = span(row['forward'], '正向标定')
        row['reverse'] = span(row['reverse'], '反向标定')
        rows.append(row)
    unique(rows, '标定')
    return sorted(rows, key=lambda row: row['id'])


def active(calibrations, link, at):
    """Calibrations valid for a link at a collection tick: [from, until) left-closed right-open."""
    return [cal for cal in calibrations if cal['link'] == link and cal['from'] <= at < cal['until']]


def constrain(exchange, applicable):
    """Intersect the hard offset constraints calibrations impose on a reply exchange.

    Forward observation t2-t1 = offset + forward delay, reverse observation
    t4-t3 = reverse delay - offset. Both sides must stay feasible; the
    upstream error bound still widens the surviving offset interval.
    """
    forward_observed = 2 * (exchange['t2'] - exchange['t1'])
    reverse_observed = 2 * (exchange['t4'] - exchange['t3'])
    ids = [cal['id'] for cal in applicable]
    derived = []
    for cal in applicable:
        forward = Interval(forward_observed - 2 * cal['forward'][1], forward_observed - 2 * cal['forward'][0])
        reverse = Interval(2 * cal['reverse'][0] - reverse_observed, 2 * cal['reverse'][1] - reverse_observed)
        both = forward.intersection(reverse)
        if both is None:
            return {'status': 'conflict', 'calibrations': ids, 'detail': derived,
                    'clash': {'kind': 'within', 'calibration': cal['id'],
                              'forward_x2': forward.pair(), 'reverse_x2': reverse.pair()}}
        derived.append({'id': cal['id'], 'offset_x2': both.pair()})
    running = None
    covered = []
    for item in derived:
        interval = Interval(*item['offset_x2'])
        if running is None:
            running, covered = interval, [item['id']]
            continue
        combined = running.intersection(interval)
        if combined is None:
            return {'status': 'conflict', 'calibrations': ids, 'detail': derived,
                    'clash': {'kind': 'between', 'calibrations': covered,
                              'intersection_x2': running.pair(),
                              'calibration': item['id'], 'interval_x2': interval.pair()}}
        running = combined
        covered.append(item['id'])
    interval = running.expanded(2 * exchange['upstream_error'])
    return {'status': 'calibrated', 'calibrations': ids, 'detail': derived,
            'derived_x2': running.pair(), 'interval_x2': interval.pair()}


def apply(exchange, link, chosen, calibrations, at, drift):
    """Calibrate the representative sample after the original window rules picked it."""
    applicable = active(calibrations, link, exchange['at'])
    if not applicable:
        return chosen
    result = constrain(exchange, applicable)
    if result['status'] == 'conflict':
        return {**chosen, 'interval_x2': None,
                'calibration': {**result, 'before_x2': chosen['interval_x2']}}
    age = at - exchange['at']
    interval = Interval(*result['interval_x2']).expanded(2 * drift * age).pair()
    return {**chosen, 'interval_x2': interval,
            'calibration': {**result, 'before_x2': chosen['interval_x2']}}


def summarize(views):
    """Per-tick calibration effects: tightened or conflicting representative samples."""
    tightened = []
    conflicts = []
    for view in views:
        chosen = view['chosen']
        if chosen is None:
            continue
        info = chosen.get('calibration')
        if info is None:
            continue
        if info['status'] == 'conflict':
            conflicts.append({'source': view['peer']['id'], 'exchange': chosen['id'],
                              'calibrations': info['calibrations'], 'clash': info['clash']})
        elif info['before_x2'] != chosen['interval_x2']:
            tightened.append({'source': view['peer']['id'], 'exchange': chosen['id'],
                              'calibrations': info['calibrations'],
                              'before_x2': info['before_x2'], 'after_x2': chosen['interval_x2']})
    return {'tightened': tightened, 'conflicts': conflicts}
