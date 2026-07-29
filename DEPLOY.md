# Deploying award-search as a live website

This app is a **Python web server**, so it needs a host that runs Python — not a
static-file host. Netlify can't run it as-is (Netlify serves static files and
short-lived functions; there's no single file to upload). Use **Render** (free
tier) or **Railway** below. Both run `award_web.py` unchanged.

## Before you deploy — two things that matter for a public URL

1. **Your balances stay private.** The deploy configs set
   `AWARDSEARCH_PREFILL_BALANCES=0`, so the public page starts with empty
   balances. Visitors type their own, which stay in their browser. `.gitignore`
   also keeps `config/balances.yaml` out of the repo. Don't remove either unless
   you *want* your balances visible to everyone.

2. **Don't hand strangers your API keys.** seats.aero is paid and Amadeus is
   rate-limited. If you set `SEATS_AERO_API_KEY` / `AMADEUS_CLIENT_ID` /
   `AMADEUS_CLIENT_SECRET` as env vars on a public site, **anyone who finds the
   URL can spend your quota.** For a public URL, leave them unset — each visitor
   enters their own key in the form. Only set them server-side if you keep the
   site private (see "Locking it down" below).

## Option 1 — Render (recommended, has a free tier)

1. Put this project on GitHub (Render deploys from a repo):
   ```bash
   cd award-search
   git init && git add . && git commit -m "award-search"
   # create an empty GitHub repo, then:
   git remote add origin https://github.com/<you>/award-search.git
   git push -u origin main
   ```
2. In Render: **New + → Blueprint**, select the repo. Render reads `render.yaml`
   and creates the service (build `pip install -r requirements.txt`, start
   `python -m awardsearch.web`).
3. Click deploy. You get a URL like `https://award-search.onrender.com`.

Free instances sleep when idle and take ~30s to wake on the first request — fine
for personal use.

## Option 2 — Railway

1. Push to GitHub as above.
2. Railway: **New Project → Deploy from GitHub repo**. Railway auto-detects
   Python, installs `requirements.txt`, and runs the `Procfile`
   (`web: python -m awardsearch.web`).
3. Under the service's **Settings → Networking**, generate a public domain.

Railway injects `PORT` automatically; the app reads it and binds `0.0.0.0`.

## How the app adapts to a host

`awardsearch/web.py` reads `PORT` (and optional `HOST`) from the environment. When
`PORT` is present it binds `0.0.0.0` and skips opening a browser — so the same
command works locally and in the cloud. Nothing to change by hand.

## Locking it down (optional)

If you want live keys server-side without exposing them:
- **Render:** paid plans / a proxy can add HTTP basic auth. Simplest free option
  is to keep the URL unshared and still require per-visitor keys.
- Or add your own auth in front of `do_POST` in `awardsearch/web.py`.

## Files that make this work

| File | Purpose |
|------|---------|
| `render.yaml` | Render Blueprint (service, build/start, safe env defaults) |
| `Procfile` | Start command for Railway/Heroku-style hosts |
| `runtime.txt` | Pins the Python version |
| `requirements.txt` | Dependencies (just PyYAML) |
| `.gitignore` | Keeps your real balances out of the repo |
