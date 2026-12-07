"""Repeatable verification of the Chronocable timing service.

Entry point::

    python3 verify/run.py

The whole suite runs from a throwaway temporary directory with two loopback
instances and no pre-existing state, so the result is reproducible from a
clean checkout.  Fixtures under ``verify/fixtures`` are fixed inputs; every
expected number is derived by ``verify/expected.py``, which imports no
``chronocable`` module.

What is covered
---------------

* Every exchange: the four-timestamp delay, offset and interval, recomputed
  from the raw integers, read back through ``GET /api/exchange``.
* Source windows: age, stale cut-off and the representative exchange, including
  a same-upstream pair whose slower sample must lose on delay ranking.
* Tick 10: two upstreams whose closed intervals meet exactly at one endpoint,
  so the consensus interval is the single point ``[20, 20]`` (half-μs units).
* Tick 20: q1 and q2 share upstream alpha; both remain witnesses but alpha
  casts one vote.  The peak stays at 2 even though three sources contribute.
* Tick 24: alpha's fresh sample sits far from the anchor, so two separated
  peaks of equal height appear and the candidate is ambiguous, which drives
  the state machine into hold.
* The replay frames, the CSV row for every tick (interval, votes, anchor age
  and anchor sources) and the hold anchor's borrowed original exchanges.
* The sealed bundle digest and cross-instance restore.  Two forged copies, one
  that double-counts the same upstream and one that names the wrong exchange,
  are re-signed with a valid outer digest and must still be rejected without
  writing to the receiver's database.

The exit status is 0 only when every check passes.
"""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for path in (str(HERE), str(ROOT)):  # package modules, then project modules
    if path not in sys.path:
        sys.path.insert(0, path)

import check
import expected
import readback
from launch import instance
from transport import request


def load_capture(base, fixture):
    """Import the fixed recording twice to prove content addressing is stable."""
    source = json.loads((check.FIXTURES / fixture).read_text(encoding='utf-8'))
    first = request(base, 'captures', body=source)['id']
    second = request(base, 'captures', body=source)['id']
    if first != second:
        raise AssertionError('identical import did not reuse the content address')
    return first, source


def prove_decisions(base, capture, policy, capture_body):
    """Raw exchanges, source windows, decisions and the built replay."""
    decision = lambda at: request(base, 'decision', {'capture': capture, 'at': at,
                                                     'policy': json.dumps(policy)})
    source = lambda peer, at: request(base, 'source', {'capture': capture, 'peer': peer,
                                                       'at': at,
                                                       'policy': json.dumps(policy)})

    check.check_measurement(capture_body, lambda i: request(
        base, 'exchange', {'capture': capture, 'exchange': i}))
    check.check_source(capture_body, policy, source)
    for at in check.TICKS:
        check.check_decision(capture_body, at, policy, decision)
    run, frames = check.check_trajectory(
        capture_body, policy,
        lambda: request(base, 'replay', body={'capture': capture,
                                              'ticks': check.TICKS,
                                              'policy': policy}))
    return run, frames


def prove_collapse(base, capture, policy):
    """Same-domain duplicates must not add votes.

    At tick 20 three sources contribute but only two independent upstreams do
    (q1 and q2 share alpha).  Quorum 3 must fall short even though a naive
    per-source tally would reach exactly 3.
    """
    at = 20
    decision = request(base, 'decision', {'capture': capture, 'at': at,
                                          'policy': json.dumps(policy)})
    if len(decision['witnesses']) != 3:
        raise AssertionError('expected three source witnesses at tick 20')
    if decision['votes'] != 2 or decision['status'] != 'consensus':
        raise AssertionError('alpha was counted more than once at tick 20')
    if {w['source'] for w in decision['contributors']} != {'q1', 'q2', 'r1'}:
        raise AssertionError('contributing sources at tick 20 differ')
    strict = request(base, 'decision', {'capture': capture, 'at': at,
                                        'policy': json.dumps({**policy, 'quorum': 3})})
    if strict['votes'] != 2 or strict['status'] != 'insufficient':
        raise AssertionError('quorum 3 accepted a duplicated upstream')
    if strict['interval_x2'] is not None:
        raise AssertionError('insufficient candidate still carries an interval')
    return decision, strict


