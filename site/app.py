#!/usr/bin/env python3
"""SignalDesk site — Flask + SQLite.

Routes:
  GET  /            latest stories (dashboard)
  GET  /story/<id>  single story
  GET  /about       sources, methodology, caveat
  POST /api/posts   ingest one story (Bearer token)
  GET  /health      health check
"""

import hmac
import os
from flask import Flask, abort, jsonify, render_template, request
from markupsafe import Markup, escape

import db
import enrichment
import tags

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SIGNALDESK_SECRET", "dev-only-secret")
TOKEN = os.environ.get("SIGNALDESK_API_TOKEN", "")

db.init_db()


@app.get("/health")
def health():
    return jsonify({"status": "ok", "stories": db.count_stories()})


@app.get("/")
def home():
    stories = db.list_stories(limit=30)
    return render_template(
        "home.html",
        stories=stories,
        sources=db.list_sources(),
        total=db.count_stories(),
        enriched=enrichment.load_enrichments(),
        tags=tags.load_tags(),
        all_tags=tags.all_tags(),
    )


@app.get("/story/<int:sid>")
def story(sid):
    s = db.get_story(sid)
    if not s:
        abort(404)
    enr = enrichment.get_enrichment(sid)
    st_tags = tags.get_tags(sid)
    return render_template("story.html", story=s, enrichment=enr, tags=st_tags)


@app.get("/tag/<tag>")
def tag(tag):
    tag = tag.strip()
    tag_map = tags.load_tags()
    matching = [s for s in db.list_stories(limit=100) if tag in tag_map.get(s["id"], [])]
    return render_template(
        "tag.html",
        tag=tag,
        stories=matching,
        tags=tag_map,
        enriched=enrichment.load_enrichments(),
        all_tags=tags.all_tags(),
        total=len(matching),
    )


@app.get("/about")
def about():
    return render_template(
        "about.html", sources=db.list_sources(), total=db.count_stories()
    )


@app.post("/api/posts")
def api_posts():
    if not TOKEN:
        return jsonify({"error": "server misconfigured: SIGNALDESK_API_TOKEN is not set"}), 500
    auth = request.headers.get("Authorization", "")
    supplied = auth[7:].strip() if auth.startswith("Bearer ") else ""
    if not supplied or not hmac.compare_digest(supplied, TOKEN):
        return jsonify({"error": "unauthorized"}), 401
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "expected JSON body"}), 400
    handle = str(data.get("handle") or "").strip().lstrip("@").lower()
    headline = str(data.get("headline") or "").strip()
    body = str(data.get("body") or "").strip()
    source_url = str(data.get("source_url") or "").strip()
    if not handle or not headline or not body or not source_url:
        return jsonify(
            {"error": "fields required: handle, headline, body, source_url"}
        ), 400
    if not (source_url.startswith("https://t.me/") or source_url.startswith("http")):
        return jsonify({"error": "source_url must be a URL"}), 400
    summary_line = str(data.get("summary_line") or "").strip()
    media = str(data.get("media") or "text").strip()[:32]
    views = str(data.get("views") or "").strip()[:32]
    posted_at_ist = str(data.get("posted_at_ist") or "").strip()[:64]
    created, sid = db.insert_story(
        handle, headline, body, source_url,
        summary_line=summary_line, media=media, views=views,
        posted_at_ist=posted_at_ist,
    )
    if not created:
        return jsonify({"status": "exists", "id": sid}), 200
    return jsonify({"status": "created", "id": sid}), 201


@app.template_filter("paras")
def paras(text):
    """Plain-text body → HTML with line breaks (escaped)."""
    if not text:
        return ""
    return Markup(str(escape(text)).replace("\n", "<br>\n"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("SIGNALDESK_PORT", 8000)))
