from .discipline import Discipline
from .quorum import decide


def replay(index, ticks, policy):
    discipline = Discipline(policy)
    frames = []
    for at in ticks:
        candidate = decide(index, at, policy)
        frames.append({'at': at, 'candidate': candidate, **discipline.advance(at, candidate)})
    return frames
