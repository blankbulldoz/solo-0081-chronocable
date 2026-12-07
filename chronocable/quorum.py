from .calibration import summarize
from .filtering import source_view
from .intervals import Interval, components
from .witnesses import selected_witnesses


def peak_intervals(witnesses):
    endpoints = sorted({coord for witness in witnesses for coord in (witness.interval.low, witness.interval.high)})
    cells = []
    for pos, left in enumerate(endpoints):
        cells.append(Interval(left, left))
        if pos + 1 < len(endpoints):
            cells.append(Interval(left, endpoints[pos + 1]))
    # A witness covers a point or the complete interior of an endpoint cell.
    scored = [(cell, len({w.upstream for w in witnesses
                          if w.interval.low <= cell.low and cell.high <= w.interval.high}))
              for cell in cells]
    peak = max((votes for _, votes in scored), default=0)
    return peak, components(cell for cell, votes in scored if votes == peak)


def decide(index, at, policy, calibrations=None):
    views = [source_view(index, peer, at, policy, calibrations) for peer in index.peers]
    witnesses = selected_witnesses(views)
    peak, regions = peak_intervals(witnesses)
    interval = None
    contributing = []
    if peak < policy['quorum']:
        status = 'insufficient'
    elif len(regions) != 1:
        status = 'ambiguous'
    else:
        status = 'consensus'
        interval = regions[0].pair()
        contributing = [w.record() for w in witnesses if w.interval.intersects(regions[0])]
    result = {'status': status, 'votes': peak, 'peaks_x2': [piece.pair() for piece in regions],
              'interval_x2': interval, 'witnesses': [w.record() for w in witnesses],
              'contributors': contributing}
    if calibrations is not None:
        result['calibration'] = summarize(views)
    return result
