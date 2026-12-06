from .values import fields, integer

DEFAULT = {'window': 4, 'fresh': 9, 'quorum': 2, 'acquire': 2, 'hold': 10, 'drift': 1}


def policy(raw):
    fields(raw, 'window fresh quorum acquire hold drift', '策略')
    bounds = {
        'window': (1, 64), 'fresh': (1, 10**7), 'quorum': (1, 32),
        'acquire': (1, 128), 'hold': (0, 10**7), 'drift': (0, 10**6),
    }
    return {key: integer(raw[key], *bound, key) for key, bound in bounds.items()}
