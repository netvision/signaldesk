#!/usr/bin/env python3
"""SignalDesk site — Flask app.

Public read-only site:
  /                    home (recent stories)
  /story/<id>          one story (with fact-check enrichments)
  /tag/<tag>           stories for a topic tag
  /about               how it works
  /health              {status:ok, stories:N}
  /api/posts           (public-safe, token-protected) publish endpoint
  /api/enrichments     (public-safe, token-protected) enrichment endpoint

Rendered with real HTML; no auth required on read pages.
"""
import hmac
import json
import os
from datetime import datetime, timezone

import markupsafe
from flask import Flask, jsonify, render_template, request

from db import init_db, insert_story, list_stories, get_story, count_stories
import enrichment as enrichment_mod
import tags as tags_mod

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SECRET_KEY = os.environ.get("SIGNALDESK_SECRET", "dev-secret-change-me")
TOKEN = os.environ.get("SIGNALDESK_API_TOKEN", "")

# Per-story preview-media overrides for stories published before the
# pipeline learned to extract media (existing stories only). New stories
# carry their own media_images/media_videos from the database.
MEDIA_OVERLAY_PATH = os.path.join(SCRIPT_DIR, "media.json")


def _load_media_overlay():
    try:
        with open(MEDIA_OVERLAY_PATH, "r", encoding="utf-8") as f:
            return {str(k): v for k, v in json.load(f).items()}
    except Exception:
        return {}


MEDIA_OVERLAY = _load_media_overlay()


def overlay_media_for(story):
    s = MEDIA_OVERLAY.get(str(story.get("id")), {})
    return {
        "images": list(s.get("images", [])),
        "videos": list(s.get("videos", [])),
    }


def media_for(story):
    """Return {'images': [...], 'videos': [...]} for a story dict.

    Prefers the media captured at pipeline time (DB); falls back to the
    curated overlay for pre-pipeline stories. Returns a new dict.
    """
    images = list(story.get("media_images") or [])
    videos = list(story.get("media_videos") or [])
    if not images and not videos:
        ov = overlay_media_for(story)
        images = ov["images"]
        videos = ov["videos"]
    return {"images": images, "videos": videos}


def _extract_data(stories):
    enriched_by_id = {}
    fact_count = 0
    with_media_count = 0
    for s in stories:
        e = enrichment_mod.get_enrichment(s["id"])
        if e:
            enriched_by_id[s["id"]] = e
            fact_count += 1
        if media_for(s)["images"] or media_for(s)["videos"]:
            with_media_count += 1
    return enriched_by_id, fact_count, with_media_count


app = Flask(__name__)
app.config["SECRET_KEY"] = SECRET_KEY
app.config["TEMPLATES_AUTO_RELOAD"] = True
init_db()


def _now_ist_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+05:30")


@app.template_filter("paras")
def paras(text):
    try:
        paras = (text or "").strip().split("\n\n")
        out = []
        for p in paras:
            p = p.strip()
            if not p:
                continue
            p = markupsafe.escape(p)
            p = markupsafe.Markup(p).replace("\n", markupsafe.Markup("<br>"))
            out.append(markupsafe.Markup("<p>" + str(p) + "</p>"))
        return markupsafe.Markup("".join(out))
    except Exception:
        return markupsafe.Markup("<p>" + markupsafe.escape(str(text or "")) + "</p>")


@app.route("/health")
def health():
    return jsonify({"status": "ok", "stories": count_stories()})


@app.route("/")
def home():
    stories = list_stories(30)
    enriched, fact_checked, with_media = _extract_data(stories)
    tags_map = {s["id"]: tags_mod.get_tags(s["id"]) for s in stories}
    media_map = {s["id"]: media_for(s) for s in stories}
    tag_counts = tags_mod.tag_counts()
    return render_template(
        "home.html",
        stories=stories,
        enriched_map=enriched,
        tags_map=tags_map,
        media_map=media_map,
        fact_checked=fact_checked,
        with_media=with_media,
        tag_counts=tag_counts,
        total=len(stories),
    )


@app.route("/story/<int:sid>")
def story_page(sid):
    s = get_story(sid)
    if not s:
        return render_template("not_found.html"), 404
    enriched = enrichment_mod.get_enrichment(sid)
    media = media_for(s)
    tags = tags_mod.get_tags(sid)
    return render_template(
        "story.html",
        story=s,
        enriched=enriched,
        tags=tags,
        media=media,
    )


