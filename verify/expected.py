"""Independent expectation arithmetic for the verification suite.

This module deliberately does not import ``chronocable`` or the runner.  It
recomputes the four-timestamp quantities, source-window eligibility, interval
voting, the acquire/lock/hold state machine and canonical digests from the
RFC 5905 formulas and the published policy wording, so a defect in the service
modules cannot silently define its own expected answers.
"""

import hashlib
import json
from fractions import Fraction


def measure(row):
    """Return the expected measurement record for one imported exchange."""
    status = row['status']
    if status != 'reply':
        return {'status': status, 'delay_x2': None, 'offset_x2': None, 'interval_x2': None}
    t1, t2, t3, t4 = row['t1'], row['t2'], row['t3'], row['t4']
    delay = (t4 - t1) - (t3 - t2)
    offset_x2 = (t2 - t1) + (t3 - t4)
    if delay < 0:
        return {'status': 'negative_delay', 'delay_x2': 2 * delay, 'offset_x2': None,
                'interval_x2': None}
    # Half-microsecond radius: twice the one-way delay plus the upstream bound.
    radius = delay + 2 * row['upstream_error']
    return {'status': 'usable', 'delay_x2': 2 * delay, 'offset_x2': offset_x2,
            'interval_x2': [offset_x2 - radius, offset_x2 + radius]}


def window(rows, at, policy):
    """Rows of one source eligible for the window at ``at`` (ID ascending)."""
    collected = sorted((row for row in rows if row['at'] <= at),
                       key=lambda row: (row['at'], row['id']))
    return collected[max(0, len(collected) - policy['window']):]


def expanded(interval, amount):
    return [interval[0] - amount, interval[1] + amount]


def witness(rows, at, policy):
    """Expected representative row of one source, after age expansion."""
    aged = []
    for row in window(rows, at, policy):
        age = at - row['at']
        measured = measure(row)
        if measured['status'] == 'usable':
            status = 'eligible' if age < policy['fresh'] else 'stale'
            extent = expanded(measured['interval_x2'], 2 * policy['drift'] * age)
        else:
            status = measured['status']
            extent = None
        aged.append({'id': row['id'], 'at': row['at'],
                     'age': age, 'status': status,
                     'delay_x2': measured['delay_x2'], 'interval_x2': extent})
    eligible = [item for item in aged if item['status'] == 'eligible']
    chosen = min(eligible, key=lambda item: (item['delay_x2'], -item['at'], item['id']),
                 default=None)
    return {'window': aged, 'chosen': chosen}


def vote_profile(witnesses):
    """Voting profile of selected witnesses.

    The profile is a sorted list of ``(low, high, votes)`` pieces over the
    closed endpoint cells used by the service: every endpoint as a point and
    every interval between consecutive endpoints.  Only upstreams that cover
    the whole cell count; duplicates of the same upstream count once.
    """
    if not witnesses:
        return []
    ends = sorted({w['interval_x2'][i] for w in witnesses for i in (0, 1)})
    pieces = []
    for pos, left in enumerate(ends):
        pieces.append((left, left))
        if pos + 1 < len(ends):
            pieces.append((left, ends[pos + 1]))
    profile = []
    for low, high in pieces:
        upstreams = {w['upstream'] for w in witnesses
                     if w['interval_x2'][0] <= low and high <= w['interval_x2'][1]}
        profile.append((low, high, len(upstreams)))
    return profile


def _merge(pieces):
    """Merge pieces that share an endpoint (a gap is never filled)."""
    merged = []
    for low, high in pieces:
        if merged and merged[-1][1] >= low:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high))
        else:
            merged.append((low, high))
    return merged


