#!/usr/bin/env python3
"""Fact-check enrichment data for SignalDesk stories.

enrichments.json ships with the site. Each entry is keyed by story id:

  {
    "id": N,
    "body": "corrected story body (optional — replaces the channel body)",
    "verified": {
      "note": "fact-check summary …",
      "sources": [{"name": "…", "url": "https://…"}]   (HTTP-verified)
    }
  }

Rendered by the story route: the corrected body and a "Fact-check" block
appear on the page for the stories that have an entry. Stories with no
entry render unchanged (channel body + caveat).

This file is server-side: entries are written by POST /api/enrichments
(see app.py + pipeline/enrich.py), not by hand. The repo copy is the
initial seed that ships with the deploy.
"""

import json
import os

_CACHE = None
_CACHE_MTIME = None


def load_enrichments():
    """Re-read enrichments.json whenever the file changes on disk.

    The file is rewritten by the POST /api/enrichments endpoint (and by the
    deploy); rendering must reflect the latest file even when more than one
    gunicorn worker is running (each worker has its own in-process cache).
    """
    global _CACHE, _CACHE_MTIME
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "enrichments.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        _CACHE = {}
        _CACHE_MTIME = None
        return _CACHE
    if _CACHE is not None and _CACHE_MTIME == mtime:
        return _CACHE
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        entries = {}
        for e in data.get("entries", []):
            try:
                entries[int(e["id"])] = e
            except (KeyError, TypeError, ValueError):
                continue
        _CACHE = entries
        _CACHE_MTIME = mtime
    except Exception:
        _CACHE = {}
        _CACHE_MTIME = None
    return _CACHE


def get_enrichment(story_id):
    return load_enrichments().get(int(story_id))


def save_enrichment(entry):
    """Insert or replace an enrichment entry in enrichments.json.

    The entry must have a story id and a non-empty verified.note.
    Returns the saved entry, or None if the entry was unusable.
    The previous entry for the same id is replaced, not duplicated.
    """
    global _CACHE
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "enrichments.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {"version": 1, "note": "", "entries": []}
    try:
        sid = int(entry["id"])
    except (KeyError, TypeError, ValueError):
        return None
    note = ((entry.get("verified") or {}).get("note") or "").strip()
    if not note:
        return None
    entries = []
    for e in data.get("entries", []):
        try:
            if int(e["id"]) != sid:
                entries.append(e)
        except (KeyError, TypeError, ValueError):
            continue
    entries.append(entry)
    entries.sort(key=lambda e: int(e["id"]))
    out = {
        "version": data.get("version", 1),
        "note": data.get("note", ""),
        "entries": entries,
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
    _CACHE = None
    _CACHE_MTIME = None
    return entry
