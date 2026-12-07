import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = '''
CREATE TABLE IF NOT EXISTS recordings (
    digest TEXT PRIMARY KEY,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS replays (
    digest TEXT PRIMARY KEY,
    capture TEXT NOT NULL REFERENCES recordings(digest),
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS drills (
    digest TEXT PRIMARY KEY,
    capture TEXT NOT NULL REFERENCES recordings(digest),
    body TEXT NOT NULL
);
'''


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        try:
            connection.execute('PRAGMA foreign_keys=ON')
            with connection:
                yield connection
        finally:
            connection.close()
