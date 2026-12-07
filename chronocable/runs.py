import json

from .canonical import digest, json_bytes
from .values import Missing


def assemble(capture_key, windows, ticks, policy):
    """Assemble a replay, giving it a private source-window cursor.

    ``windows`` is the recording's shared access layer.  ``walk`` derives the
    ordered cursor that only this replay mutates, so a compare or a second
    replay over the same recording cannot disturb this one's window state.
    """
    from .replay import replay

    inputs = {'capture': capture_key, 'ticks': ticks, 'policy': policy}
    frames = replay(windows.walk(policy), ticks, policy)
    return {'id': digest(inputs), **inputs, 'frames': frames, 'result_digest': digest(frames)}


def save_run(db, result):
    db.execute('INSERT OR IGNORE INTO replays VALUES (?, ?, ?)',
               (result['id'], result['capture'], json_bytes(result)))


def read_run(db, key):
    row = db.execute('SELECT body FROM replays WHERE digest=?', (key,)).fetchone()
    if row is None:
        raise Missing('找不到该回放')
    return json.loads(row[0])
