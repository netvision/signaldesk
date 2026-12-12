# Fact-check protocol (pipeline)

Every new story published by the cronjob must be fact-checked before it is
reported as done. The enrichment entry is what makes the published story
credible — it is the only place that distinguishes the channel's claim from
what is independently confirmed.

## 1. Pick the claims

Take one or more strong, specific claims from the story: names, numbers,
dates, percentages, "confirmed X", exact figures. If the story makes no strong
specific assertion, say so and do not invent a claim to check.

## 2. Verify each claim against independent sources

- Search the web for sources that are **not** the channel itself, **not** a
  re-share of the channel, and **not** another fact-check that only copies the
  channel's framing.
- Load the source (HTTP 200) and actually read what it says. A source that
  will not load or will not confirm a claim is not a source.
- Prefer primary or reputable independent outlets (official filings, wire
  services, major financial/business press) — not re-posts or opinion pieces.

## 3. Write and push the enrichment entry

Write each entry to a scratch file — e.g. `/tmp/enrichments-<run>.json` — as a
JSON array with one entry per story, keyed by the story id that
`pipeline/publish.py` prints for ok stories (`, story id N`):

```json
[
  {
    "id": <story id>,
    "body": "optional corrected story body — present only if the channel body overstates or misstates the story",
    "verified": {
      "note": "what was confirmed and what remains channel-reported rather than independently verified",
      "sources": [{"name": "<Source name>", "url": "https://…"}]
    }
  }
]
```

Then push it to the portal with:

```
python3 pipeline/enrich.py /tmp/enrichments-<run>.json
```

This POSTs each entry to the server-side `/api/enrichments` endpoint (the
server writes `site/enrichments.json` itself) and prints per-entry ok/FAIL
with HTTP codes. A FAIL is reported as a failure — never as "ok".

- `sources` lists only sources you actually loaded (HTTP 200) that state
  something about the claim. Never invent a source or URL.
- If a claim cannot be verified independently, the note must say exactly that —
  e.g. "channel-reported, not confirmed here".
- A story with zero verifiable sources is still published (the story itself is
  allowed to be channel-restated with the required caveat); its enrichment
  then has `verified.note` saying no independent confirmation was found and
  NO sources — never a fake "verified" claim.

The local `site/enrichments.json` in this repo is the seed that ships with the
deploy — do not edit it by hand or commit new entries there; delivery is the
endpoint's job.

## 4. Report honestly

The cronjob must report, per run: how many stories published, their ids, what
was fact-checked, what was not verified, and any failure. If the site is
unreachable or publish fails, say so — never claim a story is live if it
wasn't.
