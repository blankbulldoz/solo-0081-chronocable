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
    return [
        Witness(view['peer']['id'], view['peer']['upstream'], view['chosen']['id'],
                Interval(*view['chosen']['interval_x2']))
        for view in views if view['chosen'] is not None
    ]
