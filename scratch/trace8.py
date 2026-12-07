import json, sys
sys.path.insert(0, '/workspace')
from chronocable.indexing import RecordingIndex
from chronocable.filtering import source_view
from chronocable.measurement import measure
from chronocable.policy import DEFAULT

rec = json.load(open('/workspace/examples/cutover.json'))
idx = RecordingIndex(rec)
pol = dict(DEFAULT)
for ex in rec['exchanges']:
    if ex['at'] in (1,4) and ex['status']=='reply':
        m = measure(ex)
        print(ex['id'], 'delay_x2=', m['delay_x2'], 'RTT_us=', None if m['delay_x2'] is None else m['delay_x2']/2,
              'off_x2=', m['offset_x2'], 'off_us=', None if m['offset_x2'] is None else m['offset_x2']/2,
              'base_iv_x2=', m['interval_x2'])
print('--- source views at tick 8 ---')
for peer in idx.peers:
    v = source_view(idx, peer, 8, pol)
    print(peer, [(r['id'], r['at'], 'age=%d'%r['age'], r['status'], r['interval_x2']) for r in v['window']],
          'CHOSEN=', None if v['chosen'] is None else (v['chosen']['id'], v['chosen']['interval_x2']))
