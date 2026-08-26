# TV Tracker

[![CI](https://github.com/malkhurayji/tv-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/malkhurayji/tv-tracker/actions/workflows/ci.yml)

A self-hosted, single-user TV and movie tracker that imports a full TV Time
GDPR data export into a local SQLite database, then replaces TV Time as your
daily tracking tool going forward. Runs in Docker, reachable from your phone
over HTTPS on your LAN, installable as a PWA. No dependency on any external
service except the TMDB API (free).

Built by importing ~7,400 episode watch records spanning 11 years and
resolving the inevitable mess of TVDB-vs-TMDB numbering disagreements along
the way -- see `import/stage1_extract.py` through `stage4_load.py` for the
full story in the docstrings.

## What you need

- Python 3.12+
- Docker Desktop (for the deployed version; not required to just run the
  importer or try the app locally)
- A free [TMDB API key](https://www.themoviedb.org/settings/api)
- Your own TV Time data export -- request it from TV Time's app (Settings ->
  request your data / GDPR export). You get a `.zip` of ~60 CSVs by email.

## 1. Set up

```
python -m venv .venv
./.venv/Scripts/pip install -r requirements.txt      # Windows
# .venv/bin/pip install -r requirements.txt           # macOS/Linux

cp .env.example .env
# then edit .env and paste in your TMDB API key
```

Unzip your TV Time export into `import/raw/` (this directory is gitignored
-- it will contain your login tokens, email, device data, etc., which
should never be committed).

## 2. Run the importer

The importer is four separately-runnable stages, on purpose -- Stage 3's
reconciliation needs a human in the loop, and nothing should be guessed.

```
python import/stage1_extract.py     # parse the export, no network
python import/stage2_resolve.py     # map TVDB show ids -> TMDB ids (network, cached, resumable)
```

Stage 2 will resolve most shows automatically. Check
`import/intermediate/resolution_failures.md` for the rest -- it includes
TMDB search suggestions for each. Encode your decisions in
`import/manual_overrides.csv` (copy `manual_overrides.csv.example` for the
format; this file is gitignored, it's yours).

```
python import/stage3_reconcile.py   # compares your watch history against TMDB's episode structure
```

Stage 3 flags any show whose season/episode numbering doesn't line up with
TMDB (very common for long-running anime) into
`import/intermediate/episode_mapping_review.csv`, with a *proposed* mapping
in `proposed_season`/`proposed_episode` for shows it's reasonably confident
about (visible per-show in `alignment_proposal_summary.csv` along with an
`alignment_agreement_on_anchors` confidence score) -- nothing is
auto-applied. For shows you're confident about, edit the `decision` column
in `alignment_proposal_summary.csv` to `accept` and run:

```
python import/apply_alignment_approvals.py
```

For anything left over, edit `approved_season`/`approved_episode` (or set
`skip=1` to drop that watch event) directly in `episode_mapping_review.csv`.
`manual_episode_overrides.csv` handles one-off per-episode corrections (e.g.
a merged show whose own numbering needs remapping onto the canonical show's
TMDB numbering).

```
python import/stage4_load.py        # loads everything approved so far into data/tvtime.db
```

Stage 4 is safe to re-run any time you approve more of the review file --
it rebuilds `data/tvtime.db` from scratch each time from the intermediate
files (this also resets the app's PIN, since that lives in the same
database -- expected during the import phase, not during normal use).

Read the docstring at the top of each stage's `.py` file for what it
does and why -- there's real design reasoning in there, not just code.

## 3. Run the app

**Locally (dev):**

```
./.venv/Scripts/python -m uvicorn app.main:app --host 0.0.0.0 --port 8811
```

Open `http://localhost:8811` -- first visit prompts you to set a PIN.

**Via Docker (LAN deployment, HTTPS via Caddy):**

```
docker compose up --build -d
```

Starts two containers: `app` (FastAPI + PWA, internal only) and `caddy`
(reverse proxy, terminates HTTPS on port 443 using a locally-generated CA --
no public domain or Let's Encrypt needed).

Find your machine's LAN IP (e.g. `192.168.1.50`) and open
`https://192.168.1.50` from your phone, on the same Wi-Fi. If it doesn't
connect:
- Check Windows Firewall / your OS firewall allows inbound TCP 443 (Docker's
  port mapping doesn't bypass it).
- Confirm your phone is actually on the same subnet as the host (same
  Wi-Fi, not a guest network or a VPN that excludes local traffic).

### Trusting the local CA (removes the cert warning)

```
docker cp $(docker compose ps -q caddy):/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
```

Get `caddy-root.crt` onto your phone (AirDrop, email, or serve it
temporarily over plain HTTP on your LAN) and install it as a trusted
certificate:
- **iOS**: open the file in Safari, Settings will show "Profile Downloaded"
  -> Install, *then* Settings -> General -> About -> Certificate Trust
  Settings -> enable full trust for it (both steps are required).
- **Android**: Settings -> Security -> Encryption & credentials -> Install a
  certificate -> CA certificate.

Without this, your browser's HTTPS-only / strict mode may silently refuse
the connection rather than showing a clickable warning -- if the page never
loads and never shows an error either, this is almost always why.

### Installing as an app on your phone

Open the site, then "Add to Home Screen" (iOS Safari) or use the install
prompt (Android Chrome) -- the PWA manifest makes it installable like a
native app.

## Running tests

```
pip install -r requirements-dev.txt
pytest tests/
```

Tests run against a fresh temp SQLite database (schema applied, no real
data) and mock all TMDB calls -- no API key or network needed. They cover
auth, the library/show-detail/mark-watched/rewatch/bulk-mark routes, stats,
notifications, search & follow, and the trickiest import-parsing logic
(Go-map strings, the µs-vs-s epoch timestamp mixup). They do *not* cover
the import pipeline end-to-end, since that needs a real GDPR export --
personal data that can't live in this repo or CI.

## What's dormant / not in the UI

Per design: episode/show ratings and TV Time notes/reviews are imported
into the database (`rating` table) but never surfaced in the UI. Social
data (friends, comments) is out of scope entirely and never imported.

## License

MIT -- see `LICENSE`.
