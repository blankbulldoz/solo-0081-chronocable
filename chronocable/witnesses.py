from dataclasses import dataclass

from .intervals import Interval


@dataclass(frozen=True)
class Witness:
    source: str
    upstream: str
    exchange: str
    interval: Interval

    def record(self):
        return {'source': self.source, 'upstream': self.upstream, 'exchange': self.exchange,
                'interval_x2': self.interval.pair()}


def selected_witnesses(views):
    witnesses = []
    for view in views:
        chosen = view['chosen']
        if chosen is None:
            continue
        info = chosen.get('calibration')
        if info is not None and info['status'] == 'conflict':
            # 冲突样本不贡献该刻的票，也不改选同来源次优样本。
            continue
        witnesses.append(Witness(view['peer']['id'], view['peer']['upstream'], chosen['id'],
                                 Interval(*chosen['interval_x2'])))
    return witnesses
