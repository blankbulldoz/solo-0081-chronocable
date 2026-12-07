from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class Interval:
    """Continuous closed interval whose endpoints use half-microsecond units."""

    low: int
    high: int

    @classmethod
    def around(cls, center, radius):
        return cls(center - radius, center + radius)

    def expanded(self, amount):
        return Interval(self.low - amount, self.high + amount)

    def intersects(self, other):
        return self.low <= other.high and other.low <= self.high

    def intersection(self, other):
        """Shared closed interval, or None when the pieces do not even meet at an endpoint."""
        if not self.intersects(other):
            return None
        return Interval(max(self.low, other.low), min(self.high, other.high))

    def pair(self):
        return [self.low, self.high]


def components(pieces):
    """Merge sorted closed pieces at shared endpoints, without filling gaps."""
    result = []
    for piece in pieces:
        if result and result[-1].high >= piece.low:
            previous = result[-1]
            result[-1] = Interval(previous.low, max(previous.high, piece.high))
        else:
            result.append(piece)
    return result
