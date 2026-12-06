from .intervals import Interval


def measure(exchange):
    if exchange['status'] != 'reply':
        return {'status': exchange['status'], 'delay_x2': None, 'offset_x2': None, 'interval_x2': None}
    t1, t2, t3, t4 = (exchange[key] for key in ('t1', 't2', 't3', 't4'))
    delay = (t4 - t1) - (t3 - t2)
    offset_x2 = (t2 - t1) + (t3 - t4)
    if delay < 0:
        return {'status': 'negative_delay', 'delay_x2': 2 * delay, 'offset_x2': None, 'interval_x2': None}
    interval = Interval.around(offset_x2, delay + 2 * exchange['upstream_error'])
    return {'status': 'usable', 'delay_x2': 2 * delay, 'offset_x2': offset_x2, 'interval_x2': interval.pair()}
