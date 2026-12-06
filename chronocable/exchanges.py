from .values import InputError, array, fields, identifier, integer, unique


def exchanges(raw, peers, horizon):
    rows = []
    for item in array(raw, 1, 20000, '交换'):
        status = item.get('status') if isinstance(item, dict) else None
        keys = 'id source at status'
        if status == 'reply':
            keys += ' t1 t2 t3 t4 upstream_error'
        fields(item, keys, '交换')
        row = dict(item)
        row['id'] = identifier(row['id'], '交换 ID')
        row['source'] = identifier(row['source'], '交换来源')
        if row['source'] not in peers:
            raise InputError(f"未知交换来源：{row['source']}")
        row['at'] = integer(row['at'], 0, horizon, '收集刻度')
        if status not in ('reply', 'timeout', 'unsynchronized'):
            raise InputError('未知响应状态')
        if status == 'reply':
            for key in ('t1', 't2', 't3', 't4'):
                row[key] = integer(row[key], -10**15, 10**15, key)
            row['upstream_error'] = integer(row['upstream_error'], 0, 10**9, '上游误差')
            if row['t4'] < row['t1'] or row['t3'] < row['t2']:
                raise InputError(f"时钟域内时间倒退：{row['id']}")
        rows.append(row)
    unique(rows, '交换')
    return sorted(rows, key=lambda row: (row['at'], row['id']))
