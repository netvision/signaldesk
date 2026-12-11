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
"""

import json
import os

_CACHE = None


def load_enrichments():
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "enrichments.json")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        entries = {}
        for e in data.get("entries", []):
            try:
                entries[int(e["id"])] = e
            except (KeyError, TypeError, ValueError):
                continue
        _CACHE = entries
    except Exception:
        _CACHE = {}
    return _CACHE


def get_enrichment(story_id):
    return load_enrichments().get(int(story_id))
