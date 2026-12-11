#!/usr/bin/env python3
"""SQLite schema + helpers for the SignalDesk site."""
import os
import json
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
  media_images TEXT DEFAULT '[]',
  media_videos TEXT DEFAULT '[]',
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
CREATE INDEX IF NOT EXISTS idx_stories_handle ON stories(handle);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _migrate():
    """Add media columns to pre-existing databases (safe no-op otherwise)."""
    with connect() as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(stories)")]
        added = False
        if "media_images" not in cols:
            conn.execute("ALTER TABLE stories ADD COLUMN media_images TEXT DEFAULT '[]'")
            added = True
        if "media_videos" not in cols:
            conn.execute("ALTER TABLE stories ADD COLUMN media_videos TEXT DEFAULT '[]'")
            added = True
        if added:
            conn.commit()


def init_db():
    with connect() as conn:
        conn.executescript(SCHEMA)
    _migrate()


def _clean_url_list(items):
    out, seen = [], set()
    for u in items or []:
        if not isinstance(u, str):
            continue
        u = u.strip()
        if not u.startswith("http") or u in seen:
            continue
        seen.add(u)
        out.append(u)
    return out


def insert_story(handle, headline, body, source_url, summary_line="",
                 media="text", views="", posted_at_ist="",
                 media_images=None, media_videos=None):
    """Insert a story. Returns (created: bool, id: int). Never raises on
    duplicate (handle, source_url) — returns (False, existing_id)."""
    images = _clean_url_list(media_images)
    videos = _clean_url_list(media_videos)
    with connect() as conn:
        existing = conn.execute(
            "SELECT id FROM stories WHERE handle=? AND source_url=?",
            (handle, source_url),
        ).fetchone()
        if existing:
            # Fill in media fields when the story already exists but the
            # pipeline learned new preview URLs for it.
            row = conn.execute(
                "SELECT media_images, media_videos FROM stories WHERE id=?",
                (existing["id"],),
            ).fetchone()
            if row:
                have_i = json.loads(row["media_images"]) if row["media_images"] else []
                have_v = json.loads(row["media_videos"]) if row["media_videos"] else []
                new_i = [u for u in images if u not in have_i]
                new_v = [u for u in videos if u not in have_v]
                if new_i or new_v:
                    conn.execute(
                        "UPDATE stories SET media_images=?, media_videos=? WHERE id=?",
                        (json.dumps(have_i + new_i), json.dumps(have_v + new_v), existing["id"]),
                    )
            return False, existing["id"]
        cur = conn.execute(
            "INSERT INTO stories (handle, headline, body, summary_line, source_url, media, media_images, media_videos, views, posted_at_ist, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?, datetime('now'))",
            (handle, headline, body, summary_line, source_url, media,
             json.dumps(images), json.dumps(videos), views, posted_at_ist),
        )
        conn.execute(
            """INSERT INTO sources (handle, url, first_seen, last_seen, post_count)
               VALUES (?, ?, datetime('now'), datetime('now'), 1)
               ON CONFLICT(handle) DO UPDATE SET
                 last_seen=datetime('now'), post_count=post_count+1""",
            (handle, f"https://t.me/{handle}"),
        )
        return True, cur.lastrowid


def _decode_story(row):
    d = dict(row)
    try:
        d["media_images"] = json.loads(d.get("media_images") or "[]")
    except Exception:
        d["media_images"] = []
    try:
        d["media_videos"] = json.loads(d.get("media_videos") or "[]")
    except Exception:
        d["media_videos"] = []
    return d


def list_stories(limit=30, offset=0):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM stories ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [_decode_story(r) for r in rows]


def get_story(sid):
    with connect() as conn:
        r = conn.execute("SELECT * FROM stories WHERE id=?", (sid,)).fetchone()
        return _decode_story(r) if r else None


def list_sources():
    with connect() as conn:
        r = conn.execute("SELECT * FROM sources ORDER BY last_seen DESC").fetchall()
        return [dict(x) for x in r]


def count_stories():
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0]


def count_stories_with_media():
    """Stories with at least one image or video stored or available."""
    with connect() as conn:
        r = conn.execute(
            "SELECT COUNT(*) FROM stories WHERE (media_images IS NOT NULL AND media_images != '[]') OR (media_videos IS NOT NULL AND media_videos != '[]')"
        ).fetchone()
        return r[0]


if __name__ == "__main__":
    init_db()
    print("db init ok:", DB_PATH)
