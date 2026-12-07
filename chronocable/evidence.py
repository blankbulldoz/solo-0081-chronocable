from .filtering import source_view
from .values import Missing


def explain(index, run, at):
    previous = None
    for frame in run['frames']:
        if frame['at'] == at:
            views = [source_view(index, key, at, run['policy'], run.get('calibrations'))
                     for key in index.peers]
            anchor = frame['anchor']
            anchor_exchanges = [] if anchor is None else [
                index.exchange(w['exchange']) for w in anchor['contributors']
            ]
            return {'frame': frame, 'previous_state': previous, 'sources': views,
                    'anchor_exchanges': anchor_exchanges}
        previous = frame['state']
    raise Missing('回放没有该刻度')
