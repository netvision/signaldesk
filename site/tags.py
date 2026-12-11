#!/usr/bin/env python3
"""Topic tags for SignalDesk stories.

tags.json ships with the site. Keys are story id (as strings), values are
lists of topic tags, e.g. {"1": ["AI", "Markets"]}.

Rendered by the home page (small tag chips), the story page (tags under the
source chip) and a per-tag listing page (/tag/<tag>). The tag vocabulary is
kept deliberately small:

  Markets · AI · Corporate · Energy · Infrastructure · Defense · Finance ·
  World · Auto · Science · Cybersecurity · Entertainment · Society

Stories without an entry render without tags.
"""

import json
import os

_CACHE = None


def load_tags():
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tags.json")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        entries = {}
        for key, value in data.items():
            try:
                sid = int(key)
            except (TypeError, ValueError):
                continue
            if isinstance(value, list):
                tags = [str(t).strip() for t in value if str(t).strip()]
                if tags:
                    entries[sid] = tags
        _CACHE = entries
    except Exception:
        _CACHE = {}
    return _CACHE


def get_tags(story_id):
    return load_tags().get(int(story_id), [])


def tag_counts():
    """Dict of tag -> story count, sorted by count desc then tag."""
    counts = {}
    for tags in load_tags().values():
        for t in tags:
            counts[t] = counts.get(t, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def all_tags():
    """Flat sorted list of tags present in the data."""
    return sorted(tag_counts().keys())
