import json

from .canonical import digest, json_bytes
from .values import Missing


def save_capture(db, capture):
    key = digest(capture)
    db.execute('INSERT OR IGNORE INTO recordings VALUES (?, ?)', (key, json_bytes(capture)))
    return key


def read_capture(db, key):
    row = db.execute('SELECT body FROM recordings WHERE digest=?', (key,)).fetchone()
    if row is None:
        raise Missing('找不到该录制')
    return json.loads(row[0])


def list_captures(db):
    return [
        {'id': key, 'label': data['label'], 'horizon': data['horizon'],
         'sources': len(data['peers']), 'exchanges': len(data['exchanges'])}
        for key, body in db.execute('SELECT digest, body FROM recordings ORDER BY rowid DESC LIMIT 30')
        for data in [json.loads(body)]
    ]
