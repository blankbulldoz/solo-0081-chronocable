from .values import Missing


def explain(windows, run, at):
    """Rebuild the evidence for one arbitrary tick of an already stored replay.

    Every source window and the retained anchor exchanges are read through
    ``windows`` as pure per-tick lookups, so a target tick receives exactly
    the window, eligibility, representative, and anchor attribution it had
    during the ordered replay, without replaying the preceding state.
    """
    previous = None
    for frame in run['frames']:
        if frame['at'] == at:
            views = windows.views(at, run['policy'])
            anchor = frame['anchor']
            anchor_exchanges = [] if anchor is None else [
                windows.index.exchange(w['exchange']) for w in anchor['contributors']
            ]
            return {'frame': frame, 'previous_state': previous, 'sources': views,
                    'anchor_exchanges': anchor_exchanges}
        previous = frame['state']
    raise Missing('回放没有该刻度')
