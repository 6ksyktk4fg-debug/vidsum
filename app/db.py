import os
import sqlite3
import threading
import time
from contextlib import contextmanager

from .config import settings

_write_lock = threading.Lock()


@contextmanager
def _db():
    folder = os.path.dirname(settings.db_path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with _write_lock, _db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS summaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at REAL NOT NULL,
            url TEXT NOT NULL,
            title TEXT,
            platform TEXT,
            mode TEXT,
            method TEXT,
            summary TEXT,
            transcript_len INTEGER DEFAULT 0,
            minutes_saved REAL DEFAULT 0
        )''')
        c.execute('CREATE INDEX IF NOT EXISTS idx_summaries_created ON summaries(created_at DESC)')


def add_summary(url, title, platform, mode, method, summary, transcript_len, minutes_saved):
    with _write_lock, _db() as c:
        c.execute(
            'INSERT INTO summaries (created_at, url, title, platform, mode, method, summary, transcript_len, minutes_saved) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (time.time(), url, title, platform, mode, method, summary, transcript_len, minutes_saved),
        )


def history(limit=30):
    with _db() as c:
        rows = c.execute(
            'SELECT id, created_at, url, title, platform, mode, method, summary, minutes_saved '
            'FROM summaries ORDER BY created_at DESC LIMIT ?', (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def stats():
    with _db() as c:
        r = c.execute(
            'SELECT COUNT(*) AS n, COALESCE(SUM(minutes_saved), 0) AS m, COUNT(DISTINCT platform) AS p FROM summaries'
        ).fetchone()
    return {'videos': r['n'], 'minutes': int(round(r['m'])), 'platforms': r['p']}