def prove_seal_and_readback(base, root, capture, policy, run, frames):
    """Freeze the run, inspect lineage and CSV, then tamper and restore."""
    frozen = request(base, 'bundle', {'run': run['id']})
    body = {key: frozen[key] for key in ('format', 'capture', 'replay')}
    if frozen['digest'] != expected.canonical_digest(body):
        raise AssertionError('bundle digest does not cover its three parts')
    if frozen['replay'] != run:
        raise AssertionError('sealed replay is not the saved replay read back by id')
    if frozen['replay']['result_digest'] != expected.canonical_digest(run['frames']):
        raise AssertionError('bundle result digest does not cover the frames')
    want = expected.trajectory(check.rows_by_peer(capture),
                               {p['id']: p['upstream'] for p in capture['peers']},
                               check.TICKS, policy)
    check._same(check._normal_frames(frozen['replay']['frames']), want,
                'sealed replay frames')
    for frame, independent in zip(frames, want):
        for key in ('at', 'state', 'streak', 'anchor_age'):
            if frame[key] != independent[key]:
                raise AssertionError(f'frame {frame["at"]} {key} is not the independent value')
        if not expected.values_close(frame['interval_x2'], independent['interval_x2']):
            raise AssertionError(f'frame {frame["at"]} interval is not the independent value')

    evidence = request(base, 'evidence', {'run': run['id'], 'at': 24})
    if evidence['frame']['anchor']['at'] != 20:
        raise AssertionError('hold at 24 must borrow the tick-20 anchor')
    if not expected.values_close(evidence['frame']['interval_x2'], [-16, 96]):
        raise AssertionError('hold at 24 did not expand the anchor by drift*age')
    anchor_exchanges = {item['exchange']['id'] for item in evidence['anchor_exchanges']}
    if anchor_exchanges != {'q1-20a', 'q2-20', 'r1-20'}:
        raise AssertionError(f'hold lineage points at {anchor_exchanges}')
    for item in evidence['anchor_exchanges']:
        if item['measurement'] != expected.measure(item['exchange']):
            raise AssertionError(f"anchor exchange {item['exchange']['id']} value differs")
    request(base, 'evidence', {'run': run['id'], 'at': 25}, expected_status=404)

    readback.prove_saved_replay(base, run['id'], want)
    readback.prove_report_rows(base, run['id'], frames)
    with instance(root / 'receiver.sqlite3') as receiver:
        restored = readback.prove_readback(receiver, frozen, run['id'])
        if restored != run:
            raise AssertionError('restored replay is not identical to the original')
    return frozen


def main():
    with TemporaryDirectory(prefix='chronocable-verify-') as name:
        root = Path(name)
        with instance(root / 'origin.sqlite3') as base:
            defaults = request(base, 'defaults')
            policy = {**defaults, 'window': 2, 'fresh': 9, 'quorum': 2,
                      'acquire': 1, 'hold': 10, 'drift': 2}
            capture, source = load_capture(base, 'consensus-hold.json')
            capture_body = request(base, 'capture', {'id': capture})
            run, frames = prove_decisions(base, capture, policy, capture_body)
            prove_collapse(base, capture, policy)
            frozen = prove_seal_and_readback(base, root, capture_body, policy, run, frames)
            print(f'capture: {capture}')
            print(f'replay:  {run["id"]} result={run["result_digest"]}')
            print(f'frames:  {[(f["at"], f["state"]) for f in frames]}')
            print(f'tick 10: point consensus {frames[0]["candidate"]["interval_x2"]}')
            print(f'tick 20: relayed consensus {frames[1]["candidate"]["interval_x2"]}, '
                  f'votes {frames[1]["candidate"]["votes"]}')
            print(f'tick 24: split peaks {frames[2]["candidate"]["peaks_x2"]}, '
                  f'hold {frames[2]["interval_x2"]} from anchor 20')
            print(f'bundle:  {frozen["digest"]}')
            print('PASS: all values match the independent expectations; both forgery '
                  'classes were rejected on read-back')


if __name__ == '__main__':
    try:
        main()
    except AssertionError as exc:
        print(f'FAIL: {exc}')
        sys.exit(1)
