"""End-to-end check for probe-batch sampling (task r006).

Runs the batch event recording ``examples/batch-probe.json`` through the same
public HTTP workflow as ``tools.observe`` and verifies:

* one probe batch occupies one source window slot; retries inside a batch
  compete with the existing delay / tie-break rules and keep their own age;
* evicted batches never jump back when a supplementary report arrives;
* source details explain intra-batch retries, out-of-window reports and
  just-expired responses with stable reason codes and Chinese messages;
* the resulting selection changes propagate to consensus witnesses and to
  the locked anchor at the exact replay tick, including hold -> unsync and
  reacquire transitions;
* batch-less historical recordings (the shipped cutover example) keep their
  golden capture/replay fingerprints and their review bundles still verify.

Usage:  python3 -m tools.batchcheck
"""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.observe import instance, request  # noqa: E402

FIXTURE = ROOT / 'examples' / 'batch-probe.json'

# Policy used by the event scenario: three batch slots, freshness at 8 ticks.
POLICY = {'window': 3, 'fresh': 8, 'quorum': 2, 'acquire': 2, 'hold': 15, 'drift': 1}
TICKS = [1, 2, 4, 6, 8, 9, 10, 11, 12, 13, 14, 16, 18, 20, 22, 24,
         28, 33, 36, 40, 44, 48, 50]

# Golden fingerprints of the untouched cutover baseline (recorded before the
# batch feature); they must stay byte-identical for batch-less recordings.
GOLDEN_CAPTURE = '9c37501b5ad777107253cfe61a2b834fa8fc4217af4fd793c507b06cb5e1946b'
GOLDEN_RUN = 'db3f0dd0d08bf97a2e527d6991e5713eeb489877552f30220c28114e5a70c7ca'
LEGACY_TICKS = [1, 4, 8, 13, 17, 23, 24, 25, 29, 34, 40, 45]


def source(base, capture, at, peer='alpha', policy=POLICY):
    return request(base, 'source', {
        'capture': capture, 'peer': peer, 'at': at,
        'policy': json.dumps(policy, sort_keys=True),
    })


def codes(view):
    return {(item['code'], item['exchange']): item for item in view['rejections']}


def assert_event_explanations(base, capture):
    # Tick 9: a-old (collected at 1) reaches age == fresh (8) while its batch
    # is still in the window -> boundary expiry is explained.
    v9 = source(base, capture, 9)
    assert v9['batch_mode'] is True and v9['chosen']['id'] == 'a-fresh'
    c9 = codes(v9)
    assert ('freshness_expired', 'a-old') in c9
    assert c9[('freshness_expired', 'a-old')]['boundary'] is True
    assert '严格小于' in c9[('freshness_expired', 'a-old')]['message']

    # Tick 11: the storm batch has two usable retries; r1 loses to r2 on delay.
    v11 = source(base, capture, 11)
    assert v11['chosen']['id'] == 'a-fresh'  # older tight batch still wins globally
    c11 = codes(v11)
    retry = c11[('intra_batch_retry', 'a-r1')]
    assert retry['beaten_by'] == 'a-r2'
    storm = next(b for b in v11['batches'] if b['id'] == 'b-storm')
    assert storm['winner'] == 'a-r2' and storm['slot'] == 3
    assert any(r['id'] == 'a-r1' and r['batch_attempt'] == 1 for r in v11['window'])

    # Tick 13: r4 becomes the storm batch winner via the delay/tie-break rule;
    # the slower storm retries are explained as intra-batch losers and r4 is
    # itself outranked globally by the still-fresh a-fresh batch representative.
    v13 = source(base, capture, 13)
    assert v13['chosen']['id'] == 'a-fresh'
    c13 = codes(v13)
    assert c13[('intra_batch_retry', 'a-r1')]['beaten_by'] == 'a-r4'
    assert c13[('intra_batch_retry', 'a-r2')]['beaten_by'] == 'a-r4'
    assert ('response_unavailable', 'a-r3') in c13  # failed attempt still in batch
    assert c13[('cross_batch_rank', 'a-r4')]['beaten_by'] == 'a-fresh'
    assert any(b['id'] == 'b-storm' and b['winner'] == 'a-r4'
               and b['state'] == 'represented' for b in v13['batches'])

    # Tick 16: a-fresh hits the fresh boundary; the storm's best retry a-r5
    # becomes the source representative. The evicted b-old batch's late report
    # a-old-late (zero delay, would win under a naive latest-exchange window)
    # is listed as an out-of-window supplement and must NOT be chosen.
    v16 = source(base, capture, 16)
    assert v16['chosen']['id'] == 'a-r5', v16['chosen']
    c16 = codes(v16)
    assert ('freshness_expired', 'a-fresh') in c16
    assert c16[('freshness_expired', 'a-fresh')]['boundary'] is True
    late = c16[('late_report_outside_window', 'a-old-late')]
    assert late['batch'] == 'b-old' and late['first_at'] == 1
    assert '不能跳回窗口' in late['message']
    evicted_old = c16[('batch_evicted', 'a-old')]
    assert evicted_old['batch'] == 'b-old'
    outside_ids = {r['id'] for r in v16['outside_window']}
    assert {'a-old', 'a-old-late'} <= outside_ids
    assert all(r['id'] != 'a-old-late' for r in v16['window'])
    assert {b['id'] for b in v16['outside_batches']} == {'b-old'}
    assert v16['summary']['late_report_outside_window'] >= 1

    # Tick 22: every response in the three retained batches is stale or failed
    # -> no source representative; the failed storm attempt still occupied a slot.
    v22 = source(base, capture, 22)
    assert v22['chosen'] is None
    assert all(r['status'] != 'eligible' for r in v22['window'])
    assert ('response_unavailable', 'a-r3') in codes(v22)
    assert v22['summary']['freshness_expired'] >= 5

    # Tick 24: a new batch enters; the slot window rolls and b-mid is evicted.
    v24 = source(base, capture, 24)
    assert v24['chosen']['id'] == 'a-rec'
    assert [b['id'] for b in v24['outside_batches']] == ['b-old', 'b-mid']
    assert [b['id'] for b in v24['batches']] == ['b-fresh', 'b-storm', 'b-rec']

    # Beta carries no batch association: it stays on the legacy exchange window
    # (last 3 exchanges at tick 22 -> b-16, b-20, b-22, chosen b-22).
    beta22 = source(base, capture, 22, peer='beta')
    assert beta22['batch_mode'] is False
    assert [r['id'] for r in beta22['window']] == ['b-16', 'b-20', 'b-22']
    assert beta22['chosen']['id'] == 'b-22'


