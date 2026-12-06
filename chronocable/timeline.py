from .values import InputError, array, integer


def ticks(raw, horizon):
    rows = [integer(at, 0, horizon, '回放刻度') for at in array(raw, 1, 400, '回放刻度')]
    if any(before >= after for before, after in zip(rows, rows[1:])):
        raise InputError('回放刻度必须严格递增')
    return rows
