#!/usr/bin/env python3
"""Collect NEW posts from configured Telegram channels.

Reads ./handles.json, pages through each channel's public preview, and
prints a JSON object to stdout:

  {
    "run_at": "<iso>",
    "channels": [{"handle": "...", "posts_fetched": N, "new_posts": [...]}],
    "new_posts": [{...}, ...]
  }

Post objects carry: id, handle, link, time_utc, date_ist, time_ist,
author, views, media, text, poll (optional).

Dedupe is handled by comparing against seen.json (next to this script);
publish.py updates seen.json once a story is successfully published.
Nothing here is published or written to the site — it only prints.
"""

import argparse
import datetime
import json
import os
import re
import sys
import urllib.request

from bs4 import BeautifulSoup

UTC = datetime.timezone.utc
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SEEN_PATH = os.path.join(SCRIPT_DIR, "seen.json")
HANDLES_PATH = os.path.join(SCRIPT_DIR, "handles.json")


def clean_text(t):
    t = re.sub(r"\s+", " ", t or "").strip()
    return t


def load_seen():
    try:
        with open(SEEN_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return set(data.get("ids", []))
    except Exception:
        return set()


def load_handles():
    with open(HANDLES_PATH, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return [h.strip().lstrip("@").lower() for h in raw if h and h.strip()]


BG_RE = re.compile(r"background-image:\s*url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", re.I)


def _bg_urls(wrap):
    """Extract background-image URLs from a wrap (blurred low-res preview
    thumbnails used by the public feed)."""
    urls = []
    for el in wrap.select("[style*='background-image']"):
        style = el.get("style", "")
        for m in BG_RE.finditer(style):
            u = m.group(1).strip()
            if u.startswith("//"):
                u = "https:" + u
            if u.startswith("http") and "/img/emoji/" not in u:
                # Keep real media previews (cdn5.telesco.pe); skip emoji
                # glyphs and other decorative backgrounds.
                urls.append(u)
    # dedupe, keep order
    seen = set()
    out = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def parse_posts(html, channel):
    soup = BeautifulSoup(html, "lxml")
    posts = []
    for wrap in soup.select(".tgme_widget_message_wrap"):
        msg_el = wrap.select_one(".tgme_widget_message")
        post_id = msg_el.get("data-post", "").split("/")[-1] if msg_el else ""
        time_el = wrap.select_one("time.time")
        iso = time_el.get("datetime") if time_el else None
        dt_utc = None
        try:
            if iso:
                dt_utc = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
        except Exception:
            dt_utc = None
        texts = [el.get_text(" ", strip=True) for el in wrap.select(".tgme_widget_message_text")]
        text = " ".join(texts)
        poll_q_el = wrap.select_one(".tgme_widget_message_poll_question")
        poll = None
        if poll_q_el:
            opts = []
            for opt_row in wrap.select(".tgme_widget_message_poll_option"):
                pct = opt_row.select_one(".tgme_widget_message_poll_option_percent")
                pct = pct.get_text(strip=True) if pct else ""
                txt = opt_row.select_one(".tgme_widget_message_poll_option_text")
                txt = txt.get_text(" ", strip=True) if txt else ""
                opts.append({"pct": pct, "text": txt})
            poll = {"question": poll_q_el.get_text(" ", strip=True), "options": opts}
            text = poll["question"] + " — " + ", ".join(f'{o["pct"]} {o["text"]}' for o in opts)
        views_el = wrap.select_one(".tgme_widget_message_views")
        views = views_el.get_text(strip=True) if views_el else ""
        images = _bg_urls(wrap)
        videos = []
        video_el = wrap.select_one("video")
        if video_el and video_el.get("src"):
            videos.append(video_el.get("src").strip())
        if wrap.select_one(".tgme_widget_message_poll_option_text"):
            media = "poll"
        elif videos:
            media = "video"
        elif wrap.select_one(".tgme_widget_message_photo") or images:
            media = "photo"
        else:
            media = "text"
        posts.append({
            "id": post_id,
            "handle": channel,
            "link": f"https://t.me/{channel}/{post_id}" if post_id else "",
            "time_utc": iso,
            "date_ist": dt_utc.astimezone(IST).strftime("%Y-%m-%d") if dt_utc else None,
            "time_ist": dt_utc.astimezone(IST).strftime("%H:%M") if dt_utc else None,
            "views": views,
            "media": media,
            "media_images": images,
            "media_videos": videos,
            "text": clean_text(text),
            "poll": poll,
        })
    return posts


def next_before_id(html):
    soup = BeautifulSoup(html, "lxml")
    more = soup.select_one(".tme_messages_more")
    if more:
        bid = more.get("data-before")
        if bid:
            return str(bid)
    prev = soup.select_one("link[rel='prev']")
    if prev and prev.get("href"):
        m = re.search(r"before=(\d+)", prev.get("href"))
        if m:
            return m.group(1)
    return None


def fetch_page(channel, before=None):
    url = f"https://t.me/s/{channel}"
    if before:
        url += f"?before={before}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=45) as r:
        return r.read().decode("utf-8", errors="replace")


def fetch_recent(channel, max_pages=3, max_posts=120):
    """Fetch recent posts (newest page first), dedupe by id."""
    seen_ids = set()
    before = None
    pages = 0
    posts = []
    while pages < max_pages and len(posts) < max_posts:
        html = fetch_page(channel, before)
        batch = parse_posts(html, channel)
        if not batch:
            break
        for p in batch:
            if p["id"] and p["id"] not in seen_ids:
                seen_ids.add(p["id"])
                posts.append(p)
        pages += 1
        next_before = next_before_id(html)
        if not next_before or next_before == before:
            break
        before = next_before
    posts.sort(key=lambda p: (p["time_utc"] or ""))
    return posts[::-1]  # newest first


def main():
    ap = argparse.ArgumentParser(description="Collect new posts from SignalDesk channels.")
    ap.add_argument("--max-pages", type=int, default=3,
                    help="Max preview pages to scan per channel (default 3)")
    ap.add_argument("--json", default=None,
                    help="Write the result JSON to this file (default: stdout)")
    args = ap.parse_args()

    handles = load_handles()
    seen = load_seen()
    channels = []
    new_posts = []
    for handle in handles:
        try:
            posts = fetch_recent(handle, max_pages=args.max_pages)
        except Exception as e:
            channels.append({"handle": handle, "error": str(e), "posts_fetched": 0, "new_posts": []})
            continue
        new = [p for p in posts if f"{p['handle']}:{p['id']}" not in seen]
        channels.append({
            "handle": handle,
            "posts_fetched": len(posts),
            "new_posts": new,
        })
        new_posts.extend(new)

    result = {
        "run_at": datetime.datetime.now(IST).isoformat(),
        "channels": channels,
        "new_posts": new_posts,
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Wrote {len(new_posts)} new post(s) to {args.json}")
    else:
        print(text)


if __name__ == "__main__":
    main()
