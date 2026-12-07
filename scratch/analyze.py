import json, sys
sys.path.insert(0, '/workspace')
from chronocable.indexing import RecordingIndex
from chronocable.quorum import decide
from chronocable.discipline import Discipline
from chronocable.policy import DEFAULT

rec = json.load(open('/workspace/examples/cutover.json'))
idx = RecordingIndex(rec)
pol = dict(DEFAULT)
print('policy', pol)
disc = Discipline(pol)
for at in range(0, rec['horizon']+1):
    d = decide(idx, at, pol)
    f = disc.advance(at, d)
    iv = f['interval_x2']
    if iv is None:
        iv_us = center = radius = None
    else:
        iv_us = (iv[0]/2, iv[1]/2)
        radius = (iv[1]-iv[0])/4
        center = (iv[0]+iv[1])/4
    print(at, f['state'], 'streak=%s'%f['streak'],
          'cand=%s'%d['status'], 'votes=%s'%d['votes'],
          'iv_x2='+str(iv), 'iv_us='+str(iv_us),
          'center_us='+str(center), 'radius_us='+str(radius),
          'anchor_age='+str(f['anchor_age']),
          'anchor_at='+str(f['anchor']['at'] if f['anchor'] else None))
