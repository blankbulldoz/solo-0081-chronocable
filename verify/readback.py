"""Read-back checks for saved replays, bundles and CSV rows.

Each function takes a *mutator* callback that edits the stored JSON before it
is read again.  The mutator stands in for a defect that could have written a
wrong result, so a passing read-back check shows the service catches both
classes of error the review asks about:

* ``same-domain``: a duplicate source counted as an extra vote, or a decision
  that treats two same-upstream samples as two independent voices;
* ``wrong-exchange``: the window representative pointing at a different
  exchange than the rule requires (for example a stale or higher-delay one).
"""

import csv
import io
import json

import check
import expected
from transport import request


def tamper_same_domain(bundle):
    """Pretend a naive counter added alpha twice and reached quorum 3."""
    frame = bundle['replay']['frames'][1]
    candidate = frame['candidate']
    candidate['votes'] = 3
    candidate['status'] = 'consensus'
    candidate['interval_x2'] = [0, 80]
    candidate['peaks_x2'] = [[0, 80]]
    del candidate['contributors'][0]
    return bundle


def tamper_wrong_exchange(bundle):
    """Point the alpha witness at the high-delay sample that must lose."""
    frame = bundle['replay']['frames'][1]
    for witness in frame['candidate']['witnesses']:
        if witness['source'] == 'q1':
            witness['exchange'] = 'q1-20b'
            witness['interval_x2'] = [100, 140]
    anchor = frame['anchor']
    for witness in anchor['contributors']:
        if witness['source'] == 'q1':
            witness['exchange'] = 'q1-20b'
            witness['interval_x2'] = [100, 140]
    return bundle


def resign(bundle):
    """Recompute the bundle digest so only the semantic content is wrong."""
    body = {key: bundle[key] for key in ('format', 'capture', 'replay')}
    body['replay']['result_digest'] = expected.canonical_digest(body['replay']['frames'])
    bundle['digest'] = expected.canonical_digest(body)
    return bundle


def prove_readback(receiver, bundle, run_id):
    """Re-import tampered saved copies through the documented read paths.

    Both forgeries carry a freshly computed outer digest, so only the full
    independent replay inside ``POST /api/verify`` can reject them.  A rejected
    bundle must not have written a recording to the receiver.
    """
    original = json.loads(json.dumps(bundle))
    for label, mutator in (('same-domain', tamper_same_domain),
                           ('wrong-exchange', tamper_wrong_exchange)):
        forged = resign(mutator(json.loads(json.dumps(original))))
        status, payload = post_verify(receiver, forged)
        if status != 400:
            raise AssertionError(f'{label}: tampered bundle was accepted ({status})')
        if '与复核件不符' not in payload and '摘要不符' not in payload:
            raise AssertionError(f'{label}: rejection did not name the mismatch: {payload}')
        listing = request(receiver, 'captures')
        if listing:
            raise AssertionError(f'{label}: rejected bundle still wrote a recording')
    ok = post_verify(receiver, original)
    if ok[0] != 200:
        raise AssertionError(f'clean bundle failed to restore: {ok[1]}')
    restored = request(receiver, 'run', {'id': run_id})
    if restored != bundle['replay']:
        raise AssertionError('restored replay differs from the sealed one')
    return restored


def prove_saved_replay(base, run_id, want):
    """Read the stored replay back and re-derive every frame.

    The same comparison used on a fresh replay must accept the saved copy and
    must reject copies forged in the two documented ways, because detection is
    by recomputation rather than by trusting the stored result digest.
    """
    saved = request(base, 'run', {'id': run_id})
    check._same(check._normal_frames(saved['frames']), want, 'saved replay frames')
    for label, mutator in (('same-domain', tamper_same_domain),
                           ('wrong-exchange', tamper_wrong_exchange)):
        forged = mutator({'replay': json.loads(json.dumps(saved))})
        try:
            check._same(check._normal_frames(forged['replay']['frames']), want,
                        f'{label} saved replay')
        except AssertionError:
            continue
        raise AssertionError(f'{label}: read-back check accepted a forged saved replay')
    return saved


def prove_report_rows(base, run_id, frames):
    """CSV rows must expose the endpoint interval, hold age and lineage."""
    text = request(base, 'report', {'run': run_id}, raw=True)
    rows = list(csv.DictReader(io.StringIO(text)))
    if len(rows) != len(check.TICKS):
        raise AssertionError('report row count differs from ticks')
    for row, frame in zip(rows, frames):
        if int(row['tick']) != frame['at'] or row['state'] != frame['state']:
            raise AssertionError(f"report row {row['tick']} state differs")
        want = frame['interval_x2']
        got = (None if row['lower_x2'] == '' else int(row['lower_x2']),
               None if row['upper_x2'] == '' else int(row['upper_x2']))
        if want is not None:
            want = (want[0], want[1])
        if got != want:
            raise AssertionError(f"report row {row['tick']} interval {got} != {want}")
        if row['candidate'] != frame['candidate']['status']:
            raise AssertionError(f"report row {row['tick']} candidate differs")
        if int(row['votes']) != frame['candidate']['votes']:
            raise AssertionError(f"report row {row['tick']} votes differ")
        anchor = frame['anchor']
        if anchor is None:
            if row['anchor_tick'] or row['anchor_age'] or row['anchor_sources']:
                raise AssertionError(f"report row {row['tick']} invented an anchor")
        else:
            if int(row['anchor_tick']) != anchor['at']:
                raise AssertionError(f"report row {row['tick']} anchor tick differs")
            if int(row['anchor_age']) != frame['anchor_age']:
                raise AssertionError(f"report row {row['tick']} anchor age differs")
            sources = sorted({w['source'] for w in anchor['contributors']})
            if row['anchor_sources'] != '|'.join(sources):
                raise AssertionError(f"report row {row['tick']} lineage differs")
    return rows


def post_verify(receiver, body):
    """POST a review bundle, returning the status and decoded or error text."""
    try:
        return 200, request(receiver, 'verify', body=body)
    except AssertionError as exc:
        text = str(exc)
        if 'returned 400' in text:
            return 400, text
        raise
