import json, threading, tempfile
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
import sys
sys.path.insert(0, '/workspace')
from chronocable.server import Server
from chronocable.service import Service
from chronocable.store import Store

with tempfile.TemporaryDirectory() as d:
    srv = Server(('127.0.0.1', 0), Service(Store(Path(d)/'t.sqlite3')))
    srv_thread = threading.Thread(target=srv.serve_forever); srv_thread.start()
    base = f'http://127.0.0.1:{srv.server_port}'
    def call(path, body=None, params=None):
        url = base + '/api/' + path + (('?' + urlencode(params)) if params else '')
        req = Request(url, data=None if body is None else json.dumps(body).encode(),
                      headers={'Content-Type': 'application/json'})
        return json.loads(urlopen(req).read())
    src = json.load(open('/workspace/examples/cutover.json'))
    pol = call('defaults')
    cid = call('captures', body=src)['id']
    TICKS = [1, 4, 8, 13, 17, 23, 24, 25, 29, 34, 40, 45]
    run = call('replay', body={'capture': cid, 'ticks': TICKS, 'policy': pol})
    for fr in run['frames']:
        iv = fr['interval_x2']
        hw = '' if iv is None else 'hw=%.1f' % ((iv[1]-iv[0])/4)
        print(fr['at'], fr['state'], fr['candidate']['status'], iv, hw,
              'anchor=', fr['anchor']['at'] if fr['anchor'] else None, 'age=', fr['anchor_age'])
    ev = call('evidence', params={'run': run['id'], 'at': 8})
    print('tick-8 anchor contributors:', [w['exchange'] for w in ev['frame']['anchor']['contributors']])
    gaps = call('gaps', params={'run': run['id']})
    print('gaps:', [(g['began_at'], g['first_without_interval'], g['recovered_at'], g['right_censored']) for g in gaps])
    srv.shutdown(); srv_thread.join()
