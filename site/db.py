#!/usr/bin/env python3
"""SQLite schema + helpers for the SignalDesk site."""
import os
import sqlite3
from datetime import datetime, timezone

DB_PATH = os.environ.get(
    "SIGNALDESK_DB",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "signaldesk.db"),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS stories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  handle TEXT NOT NULL,
  headline TEXT NOT NULL,
  body TEXT NOT NULL,
  summary_line TEXT DEFAULT '',
  source_url TEXT NOT NULL,
  media TEXT DEFAULT 'text',
  views TEXT DEFAULT '',
  posted_at_ist TEXT DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE(handle, source_url)
);
CREATE TABLE IF NOT EXISTS sources (
  handle TEXT PRIMARY KEY,
  url TEXT,
  first_seen TEXT,
  last_seen TEXT,
  post_count INTEGER DEFAULT 0
);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect() as conn:
        conn.executescript(SCHEMA)


def insert_story(handle, headline, body, source_url, summary_line="",
                 media="text", views="", posted_at_ist=""):
    """Insert a story. Returns (created: bool, id: int). Never raises on
    duplicate (handle, source_url) — returns (False, existing_id)."""
    with connect() as conn:
        existing = conn.execute(
            "SELECT id FROM stories WHERE handle=? AND source_url=?",
            (handle, source_url),
        ).fetchone()
        if existing:
            return False, existing["id"]
        cur = conn.execute(
            "INSERT INTO stories (handle, headline, body, summary_line, source_url, media, views, posted_at_ist, created_at) "
            "VALUES (?,?,?,?,?,?,?,?, datetime('now'))",
            (handle, headline, body, summary_line, source_url, media, views, posted_at_ist),
        )
        conn.execute(
            """INSERT INTO sources (handle, url, first_seen, last_seen, post_count)
               VALUES (?, ?, datetime('now'), datetime('now'), 1)
               ON CONFLICT(handle) DO UPDATE SET
                 last_seen=datetime('now'), post_count=post_count+1""",
            (handle, f"https://t.me/{handle}"),
        )
        return True, cur.lastrowid


def list_stories(limit=30, offset=0):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM stories ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [dict(r) for r in rows]


def get_story(sid):
    with connect() as conn:
        r = conn.execute("SELECT * FROM stories WHERE id=?", (sid,)).fetchone()
        return dict(r) if r else None


def list_sources():
    with connect() as conn:
        r = conn.execute("SELECT * FROM sources ORDER BY last_seen DESC").fetchall()
        return [dict(x) for x in r]


def count_stories():
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0]


if __name__ == "__main__":
    init_db()
    print("db init ok:", DB_PATH)
