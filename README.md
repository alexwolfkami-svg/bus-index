# Bus Index

**How long do New York's buses *really* make you wait?** An independent, rider-facing
measure of NYC bus reliability, built from about 249 million self-recorded GPS pings and
checked against the MTA's own published numbers.

*An independent project. Not affiliated with the MTA.*

🔗 **Live:** https://bus-index.pages.dev · 📄 **Write-up:** [`WRITEUP.md`](WRITEUP.md)

---

## The finding

- On a weekday the typical rider waits about **11 minutes**. The timetable works out to about **8**.
- Checked against the MTA's published figures for 341 routes: rank correlation **+0.67** for the
  total wait, **+0.43** after controlling for the timetable, and **+0.32** for extra wait alone.
- As of 2026-12-21: 249,023,375 pings, 6,071 buses, 345 routes, 12,609 stops. 128 days have
  some recording; 71 are complete enough to measure. The site always shows the current numbers.

An earlier version said waits were "double the timetable". That was a mistake: it stacked several
timetable versions on top of each other and counted recorder outages as missing buses. The
Methods page explains the fix.

## How it works

| Layer | What it does |
|-------|--------------|
| **Recorder** (`busawful/recorder.py`) | Polls the MTA Bus Time GTFS-realtime feed every 30s → zstd Parquet under `data/`. |
| **Timetables** (`metric/get_timetable.py`) | Checks daily for a new MTA timetable and keeps it beside the old one. Each date is compared with the one timetable that ran that day. |
| **Headways** (`metric/headways.py`) | Per day: finds unbroken stretches of recording, works out each bus's arrival at each stop, and measures the gaps. Does the same for that date's timetable over the same hours. Cached in `data/headways/`. |
| **Metric** (`metric/compute_index.py`) | Rolls those days into a **typical wait** `sum(gap²) / (2 × sum(gap))` and **extra wait** (real minus timetable) per route and stop → `metric/out/route_index.json`. |
| **Outlook** (`model/forecast_wait.py`) | Next 7 days: each date's own timetable wait plus the extra wait learned from past days. Backtested on held-out days. |
| **Validation** (`metric/validate_mta.py`) | Pulls the MTA's published per-route wait data from data.ny.gov and correlates it against ours (incl. the partial correlation). Reproducible — re-run any time. |
| **Site** (`web/template.html`, `web/build_site.py`) | Puts the JSON into a static `web/index.html`, plus `web/map.json`, which loads only when the map opens. |
| **Backend** (`busawful/webapp/`) | FastAPI: serves the site + live endpoints (`/api/live`, `/api/arrivals`, …). Only needed for the **Live** page. |

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt            # duckdb, fastapi, uvicorn, …
DEPLOY=0 ./refresh.sh --full               # recompute everything (needs the Parquet data/)
python web/build_site.py                   # or just rebuild the site from the committed JSON
python -m busawful.webapp                  # serve at http://localhost:8800
```

## Deploy

Two tiers — **ship the static site first** (zero secrets, zero uptime risk):

### Tier 1 — static (recommended first launch)
The built `web/` folder is a complete site for everything except Live. Build it in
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

- `data/` (the raw Parquet), `.env` (the API key), and `logs/` are **gitignored**
  and never needed to *serve* the site — only to recompute the metric.
- The MTA validation data is from 2017–2019 (most recent published); ours is 2026. It's a
  cross-year check of route *rankings*, disclosed on the site.
- Recording had gaps (the recorder ran on a laptop), so only unbroken stretches of at least two
  hours are measured, and the timetable is measured over exactly the same hours.
- No season-long trend is reported: the data covers one autumn.
- `metric/daily_panel.py`, `metric/weather_*.py`, `metric/fall_movers.py` and `model/predict_wait.py`
  are from the earlier version, use the old flawed waits, and no longer feed the site.