@app.route("/tag/<tag>")
def tag_page(tag):
    valid = tags_mod.all_tags()
    tag_norm = tag.strip().lower()
    if tag_norm not in [t.lower() for t in valid]:
        return render_template("not_found.html"), 404
    # Normalise to the canonical casing
    canonical = next(t for t in valid if t.lower() == tag_norm)
    # Collect all stories and filter in Python (avoids SQL joins with the
    # tags file, keeps the tag set easy to reason about).
    stories = list_stories(limit=100)
    tagged = [s for s in stories if canonical in (tags_mod.get_tags(s["id"]) or [])]
    enriched, fact_checked, with_media = _extract_data(tagged)
    tags_map = {s["id"]: tags_mod.get_tags(s["id"]) for s in tagged}
    media_map = {s["id"]: media_for(s) for s in tagged}
    return render_template(
        "tag.html",
        tag=canonical,
        stories=tagged,
        enriched_map=enriched,
        tags_map=tags_map,
        media_map=media_map,
        tag_counts=tags_mod.tag_counts(),
    )


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/api/posts", methods=["POST"])
def api_posts():
    auth = request.headers.get("Authorization", "")
    if not TOKEN:
        return jsonify({"error": "publish endpoint not configured"}), 503
    expected = f"Bearer {TOKEN}"
    if not hmac.compare_digest(auth, expected):
        return jsonify({"error": "unauthorized"}), 401
    try:
        data = request.get_json(force=True)
    except Exception:
        return jsonify({"error": "invalid JSON"}), 400

    handle = (data.get("handle") or "").strip()
    headline = (data.get("headline") or "").strip()
    body = (data.get("body") or "").strip()
    source_url = (data.get("source_url") or "").strip()
    if not handle or not headline or not body or not source_url:
        return jsonify({"error": "handle, headline, body, source_url required"}), 400
    if not (source_url.startswith("https://t.me/") and handle.lower() in source_url.lower()):
        return jsonify({"error": "source_url must be a t.me URL for the given handle"}), 400

    media = (data.get("media") or "text").strip().lower()
    allowed = {"text", "photo", "video", "poll"}
    if media not in allowed:
        media = "text"

    images = data.get("media_images") or []
    videos = data.get("media_videos") or []
    if not isinstance(images, list):
        images = []
    if not isinstance(videos, list):
        videos = []
    images = [u for u in images if isinstance(u, str) and u.startswith("https://")][:10]
    videos = [u for u in videos if isinstance(u, str) and u.startswith("https://")][:5]

    created, sid = insert_story(
        handle=handle,
        headline=headline,
        body=body,
        source_url=source_url,
        summary_line=(data.get("summary_line") or "").strip(),
        media=media,
        views=(data.get("views") or "").strip(),
        posted_at_ist=(data.get("posted_at_ist") or "").strip(),
        media_images=images,
        media_videos=videos,
    )
    return jsonify({"id": sid, "created": created}), (201 if created else 200)


@app.route("/api/enrichments", methods=["POST"])
def api_enrichments():
    """Token-protected: merge a fact-check enrichment entry into the server's
    site/enrichments.json (the file rendered by the story route).

    Body: {"id": N, "body": optional corrected text,
           "verified": {"note": "...", "sources": [{"name": "...", "url": "https://..."}]}}
    The story must already exist (publish it first via /api/posts).
    """
    auth = request.headers.get("Authorization", "")
    if not TOKEN:
        return jsonify({"error": "enrichment endpoint not configured"}), 503
    expected = f"Bearer {TOKEN}"
    if not hmac.compare_digest(auth, expected):
        return jsonify({"error": "unauthorized"}), 401
    try:
        data = request.get_json(force=True)
    except Exception:
        return jsonify({"error": "invalid JSON"}), 400

    try:
        sid = int(data.get("id"))
    except (TypeError, ValueError):
        return jsonify({"error": "id required (int)"}), 400
    if not get_story(sid):
        return jsonify({"error": "story not found (publish the story first)"}), 404

    verified = data.get("verified") if isinstance(data.get("verified"), dict) else {}
    note = (verified.get("note") or "").strip()
    if not note:
        return jsonify({"error": "verified.note required"}), 400

    sources = verified.get("sources") or []
    if not isinstance(sources, list):
        return jsonify({"error": "verified.sources must be a list"}), 400
    clean_sources = []
    for s in sources:
        if not isinstance(s, dict):
            continue
        name = (s.get("name") or "").strip()
        url = (s.get("url") or "").strip()
        if not name or not url.startswith("https://"):
            continue
        clean_sources.append({"name": name, "url": url})
        if len(clean_sources) >= 10:
            break

    entry = {
        "id": sid,
        "verified": {"note": note, "sources": clean_sources},
    }
    body = (data.get("body") or "").strip()
    if body:
        entry["body"] = body

    existed = enrichment_mod.get_enrichment(sid) is not None
    enrichment_mod.save_enrichment(entry)
    return jsonify({"id": sid, "created": not existed}), (201 if not existed else 200)


if __name__ == "__main__":
    port = int(os.environ.get("SIGNALDESK_PORT", "8000"))
    app.run(host="127.0.0.1", port=port, debug=False)