def decide(witnesses):
    profile = vote_profile(witnesses)
    if not profile:
        return {'votes': 0, 'peaks_x2': [], 'interval_x2': None, 'contributors': []}
    peak = max(votes for _, _, votes in profile)
    regions = _merge([(low, high) for low, high, votes in profile if votes == peak])
    interval = list(regions[0]) if len(regions) == 1 else None
    contributors = [w['exchange'] for w in witnesses
                    if interval is not None
                    and w['interval_x2'][0] <= interval[1]
                    and interval[0] <= w['interval_x2'][1]]
    return {'votes': peak, 'peaks_x2': [list(pair) for pair in regions],
            'interval_x2': interval, 'contributors': contributors}


def hold_interval(anchor_interval, age, drift):
    return expanded(anchor_interval, 2 * drift * age)


def values_close(actual, expected):
    """Compare JSON lists of half-microsecond endpoints (integers or halves)."""
    if actual is None or expected is None:
        return actual is expected
    if len(actual) != len(expected):
        return False
    return all(Fraction(a) == Fraction(e) for a, e in zip(actual, expected))


def trajectory(rows_by_peer, upstreams, ticks, policy):
    """Independent replay of the published acquire/lock/hold state machine.

    ``rows_by_peer`` maps each peer id to its imported exchange rows and
    ``upstreams`` maps each peer id to its related upstream domain.  Peers are
    visited in ascending id order, matching the recorded registry order.
    """
    frames = []
    state = 'seeking'
    streak = 0
    anchor = None
    for at in ticks:
        witnesses = []
        for peer in sorted(rows_by_peer):
            chosen = witness(rows_by_peer[peer], at, policy)['chosen']
            if chosen is not None:
                witnesses.append({'source': peer, 'upstream': upstreams[peer],
                                  'exchange': chosen['id'],
                                  'interval_x2': chosen['interval_x2']})
        decision = _decision_for(witnesses, policy)
        actual = None
        if decision['status'] == 'consensus':
            streak = min(streak + 1, policy['acquire'])
            retained = state == 'locked' or _can_hold(anchor, at, policy)
            if retained or streak >= policy['acquire']:
                state = 'locked'
                actual = decision['interval_x2']
                anchor = {'at': at, 'interval_x2': actual,
                          'contributors': [w for w in witnesses
                                           if w['interval_x2'][0] <= actual[1]
                                           and actual[0] <= w['interval_x2'][1]]}
            else:
                state = 'acquiring'
        else:
            streak = 0
            if _can_hold(anchor, at, policy):
                state = 'holding'
                actual = hold_interval(anchor['interval_x2'], at - anchor['at'], policy['drift'])
            else:
                state = 'unsynchronized' if anchor else 'seeking'
        frames.append({'at': at, 'candidate': decision, 'state': state, 'streak': streak,
                       'interval_x2': actual,
                       'anchor': None if anchor is None else _copy_anchor(anchor),
                       'anchor_age': None if anchor is None else at - anchor['at']})
    return frames


def _copy_anchor(anchor):
    return {'at': anchor['at'], 'interval_x2': list(anchor['interval_x2']),
            'contributors': [dict(w) for w in anchor['contributors']]}


def _can_hold(anchor, at, policy):
    return anchor is not None and at - anchor['at'] < policy['hold']


def _decision_for(witnesses, policy):
    vote = decide(witnesses)
    if vote['votes'] < policy['quorum']:
        status = 'insufficient'
    elif vote['interval_x2'] is None:
        status = 'ambiguous'
    else:
        status = 'consensus'
    return {'status': status, 'votes': vote['votes'], 'peaks_x2': vote['peaks_x2'],
            'interval_x2': vote['interval_x2'] if status == 'consensus' else None,
            'witnesses': [dict(w) for w in witnesses],
            'contributors': [dict(w) for w in witnesses
                             if status == 'consensus'
                             and w['interval_x2'][0] <= vote['interval_x2'][1]
                             and vote['interval_x2'][0] <= w['interval_x2'][1]]}


def canonical_digest(value):
    """SHA-256 of the documented canonical JSON encoding."""
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(',', ':'), allow_nan=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()
