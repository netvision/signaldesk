#!/usr/bin/env python3
"""Push fact-check enrichment entries to the SignalDesk portal.

The portal serves the enrichment stored server-side in site/enrichments.json;
publishing stories (pipeline/publish.py) does NOT carry fact-check blocks.
This tool is the delivery path for enrichment: the cronjob collects a fact-check
per new story, writes an entry, and pushes it here — the entry is then rendered
by the story route on the live site.

Usage:
  python3 enrich.py <enrichments.json>

Reads ~/.signaldesk.env for:
  SIGNALDESK_API_URL=https://your-domain
  SIGNALDESK_API_TOKEN=<shared token>

Input: a JSON array, or an object with an "entries" array. Each entry:
  {
    "id": 12,
    "body": "corrected body (optional)",
    "verified": {
      "note": "what was verified and against what",
      "sources": [{"name": "Source", "url": "https://example.org/article"}]
    }
  }
The entry id must be the story id reported by publish.py (or by GET /api/posts
in the story's row). Sources must be https:// URLs.

Prints "[ok|FAIL] <id> <verified.note>" per entry. Exit 0 iff all ok.
"""

import argparse
import json
import os
import sys
import urllib.request
import urllib.error

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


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


def post_enrichment(entry, api_url, token):
    url = api_url.rstrip("/") + "/api/enrichments"
    req = urllib.request.Request(
        url,
        data=json.dumps(entry).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "signaldesk-pipeline/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return {"ok": True, "status_code": r.status,
                    "body": json.loads(r.read().decode("utf-8", errors="replace"))}
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        try:
            body = json.loads(body)
        except Exception:
            pass
        return {"ok": False, "status_code": e.code, "body": body}
    except Exception as e:
        return {"ok": False, "status_code": None, "body": str(e)}


def main():
    ap = argparse.ArgumentParser(description="Publish SignalDesk enrichments.")
    ap.add_argument("entries_file", help="JSON file: array or {\"entries\": [...]}")
    args = ap.parse_args()

    with open(args.entries_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        entries = data.get("entries")
    else:
        entries = data
    if not isinstance(entries, list) or not entries:
        print("ERROR: file must contain a JSON array of entries (or an object with an 'entries' array)", file=sys.stderr)
        sys.exit(2)

    file_values = load_env_file()
    api_url = env_value("SIGNALDESK_API_URL", file_values)
    token = env_value("SIGNALDESK_API_TOKEN", file_values)
    if not api_url or not token:
        print("ERROR: SIGNALDESK_API_URL and SIGNALDESK_API_TOKEN must be set "
              "(~/.signaldesk.env or environment). See README.md deploy guide.", file=sys.stderr)
        sys.exit(2)

    results = []
    for entry in entries:
        try:
            sid = int(entry.get("id"))
        except (AttributeError, TypeError, ValueError):
            results.append({"ok": False, "status_code": None,
                            "body": "entry has no valid integer 'id'", "id": None})
            continue
        r = post_enrichment(entry, api_url, token)
        note = ((entry.get("verified") or {}).get("note") or "")[:80]
        results.append({"ok": r["ok"], "status_code": r["status_code"],
                        "body": r["body"], "id": sid, "note": note})

    ok = sum(1 for x in results if x["ok"])
    print(f"\nPushed {ok}/{len(results)} enrichments")
    for x in results:
        mark = "ok" if x["ok"] else "FAIL"
        note = f" — {x['note']}" if x.get("note") else ""
        print(f"  [{mark}] id {x['id']} (HTTP {x['status_code']}){note}")
        if not x["ok"]:
            print(f"        {x['body']}", file=sys.stderr)
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()
