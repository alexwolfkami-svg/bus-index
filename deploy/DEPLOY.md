# Deploying Bus Index to a public URL

The app has two parts:

- **The site** (Map / Routes / Methods) — a single self-contained `web/index.html`
  with all data inlined. Works as a plain static file; needs no server.
- **The Live page + "Stops near me"** — the Live page calls `/api/live`, which the
  FastAPI backend proxies from MTA Bus Time so the API key stays server-side.
  ("Stops near me" is browser geolocation and works anywhere served over HTTPS.)

So there are two ways to go public. Pick based on whether you want the live-bus map.

---

## Path A — Instant & free, static only (no live buses)  ⭐ fastest, recommended first launch

Good enough to put a real URL on an application today. Map, Routes, Overview, Methods, and
"Stops near me" all work. Build in **static mode** — this *removes* the Live tab entirely and
makes **zero `/api/` calls**, so there's no backend to run, no API key in production, and
nothing that can 500 while someone's looking:

```bash
python web/build_site.py --static
```

Then publish the `web/` folder to any static host:

- **Cloudflare Pages** (recommended):
  - Connect the GitHub repo → build command `python3 web/build_site.py --static`,
    output directory `web`.
  - Or just drag the `web/` folder onto the Pages deploy drop zone.
  - **Analytics / "users" count:** in the Cloudflare dashboard turn on **Web Analytics**
    (no code needed) — it reports unique visitors as "users", privacy-friendly, no cookies.
    (Alternatively paste your beacon token into `CF_ANALYTICS_TOKEN` in `web/build_site.py`
    or set the `BUSINDEX_CF_TOKEN` env var before building.)
- **Netlify:** drag the `web/` folder onto the deploy drop zone.
- **GitHub Pages:** push the repo, enable Pages, point it at `/web`.

One folder, no secrets, nothing to break. HTTPS for a custom domain can take ~1 hour to
provision — the host's `*.pages.dev` / `*.netlify.app` URL works immediately in the meantime.

---

## Path B — Full app with the live-bus map

Runs the Python backend in a container. Free tier works. The image is tiny — the
`.dockerignore` keeps the multi-hundred-GB `data/` dataset out; only
`metric/out/route_index.json` + `web/` + the `busawful` package ship.

### Render (simplest — uses `render.yaml` + `Dockerfile`)
1. Put this repo on GitHub (`git init`, commit, push to a new repo).
2. On **render.com**: **New → Blueprint**, pick the repo. It reads `render.yaml`.
3. After the first build, open the service → **Environment** → add:
   - `MTA_BUS_API_KEY = <your key>`   (the same key from your local `.env`)
4. Redeploy. The Live page now shows ~1,000 buses.

### Railway / Fly.io (alternative)
- Both detect the `Dockerfile` automatically (Railway also honors the `Procfile`).
- Set the `MTA_BUS_API_KEY` environment variable in the dashboard.

### Test the container locally first (optional)
```bash
docker build -t bus-index .
docker run -p 8800:8800 -e MTA_BUS_API_KEY=$MTA_BUS_API_KEY bus-index
# open http://localhost:8800
```

---

## The one step only you can do

Creating/logging into a host account, and connecting your GitHub, needs your
own sign-in — do those steps yourself. Never commit `.env` or paste the key into
code; it only ever goes in the host's environment-variable settings.

## Keeping it fresh

The site is a snapshot. To update the numbers later:
```bash
python metric/compute_index.py   # recompute from the recorded data (~1 min)
python web/build_site.py         # re-inline into web/index.html
```
Then redeploy (Path A: re-run `python web/build_site.py --static` and re-drop `web/`, or just
push to GitHub if Pages builds from the repo; Path B: push to GitHub → auto-build).
To also refresh the schedule baseline, re-download the static GTFS first
(see `metric/compute_index.py` header).
