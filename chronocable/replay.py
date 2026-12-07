from .discipline import Discipline
from .quorum import decide


def replay(index, ticks, policy, calibrations=None):
    discipline = Discipline(policy)
    frames = []
    for at in ticks:
        candidate = decide(index, at, policy, calibrations)
        frames.append({'at': at, 'candidate': candidate, **discipline.advance(at, candidate)})
    return frames
