import json, sys
sys.path.insert(0, '/workspace')
from chronocable.indexing import RecordingIndex
from chronocable.quorum import decide
from chronocable.discipline import Discipline
from chronocable.policy import DEFAULT

rec = json.load(open('/workspace/examples/cutover.json'))
idx = RecordingIndex(rec)
TICKS = [1, 4, 8, 13, 17, 23, 24, 25, 29, 34, 40, 45]

def run(pol, label):
    print('===', label, pol)
    disc = Discipline(pol)
    for at in TICKS:
        d = decide(idx, at, pol)
        f = disc.advance(at, d)
        iv = f['interval_x2']
        hw = None if iv is None else (iv[1]-iv[0])/4
        c8 = None
        if f['anchor'] and f['anchor']['at'] == 8 and iv is not None:
            c8 = (iv[1]-iv[0])/4
        print(' tick=%2d %-15s cand=%-12s hw_us=%s anchor=%s age=%s' % (
            at, f['state'], d['status'], hw,
            f['anchor']['at'] if f['anchor'] else None, f['anchor_age']))

run({**DEFAULT, 'hold': 8}, 'A: hold=8 (same-deadline variant)')
run({**DEFAULT, 'drift': 2}, 'B: drift=2 (tight consumer cannot pass even at anchor)')
run({**DEFAULT, 'quorum': 3}, 'C: quorum=3 (no lock at all early on)')