def assert_legacy_oracle_contrast():
    """Independent check against the untouched exchange-count slice: the old
    rule would have let the storm / late report pick different representatives."""
    from chronocable.indexing import RecordingIndex
    from chronocable.recording import recording

    raw = json.loads(FIXTURE.read_text(encoding='utf-8'))
    index = RecordingIndex(recording(raw))

    def legacy_pick(at):
        ranked = []
        for item in index.window('alpha', at, POLICY['window']):
            ex = item['exchange']
            age = at - ex['at']
            measurement = item['measurement']
            if measurement['status'] == 'usable' and age < POLICY['fresh']:
                ranked.append((measurement['delay_x2'], -ex['at'], ex['id']))
        return min(ranked)[2] if ranked else None

    # Old per-exchange window at W=3: storm retries at 13/14 and the late
    # zero-delay report at 16 become the picks (batch semantics differ).
    assert legacy_pick(13) == 'a-r4'
    assert legacy_pick(14) == 'a-r5'
    assert legacy_pick(16) == 'a-old-late'


def assert_replay_propagation(base, capture):
    run = request(base, 'replay', body={
        'capture': capture, 'ticks': TICKS, 'policy': POLICY})
    frames = {f['at']: f for f in run['frames']}
    expected_states = {
        1: 'acquiring', 2: 'locked', 4: 'locked', 6: 'locked', 8: 'locked',
        9: 'locked', 10: 'locked', 11: 'locked', 12: 'locked', 13: 'locked',
        14: 'locked', 16: 'locked', 18: 'locked', 20: 'locked', 22: 'holding',
        24: 'locked', 28: 'locked', 33: 'holding', 36: 'holding',
        40: 'holding', 44: 'unsynchronized', 48: 'acquiring', 50: 'locked',
    }
    assert [f['at'] for f in run['frames']] == TICKS
    for at, state in expected_states.items():
        assert frames[at]['state'] == state, (at, frames[at]['state'], state)

    def contributor_ids(at):
        return {w['exchange'] for w in frames[at]['candidate']['contributors']}

    # Selection changes reach consensus witnesses and the refreshed anchor on the
    # very same tick (16: fresh-expiry hands the source witness to storm retry
    # a-r5; anchor stamp follows the decision tick).
    assert contributor_ids(12) == {'a-fresh', 'b-12'}
    assert contributor_ids(16) == {'a-r5', 'b-16'}
    assert frames[16]['anchor']['at'] == 16
    assert {w['exchange'] for w in frames[16]['anchor']['contributors']} == {
        'a-r5', 'b-16'}
    assert frames[16]['candidate']['interval_x2'] == [-2, 2]

    # Tick 22 rejection empties alpha: consensus loses a domain (votes 1), the
    # discipline holds the old anchor and widens its bound by drift * age.
    f22 = frames[22]
    assert f22['candidate']['status'] == 'insufficient'
    assert f22['candidate']['votes'] == 1
    assert f22['candidate']['interval_x2'] is None
    assert f22['state'] == 'holding' and f22['interval_x2'] == [-6, 6]
    assert f22['anchor']['at'] == 20 and f22['anchor_age'] == 2
    assert {w['exchange'] for w in f22['anchor']['contributors']} == {
        'a-r5', 'b-20'}

    # New batch at 24 restores consensus and hold-recovers directly to locked.
    f24 = frames[24]
    assert f24['state'] == 'locked' and f24['interval_x2'] == [-2, 2]
    assert f24['anchor']['at'] == 24
    assert contributor_ids(24) == {'a-rec', 'b-24'}

    # Hold bound ages; at age >= hold the frame is unsynchronized but the last
    # anchor remains available as historical evidence.
    assert frames[33]['interval_x2'] == [-20, 20]
    assert frames[36]['interval_x2'] == [-26, 26]
    assert frames[40]['interval_x2'] == [-34, 34]
    assert frames[44]['state'] == 'unsynchronized' and frames[44]['interval_x2'] is None
    assert frames[44]['anchor']['at'] == 28
    # Recovery needs the acquire streak again after the hold window expired.
    assert frames[48]['state'] == 'acquiring' and frames[48]['anchor']['at'] == 28
    assert frames[50]['state'] == 'locked' and frames[50]['anchor']['at'] == 50
    assert contributor_ids(50) == {'a-back', 'b-50'}
    return run


