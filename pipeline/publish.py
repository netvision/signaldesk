#!/usr/bin/env python3
"""Publish stories to the SignalDesk website (POST /api/posts).

Usage:
  python3 publish.py <stories.json>

Reads ~/.signaldesk.env for:
  SIGNALDESK_API_URL=https://your-domain
  SIGNALDESK_API_TOKEN=<shared token>

Each story in the JSON file must look like:
  {
    "handle": "findevindex",
    "headline": "...",
    "body": "...",
    "source_url": "https://t.me/<handle>/<id>",
    "summary_line": "...",          (optional)
    "media": "text|photo|video|poll",
    "views": "4.3K",
    "posted_at_ist": "2026-12-10T16:02 IST"
  }

On a successful response (201 created or 200 exists), the matching post id
is marked as seen in seen.json, and the story's database id (the "id" in the API's
response) is printed as ", story id N" so the cronjob can key
site/enrichments.json entries by it. Story files with a failed POST are not
marked, so the next run re-picks them.
"""

import argparse
import json
import os
import re
import sys
import urllib.request
import urllib.error

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SEEN_PATH = os.path.join(SCRIPT_DIR, "seen.json")


def load_env_file(path=None):
    path = path or os.path.expanduser("~/.signaldesk.env")
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip("\"'")
    return out


def env_value(name, file_values):
    return os.environ.get(name) or file_values.get(name) or ""


def load_seen():
    try:
        with open(SEEN_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return set(data.get("ids", []))
    except Exception:
        return set()


def save_seen(ids):
    with open(SEEN_PATH, "w", encoding="utf-8") as f:
        json.dump({"ids": sorted(ids)}, f, indent=2)


def post_id_of(story):
    url = story.get("source_url") or ""
    m = re.search(r"t\.me/([^/?#]+)/(\d+)", url)
    if not m:
        return None
    return (m.group(1).lower(), m.group(2))


def publish_story(story, api_url, token):
    url = api_url.rstrip("/") + "/api/posts"
    req = urllib.request.Request(
        url,
        data=json.dumps(story).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "signaldesk-pipeline/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return {"status_code": r.status, "ok": True,
                    "body": json.loads(r.read().decode("utf-8", errors="replace"))}
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        return {"status_code": e.code, "ok": False, "body": body[:300]}
    except Exception as e:
        return {"status_code": None, "ok": False, "body": str(e)}


def main():
    ap = argparse.ArgumentParser(description="Publish SignalDesk stories.")
    ap.add_argument("stories_file")
    args = ap.parse_args()

    with open(args.stories_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    stories = data.get("stories", data) if isinstance(data, dict) else data
    if not isinstance(stories, list):
        print("ERROR: stories file must be a JSON array or an object with a 'stories' array", file=sys.stderr)
        sys.exit(2)

    file_values = load_env_file()
    api_url = env_value("SIGNALDESK_API_URL", file_values)
    token = env_value("SIGNALDESK_API_TOKEN", file_values)
    if not api_url or not token:
        print("ERROR: SIGNALDESK_API_URL and SIGNALDESK_API_TOKEN must be set "
              "(~/.signaldesk.env or environment). See README.md deploy guide.", file=sys.stderr)
        sys.exit(2)

    seen = load_seen()
    results = []
    for story in stories:
        r = publish_story(story, api_url, token)
        key = post_id_of(story)
        marked = False
        if r["ok"] and r["status_code"] in (200, 201):
            if key:
                seen.add(f"{key[0]}:{key[1]}")
                marked = True
        story_id = None
        body = r.get("body")
        if isinstance(body, dict):
            story_id = body.get("id")
        results.append({
            "headline": story.get("headline", "")[:80],
            "ok": r["ok"],
            "status_code": r["status_code"],
            "story_id": story_id,
            "response": str(body)[:200],
        })
        if not r["ok"]:
            print(f"FAIL [{story.get('headline','?')[:60]}] HTTP {r['status_code']}: {r['body']}", file=sys.stderr)

    save_seen(seen)

    ok = sum(1 for x in results if x["ok"])
    print(f"\nPublished {ok}/{len(results)} stories")
    for x in results:
        mark = "ok" if x["ok"] else "FAIL"
        suffix = f", story id {x['story_id']}" if x.get("story_id") else ""
        print(f"  [{mark}] {x['headline']} (HTTP {x['status_code']}{suffix})")
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()
