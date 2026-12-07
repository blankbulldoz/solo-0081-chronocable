from .filtering import source_view
from .values import Missing


def explain(index, run, at):
    previous = None
    for frame in run['frames']:
        if frame['at'] == at:
            views = [source_view(index, key, at, run['policy']) for key in index.peers]
            anchor = frame['anchor']
            anchor_exchanges = [] if anchor is None else [
                index.exchange(w['exchange']) for w in anchor['contributors']
            ]
            continuation = frame.get('continuation')
            continuation_exchanges = [] if not continuation else [
                index.exchange(w['exchange']) for w in continuation['contributors']
            ]
            return {'frame': frame, 'previous_state': previous, 'sources': views,
                    'anchor_exchanges': anchor_exchanges,
                    'continuation_exchanges': continuation_exchanges}
        previous = frame['state']
    raise Missing('回放没有该刻度')
