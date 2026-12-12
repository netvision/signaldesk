# SignalDesk

A public, database-driven template website that collects short news stories from
public Telegram channels. A cronjob runs every 6 hours, reads new posts, writes
a short story per post (with web cross-check), and publishes them to the site.

```
 Telegram channel (public)
   │
   ▼
 pipeline/collect.py  ──▶  new posts (JSON, incl. media)  ← this machine
   │
   ▼
 stories written by the cronjob (one short story per new post)
   │
   ▼
 pipeline/publish.py  ──POST /api/posts──▶  Flask + SQLite site  ← your Linode VPS
   ▼
 public website (/, /story/<id>, /tag/<tag>, /about)
```

## Repo layout

```
signaldesk/
├── README.md            ← this file
├── site/                ← deployed on the VPS
│   ├── app.py            Flask app (routes, /api/posts, /api/enrichments)
│   ├── db.py             SQLite schema + helpers
│   ├── enrichment.py     loads + writes site/enrichments.json (fact-check data)
│   ├── tags.py           loads site/tags.json (topic tags)
│   ├── tags.json         topic tags per story id
│   ├── media.json        overlay: low-res previews for pre-media stories (see below)
│   ├── enrichments.json  verified fact-check per story (seed only — see below)
│   ├── templates/        Jinja2 templates
│   ├── static/style.css  styling
│   └── requirements.txt  Flask + gunicorn
└── pipeline/
    ├── handles.json      ← channels to track (add handles here)
    ├── collect.py        fetch + dedupe (prints new posts JSON)
    ├── publish.py        POST stories to the VPS endpoint
    ├── enrich.py         POST fact-check entries to the VPS /api/enrichments
    └── seen.json         (auto-created) ids already published
```

## Add a channel

Edit `pipeline/handles.json` — a JSON array of handles (e.g.
`["findevindex", "someotherhandle"]`). The next run picks it up.
Channels must be **public** (the public preview page must work).

## Fact-checking (site/enrichments.json)

