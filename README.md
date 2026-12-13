# Bus Index

**How long do New York's buses *really* make you wait?** An independent, rider-facing
measure of NYC bus reliability, built from 226 million self-recorded GPS pings over 120 days
— and validated against the MTA's own published numbers.

*An independent project. Not affiliated with the MTA.*

🔗 **Live:** _(add your URL once deployed)_ · 📄 **Write-up:** [`WRITEUP.md`](WRITEUP.md)

---

## The finding

- The typical NYC rider waits **~13 minutes** at the stop — roughly **double** what the
  timetable implies.
- These wait estimates **independently reproduce the MTA's own published figures**:
  **+0.67** rank correlation across 341 routes, and **+0.50 even after controlling for how
  often each route is scheduled** — so it's real service signal, not just the timetable.
- By the numbers: **226,041,567 pings · 120 days · 367 routes · 13,238 stops · 6,056 buses.**

## How it works

| Layer | What it does |
|-------|--------------|
| **Recorder** (`busawful/recorder.py`) | Polls the MTA Bus Time GTFS-realtime feed every 30s → zstd Parquet under `data/`. |
| **Metric** (`metric/compute_index.py`) | DuckDB over the pings + static GTFS → per-route/stop **typical wait** `(headway/2)(1+CV²)` and excess-wait, written to `metric/out/route_index.json`. |
| **Validation** (`metric/validate_mta.py`) | Pulls the MTA's published per-route wait data from data.ny.gov and correlates it against ours (incl. the partial correlation). Reproducible — re-run any time. |
| **Site** (`web/build_site.py`) | Inlines the precomputed JSON into a single static `web/index.html` (Leaflet map, routes table, overview, methods). |
| **Backend** (`busawful/webapp/`) | FastAPI: serves the site + live endpoints (`/api/live`, `/api/arrivals`, …). Only needed for the **Live** page. |

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt            # duckdb, fastapi, uvicorn, …
python metric/compute_index.py             # (re)build the metric  — needs the Parquet data/
python metric/validate_mta.py              # (re)build the MTA validation
python web/build_site.py                   # build web/index.html (full, with Live)
python -m busawful.webapp                  # serve at http://localhost:8800
```

## Deploy

Two tiers — **ship the static site first** (zero secrets, zero uptime risk):

### Tier 1 — static (recommended first launch)
The built `index.html` is a complete site for Map / Routes / Overview / Methods. Build it in
**static mode** (drops the Live tab, makes zero `/api/` calls):

```bash
python web/build_site.py --static
```

Host `web/` on any static host (Cloudflare Pages, Netlify, GitHub Pages). On Cloudflare
Pages: build command `python3 web/build_site.py --static`, output directory `web`. Analytics:
toggle **Web Analytics** in the Cloudflare dashboard (no code), or paste your token into
`CF_ANALYTICS_TOKEN` in `web/build_site.py` / set `BUSINDEX_CF_TOKEN`. See [`deploy/DEPLOY.md`](deploy/DEPLOY.md).

### Tier 2 — full app with Live (later)
Deploy the FastAPI backend (`Dockerfile` / `render.yaml` / `Procfile` present) to Render / Fly
/ Railway and set the `MTA_BUS_API_KEY` env var. This is the only piece that needs a secret and
an always-on server.

## Notes & honesty

- `data/` (the 226M-ping Parquet, ~44GB), `.env` (the API key), and `logs/` are **gitignored**
  and never needed to *serve* the site — only to recompute the metric.
- The MTA validation data is from 2017–2019 (most recent published); ours is 2026. It's a
  cross-year check of route *rankings*, disclosed on the site.
- No day-to-day trend is reported: recording coverage varied over the 120 days, which would
  fake one. See the limits section in [`WRITEUP.md`](WRITEUP.md).
