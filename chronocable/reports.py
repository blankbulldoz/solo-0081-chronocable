import csv
import io


def timeline_csv(run):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(('tick', 'state', 'lower_x2', 'upper_x2', 'candidate', 'votes', 'anchor_tick',
                     'anchor_age', 'anchor_sources', 'continuation_x2', 'held_anchor_x2',
                     'continuation_sources', 'capture', 'replay'))
    for frame in run['frames']:
        low, high = frame['interval_x2'] if frame['interval_x2'] is not None else (None, None)
        anchor = frame['anchor']
        sources = () if anchor is None else sorted({item['source'] for item in anchor['contributors']})
        continuation = frame.get('continuation')
        if continuation is None:
            continuation_range = held_range = continuation_sources = None
        else:
            continuation_range = '|'.join(str(coord) for coord in continuation['actual_x2'])
            held_range = '|'.join(str(coord) for coord in continuation['held_anchor_x2'])
            continuation_sources = '|'.join(sorted({item['source'] for item in continuation['contributors']}))
        writer.writerow((frame['at'], frame['state'], low, high, frame['candidate']['status'],
                         frame['candidate']['votes'], anchor['at'] if anchor else None, frame['anchor_age'],
                         '|'.join(sources), continuation_range, held_range, continuation_sources,
                         run['capture'], run['id']))
    return stream.getvalue().encode('utf-8')