Every published story is fact-checked before it goes live, and each story that
has an entry in `site/enrichments.json` renders an explicit Fact-check block
with what was verified (and what remains the channel's framing) plus its source
links. Entries keyed by story `id`:

- `body` (optional) — corrected/expanded story body shown in place of the channel body
- `verified.note` — what was checked, and what is not independently confirmed
- `verified.sources[]` — real, HTTP-verified source URLs

Stories without an entry render as-is (channel body + the original caveat).
The fact-check block is built from real sources only — no invented citations.

**Delivery path.** Fact-check data is NOT written to the server by hand. The
cronjob writes entries to a scratch file and pushes them to the live site via
`pipeline/enrich.py` (POST `/api/enrichments`, Bearer-token-protected — same
token as `/api/posts`). The server validates each entry, writes it to
`site/enrichments.json` server-side, and invalidates its in-process cache, so
the story page renders the verified block immediately. The repo copy of
`site/enrichments.json` is only the seed that ships with deploys — do not
hand-edit it or commit new entries there.

```
python3 pipeline/enrich.py /tmp/enrichments-<run>.json
```

## Topic tags (site/tags.json)

Every published story is tagged with topic labels so it can be browsed by
topic: `/tag/<tag>` lists the stories for that tag, story pages show tag
chips (link to the tag page), and the home page has a "Browse by topic"
strip with per-tag story counts. Tags live in `site/tags.json`, keyed by
story `id` (plain JSON, no DB change):

```json
{"1": ["AI", "Markets"], "2": ["Markets"]}
```

The vocabulary is deliberately small (Markets · AI · Corporate · Energy ·
Infrastructure · Defense · Finance · World · Auto · Science · Cybersecurity ·
Entertainment · Society). Stories without an entry have no tags — same rule
as enrichment: data-driven, not DB-backed.


## Media previews

Public Telegram posts hide their original media, but the preview page still
exposes **low-resolution** photo thumbnails (`background-image` CSS URLs) and
`<video src>` links. `collect.py` extracts those best-effort:

- `media_images[]` — https URLs to low-res photo previews (skips `/img/emoji/`)
- `media_videos[]` — https `<video>` sources
- `media` — `poll` > `video` > `photo` > `text`

The site renders these as **clearly-labelled previews** (never as original
files), with a link to the original post. Two caveats, always stated on the
page: previews are low-res and not the channel's originals, and nothing is
ever claimed about unreadable polls or video beyond what the preview exposes.

Pre-pipeline stories (published before media extraction) carry no media in the
DB — the site falls back to `site/media.json`, a small hand-built overlay of
those preview URLs keyed by story id. New stories carry media straight from
the DB (collect → publish), so the overlay is only needed for old ids.

## VPS deploy guide (Linode)

Everything below runs on your Linode VPS (Ubuntu 22.04+). **Confirmed settings:**

- **Public domain:** `signaldesk.netserve.in`
- **Deploy method:** guide-only — you run these steps manually (I have no SSH access)
- **Cadence:** every 6 hours, Asia/Kolkata
- **Handles:** `findevindex` (more to be added as you send them)

### 1. Install base packages

```bash
sudo apt update
sudo apt install -y python3-venv nginx ufw certbot python3-certbot-nginx git
```

### 2. Create a dedicated app user

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin signaldesk
sudo mkdir -p /srv/signaldesk
sudo chown -R signaldesk:signaldesk /srv/signaldesk
```

Copy the `site/` directory to `/srv/signaldesk/site`:

```bash
git clone <your-repo-url> /tmp/signaldesk   # or rsync / scp the repo over
sudo cp -r /tmp/signaldesk/site /srv/signaldesk/site
sudo chown -R signaldesk:signaldesk /srv/signaldesk
```

### 3. Python virtual environment + app

```bash
cd /srv/signaldesk/site
sudo python3 -m venv venv
sudo ./venv/bin/pip install -r requirements.txt
```

Test the site:

```bash
sudo -u signaldesk ./venv/bin/python app.py &
curl -s http://127.0.0.1:8000/health
# → {"status": "ok", "stories": 0}
kill %1
```

### 4. systemd service (auto-start)

Create a secrets file on the VPS — **do not** put the token inline in the unit:

```bash
sudo install -m 600 -o signaldesk -g signaldesk /dev/null /srv/signaldesk/signaldesk.env
sudo chmod 600 /srv/signaldesk/signaldesk.env
sudo bash -c 'cat >> /srv/signaldesk/signaldesk.env <<"EOF"
SIGNALDESK_API_TOKEN=CHANGE-ME-WITH-A-LONG-RANDOM-TOKEN
SIGNALDESK_DB=/srv/signaldesk/site/signaldesk.db
EOF'
```

Generate the real token and fill the file:

```bash
openssl rand -hex 32   # paste the output into the file above
```

Then the unit:

```bash
sudo tee /etc/systemd/system/signaldesk.service >/dev/null <<'EOF'
[Unit]
Description=SignalDesk Flask site
After=network.target

[Service]
User=signaldesk
Group=signaldesk
WorkingDirectory=/srv/signaldesk/site
EnvironmentFile=/srv/signaldesk/signaldesk.env
ExecStart=/srv/signaldesk/site/venv/bin/gunicorn -w 2 -b 127.0.0.1:8000 app:app
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now signaldesk
sudo systemctl status signaldesk
```

### 5. nginx reverse proxy + TLS

```bash
sudo tee /etc/nginx/sites-available/signaldesk >/dev/null <<'EOF'
server {
    listen 80;
    server_name signaldesk.netserve.in;  # <-- replace if you use a different domain

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
EOF
sudo ln -s /etc/nginx/sites-available/signaldesk /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

Then TLS (once your domain's DNS points at the VPS):

```bash
sudo certbot --nginx -d signaldesk.netserve.in  # <-- replace if you use a different domain
```

### 6. Firewall

```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
```

### 7. Connect the pipeline (this machine)

On the machine running the cronjob, create `~/.signaldesk.env`:

```bash
cat > ~/.signaldesk.env <<'EOF'
SIGNALDESK_API_URL=https://signaldesk.netserve.in
SIGNALDESK_API_TOKEN=<the same token you put in the systemd unit>
EOF
chmod 600 ~/.signaldesk.env
```

### 8. Take it offline temporarily (optional)

The site is public by design (no auth on read pages). Pause the cronjob
from Hermes to stop publishing.

## Running the pipeline

Manually test any time:

```bash
cd /root/signaldesk/pipeline
python3 collect.py --json /tmp/new.json   # prints new posts
python3 publish.py /tmp/stories.json      # posts to the VPS
```

The Hermes cronjob (every 6 hours) does exactly this automatically:
collect → one short story per new post (research with a web check) →
publish. What the cronjob does not do:

- **Cannot post to channels** — reads only.
- **Media previews are low-res and best-effort** — no original files, no
  poll data; stories never claim media is visible beyond what the preview exposes.
- **Cannot guarantee the accuracy of channel claims** — the publication
  page carries an explicit caveat, and stories cross-check headline
  claims where the channel makes strong specific assertions.

## Limits of `t.me/s/` scraping

The public preview page is a viewer convenience, not a public API. It can
break or change. If collection starts failing, check that the channel's
preview renders (visit `https://t.me/s/<handle>` in a browser).

## Pipeline notes

- `pipeline/publish.py` output prints `, story id N` for each ok story so the
  cronjob can key `site/enrichments.json` entries by id.
- `pipeline/fact-check.md` — the fact-check protocol (claims → web check →
  HTTP-verified sources → entry into `site/enrichments.json`).

## Cronjob status

The Hermes cronjob (`96f5e7ddbad2`, "SignalDesk — Telegram → stories", every 6h,
Asia/Kolkata, deliver=origin) is **enabled** and runs the full collect → write → publish flow.
It will not fabricate publish results if the endpoint is unreachable.

Known limitation: the cronjob does **not** yet fact-check each new story or write it
into `enrichments.json`. The fact-check protocol is documented in
`pipeline/fact-check.md` (pick claims → web-check → write an entry keyed by the
story id that `pipeline/publish.py` prints for ok stories). Wiring it in is a
small change to the cron prompt — until then, stories render as published
(channel body + caveat) and the fact-check block only appears when an entry is
added by hand.
