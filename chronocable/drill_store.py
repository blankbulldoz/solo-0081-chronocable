"""维护演练的本机持久化，按输入内容寻址，重复提交幂等。"""
import json

from .canonical import json_bytes
from .values import Missing

TABLE = '''
CREATE TABLE IF NOT EXISTS drills (
    digest TEXT PRIMARY KEY,
    capture TEXT NOT NULL REFERENCES recordings(digest),
    body TEXT NOT NULL
)
'''


def save_drill(db, result):
    db.execute('INSERT OR IGNORE INTO drills VALUES (?, ?, ?)',
               (result['id'], result['capture'], json_bytes(result)))


def read_drill(db, key):
    row = db.execute('SELECT body FROM drills WHERE digest=?', (key,)).fetchone()
    if row is None:
        raise Missing('找不到该中断演练')
    return json.loads(row[0])
