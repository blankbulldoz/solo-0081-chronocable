import json, sys
sys.path.insert(0, '/workspace')
from chronocable.indexing import RecordingIndex
from chronocable.quorum import decide
from chronocable.discipline import Discipline
from chronocable.policy import DEFAULT

rec = json.load(open('/workspace/examples/cutover.json'))
idx = RecordingIndex(rec)
pol = dict(DEFAULT)
TICKS = [1, 4, 8, 13, 17, 23, 24, 25, 29, 34, 40, 45]
disc = Discipline(pol)
for at in TICKS:
    d = decide(idx, at, pol)
    f = disc.advance(at, d)
    iv = f['interval_x2']
    if iv is None:
        s = 'iv=None'
    else:
        s = 'iv_us=[%.1f, %.1f] center=%.1f halfwidth=%.1f (x2=%s)' % (
            iv[0]/2, iv[1]/2, (iv[0]+iv[1])/4, (iv[1]-iv[0])/4, iv)
    print('tick=%2d state=%-15s cand=%-12s votes=%s %s anchor_at=%s age=%s' % (
        at, f['state'], d['status'], d['votes'], s,
        f['anchor']['at'] if f['anchor'] else None, f['anchor_age']))
    if d['status'] != 'insufficient':
        print('    peaks_x2=', d['peaks_x2'], 'contributors=', [c['exchange'] for c in d['contributors']])
