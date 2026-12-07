"""Deep checks: independent expectations versus the live service responses."""

import json
from pathlib import Path

import expected

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
TICKS = [10, 20, 24]


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))


def rows_by_peer(capture):
    grouped = {peer['id']: [] for peer in capture['peers']}
    for row in capture['exchanges']:
        grouped[row['source']].append(row)
    return grouped


def _same(actual, want, label):
    if actual != want:
        raise AssertionError(f'{label} differs\n  actual={actual!r}\n  expected={want!r}')


def check_measurement(capture, read_exchange):
    """Every imported exchange must expose the independently computed value."""
    for row in capture['exchanges']:
        actual = read_exchange(row['id'])
        _same(actual['measurement'], expected.measure(row),
              f"exchange {row['id']} measurement")
        _same(actual['exchange'], row, f"exchange {row['id']} raw rows")


def check_source(capture, policy, read_source):
    """Each source window must agree row by row, including ages and statuses."""
    grouped = rows_by_peer(capture)
    for peer in capture['peers']:
        for at in TICKS:
            want = expected.witness(grouped[peer['id']], at, policy)
            actual = read_source(peer['id'], at)
            if actual['at'] != at or actual['peer']['id'] != peer['id']:
                raise AssertionError(f'source {peer["id"]}@{at} reported the wrong frame')
            rows = [{key: row[key] for key in
                     ('id', 'at', 'age', 'status', 'delay_x2', 'interval_x2')}
                    for row in actual['window']]
            _same(rows, want['window'], f'source {peer["id"]}@{at} window')
            chosen = None if actual['chosen'] is None else {
                key: actual['chosen'][key] for key in
                ('id', 'at', 'age', 'status', 'delay_x2', 'interval_x2')}
            _same(chosen, want['chosen'], f'source {peer["id"]}@{at} chosen')


def selected(capture, at, policy):
    picked = []
    grouped = rows_by_peer(capture)
    for peer in capture['peers']:
        chosen = expected.witness(grouped[peer['id']], at, policy)['chosen']
        if chosen is not None:
            picked.append({'source': peer['id'], 'upstream': peer['upstream'],
                           'exchange': chosen['id'], 'interval_x2': chosen['interval_x2']})
    return picked


def check_decision(capture, at, policy, read_decision):
    """Votes, peak regions, consensus bound and contributing witnesses."""
    want = expected._decision_for(selected(capture, at, policy), policy)
    actual = read_decision(at)
    _same(_normal_decision(actual), want, f'decision @{at}')
    return want


def check_trajectory(capture, policy, read_replay):
    """The whole tick sequence must match the independent state machine."""
    want = expected.trajectory(rows_by_peer(capture),
                               {p['id']: p['upstream'] for p in capture['peers']},
                               TICKS, policy)
    actual = read_replay()
    _same(_normal_frames(actual['frames']), want, 'replay frames')
    return actual, want


KEEP = ('source', 'upstream', 'exchange', 'interval_x2')


def _normal_decision(actual):
    result = {key: actual[key] for key in
              ('status', 'votes', 'peaks_x2', 'interval_x2')}
    result['witnesses'] = [{k: w[k] for k in KEEP} for w in actual['witnesses']]
    result['contributors'] = [{k: w[k] for k in KEEP} for w in actual['contributors']]
    return result


def _normal_frames(frames):
    result = []
    for frame in frames:
        anchor = frame['anchor']
        result.append({
            'at': frame['at'],
            'candidate': _normal_decision(frame['candidate']),
            'state': frame['state'], 'streak': frame['streak'],
            'interval_x2': frame['interval_x2'],
            'anchor': None if anchor is None else {
                'at': anchor['at'], 'interval_x2': anchor['interval_x2'],
                'contributors': [{k: w[k] for k in KEEP}
                                  for w in anchor['contributors']]},
            'anchor_age': frame['anchor_age'],
        })
    return result
