import json, sys
sys.path.insert(0, '/workspace')
from chronocable.indexing import RecordingIndex
from chronocable.quorum import decide
from chronocable.discipline import Discipline
from chronocable.policy import DEFAULT

base = json.load(open('/workspace/examples/cutover.json'))
TICKS = [1, 4, 8, 13, 17, 23, 24, 25, 29, 34, 40, 45]

def run(rec, pol, label):
    print('===', label, pol)
    idx = RecordingIndex(rec)
    disc = Discipline(pol)
    for at in TICKS:
        d = decide(idx, at, pol)
        f = disc.advance(at, d)
        iv = f['interval_x2']
        hw = None if iv is None else (iv[1]-iv[0])/4
        print(' tick=%2d %-15s cand=%-12s hw_us=%s anchor=%s age=%s' % (
            at, f['state'], d['status'], hw,
            f['anchor']['at'] if f['anchor'] else None, f['anchor_age']))

# D: raise upstream error bound of all at-4 replies from 1 -> 4 (adds 3us radius each)
rec2 = json.loads(json.dumps(base))
for ex in rec2['exchanges']:
    if ex['at'] == 4 and ex['status'] == 'reply':
        ex['upstream_error'] = 4
run(rec2, dict(DEFAULT), 'D: upstream_error 1->4 at tick-4 exchanges')

# E: drift=3
run(base, {**DEFAULT, 'drift': 3}, 'E: drift=3')

# F: hold=7 -> check frame-level deadlines
run(base, {**DEFAULT, 'hold': 7}, 'F: hold=7')
