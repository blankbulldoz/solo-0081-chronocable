from .discipline import Discipline
from .quorum import settle


def replay(windows, ticks, policy):
    """Run one ordered replay over its own source-window cursor.

    ``windows`` is a fresh ``RecordingIndex.windows().walk(policy)`` cursor.
    The cursor reuses its per-source window positions from one tick to the
    next; the ``Discipline`` object that follows it holds the only other
    mutable state and is created here, so two replays over the same recording
    remain isolated.  Each frame is settled from that tick's cursor views.
    """
    discipline = Discipline(policy)
    frames = []
    for at in ticks:
        candidate = settle(windows.views(at), policy)
        frames.append({'at': at, 'candidate': candidate, **discipline.advance(at, candidate)})
    return frames
