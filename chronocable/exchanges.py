from .values import (InputError, array, batch_identifier, identifier, integer,
                     unique)

BATCH_OPTIONAL = ('batch', 'batch_id')


def exchanges(raw, peers, horizon):
    rows = []
    for item in array(raw, 1, 20000, '交换'):
        if not isinstance(item, dict):
            raise InputError('交换需为对象')
        status = item.get('status')
        keys = 'id source at status'
        if status == 'reply':
            keys += ' t1 t2 t3 t4 upstream_error'
        required = set(keys.split())
        present = set(item)
        if not required <= present or not present <= required | set(BATCH_OPTIONAL):
            raise InputError(f'交换需包含且仅包含：{keys}；可另带 batch 探测批次')
        batch_value = item.get('batch', item.get('batch_id'))
        if ('batch' in item and 'batch_id' in item
                and item['batch'] is not None and item['batch_id'] is not None
                and item['batch'] != item['batch_id']):
            raise InputError('交换的 batch 与 batch_id 指向不同探测批次')
        row = dict(item)
        row.pop('batch_id', None)
        row.pop('batch', None)
        if batch_value is not None:
            row['batch'] = batch_identifier(batch_value, '探测批次')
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