def assert_evidence_and_handoff(base, run, receiver_db):
    evidence = request(base, 'evidence', {'run': run['id'], 'at': 16})
    alpha = next(view for view in evidence['sources'] if view['peer']['id'] == 'alpha')
    assert alpha['batch_mode'] is True and alpha['chosen']['id'] == 'a-r5'
    assert any(r['code'] == 'late_report_outside_window' for r in alpha['rejections'])
    assert {item['exchange']['id'] for item in evidence['anchor_exchanges']} == {
        'a-r5', 'b-16'}
    request(base, 'evidence', {'run': run['id'], 'at': 999}, expected=404)

    # The batch run seals into a review bundle and independently verifies in a
    # fresh receiver instance with identical replay fingerprint.
    frozen = request(base, 'bundle', {'run': run['id']})
    with instance(receiver_db) as receiver:
        restored = request(receiver, 'verify', body=frozen)
        assert restored['result_digest'] == run['result_digest']
        assert request(receiver, 'run', {'id': restored['replay']}) == run
    return frozen


def assert_legacy_regression(base, receiver_db):
    example = request(base, 'example')  # cutover recording as parsed JSON
    capture = request(base, 'captures', body=example)['id']
    assert capture == GOLDEN_CAPTURE, capture
    defaults = request(base, 'defaults')
    run = request(base, 'replay', body={
        'capture': capture, 'ticks': LEGACY_TICKS, 'policy': defaults})
    assert run['id'] == GOLDEN_RUN, run['id']
    frames = {f['at']: f for f in run['frames']}
    assert [frames[at]['state'] for at in (1, 4, 13, 23, 24, 25)] == [
        'acquiring', 'locked', 'holding', 'unsynchronized', 'acquiring', 'locked']
    reed4 = request(base, 'source', {'capture': capture, 'at': 4, 'peer': 'reed'})
    assert reed4['batch_mode'] is False and reed4['chosen']['id'] == 'reed-4'
    frozen = request(base, 'bundle', {'run': run['id']})
    with instance(receiver_db) as receiver:
        restored = request(receiver, 'verify', body=frozen)
        assert restored['replay'] == GOLDEN_RUN
        assert request(receiver, 'run', {'id': restored['replay']}) == run
    return run


def main():
    fixture = json.loads(FIXTURE.read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='chronocable-batch-') as name:
        root = Path(name)
        with instance(root / 'origin.sqlite3') as base:
            assert_legacy_regression(base, root / 'legacy-receiver.sqlite3')
            capture = request(base, 'captures', body=fixture)['id']
            assert_event_explanations(base, capture)
            assert_legacy_oracle_contrast()
            run = assert_replay_propagation(base, capture)
            assert_evidence_and_handoff(base, run, root / 'batch-receiver.sqlite3')
    print('批次取样核对通过：批内重试竞争、窗口外补报不跳回、刚到期落选均有解释；'
          '落选变化在同刻传到共识见证与锚点，并完整走过保持/失步/重新获取；'
          '无批次示例的录制与回放指纹保持不变，复核件可跨实例读回验证。')


if __name__ == '__main__':
    main()
