from .values import InputError, fields, integer

DEFAULT = {'window': 4, 'fresh': 9, 'quorum': 2, 'acquire': 2, 'hold': 10, 'drift': 1, 'extend': False}


def policy(raw):
    fields(raw, 'window fresh quorum acquire hold drift extend', '策略')
    bounds = {
        'window': (1, 64), 'fresh': (1, 10**7), 'quorum': (1, 32),
        'acquire': (1, 128), 'hold': (0, 10**7), 'drift': (0, 10**6),
    }
    parsed = {key: integer(raw[key], *bound, key) for key, bound in bounds.items()}
    if not isinstance(raw['extend'], bool):
        raise InputError('分歧延续开关应为布尔值')
    parsed['extend'] = raw['extend']
    return parsed
