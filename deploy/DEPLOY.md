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

## Daily auto-updating public site — Cloudflare Pages + GitHub  ⭐ the goal

**Key idea: GitHub/Cloudflare can't rebuild from the 44 GB of raw pings — so this Mac stays
the engine and Cloudflare is just the host.** Cloudflare builds the *site* (`build_site.py
--static`) from the small committed JSON reports; the raw data never leaves this machine.

```
launchd (daily on this Mac)
  → refresh.sh        collect new data → regenerate reports → auto-commit + git push
  → GitHub            stores the refreshed reports
  → Cloudflare Pages  runs `python3 web/build_site.py --static` → deploys the new site
```

`refresh.sh` already does the commit + push automatically once an `origin` remote exists
(set `DEPLOY=0 ./refresh.sh` to skip). The three steps below are the only ones that need
**your** login — everything else is wired.

### Step 1 — create the GitHub repo and push (one time)
Make an **empty public** repo on github.com (e.g. `bus-index`) — *don't* add a README/licence
(the repo already has history). Then, in this folder:
```bash
git remote add origin https://github.com/<your-username>/bus-index.git
git push -u origin main
```
On the first push GitHub asks you to authenticate — sign in in the browser window it opens
(or paste a Personal Access Token as the password). That token is yours; I never handle it.
To make the *automated* daily push work without prompting, let macOS store it:
```bash
git config --global credential.helper osxkeychain   # then push once; the keychain remembers it
```

### Step 2 — connect Cloudflare Pages (one time)
On **dash.cloudflare.com → Workers & Pages → Create → Pages → Connect to Git**, pick the repo,
then set:
- **Build command:** `python3 web/build_site.py --static`
- **Build output directory:** `web`
- **Environment variable:** `PYTHON_VERSION = 3.11`

Save & Deploy. Your site goes live at `https://<project>.pages.dev` in ~1 minute. Every future
`git push` (including the daily automated one) redeploys it. Turn on **Web Analytics** in the
dashboard for a privacy-friendly visitor count — no code.

### Step 3 — turn on the daily refresh (one time)
```bash
cp deploy/com.busawful.refresh.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.busawful.refresh.plist
```
Now every day the Mac refreshes the data, pushes, and Cloudflare redeploys — hands-off.
**Caveat:** the Mac must be awake at the scheduled hour for that day's run to happen.

### Notes
- The public site has **no Live page** (static build; no backend). Everything else — league
  table, Your Bus, Map, Routes, Prediction — updates daily. To add live buses later, deploy
  Path B's backend somewhere and point the Live tab at it.
- Git stays lean: the 7.6 MB `index.html` is **not** committed (Cloudflare builds it); only the
  small JSON reports change day to day.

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

---

## Consistent coverage (so the forecast is trustworthy)

The forecast is only as good as the data behind it. Recorded coverage currently
swings between **~13 and ~20 of 24 hours per day** — the recorder stops whenever
the Mac sleeps. Because the gaps move around day to day, the model partly learns
the *recorder's* schedule instead of the buses'. Steady coverage fixes that.

Poll rate is NOT the problem — vehicles are polled every 30s, which is plenty.
It is purely **uptime**. Levers, cheapest first:

1. **Keep the Mac plugged in with the lid open.** The LaunchAgent now runs the
   recorder under `caffeinate -ims` (no idle / disk / system sleep while on AC).
   This alone gets you ~24/7 as long as the lid stays open on power.
2. **Allow lid-closed running** (optional, needs your password, reversible):
   ```bash
   sudo pmset -c disablesleep 1      # never sleep on AC (even lid closed)
   # undo later with: sudo pmset -c disablesleep 0
   ```
3. **Move the recorder to an always-on host** (the real long-term answer): a
   Raspberry Pi or a small always-on box/VPS running `python -m busawful.recorder`
   with the same `.env`. Frees your laptop entirely and gives true 24/7 coverage.

### Apply the new caffeinate flags

The plist was updated; reload it so the running recorder picks up `-ims`:
```bash
cp deploy/com.busawful.recorder.plist ~/Library/LaunchAgents/
launchctl unload ~/Library/LaunchAgents/com.busawful.recorder.plist
launchctl load -w ~/Library/LaunchAgents/com.busawful.recorder.plist
launchctl list | grep busawful     # confirm it's back with a fresh PID
```

---

## Enabling live bus positions (the /api proxy)

The site can show live buses without ever exposing the MTA key. A pair of
Cloudflare Pages Functions (`functions/api/live.js`, `functions/api/alerts.js`)
fetch the GTFS-realtime feeds server-side and return JSON; the key lives only in
a Cloudflare env var. The decoder is dependency-free (`functions/_gtfsrt.js`).

These functions are already in the repo but **dormant** — the default build
(`python web/build_site.py --static`) keeps the Live tab hidden. To turn it on:

1. **Add the key as an env var** (Cloudflare dashboard → your Pages project →
   Settings → Environment variables → Production):
   `MTA_BUS_API_KEY = <your MTA Bus Time key>`  (same value as in `.env`).
   Do this in the dashboard only — never commit the key.
2. **Change the build command** (Settings → Builds & deployments → Build command):
   `python3 web/build_site.py --static --live-proxy`
3. **Redeploy** (push any commit, or "Retry deployment"). The Live tab reappears
   and pulls from `/api/live`; if the feed hiccups it shows a friendly retry note.

To turn it back off, drop `--live-proxy` from the build command and redeploy.

---

## Always-on collection on a free cloud VM (Oracle Cloud "Always Free")

The recorder needs to run 24/7, which a laptop can't. Oracle Cloud's Always-Free
tier gives a VM that stays on forever at $0. Because the recorder now stores only
`vehicle_positions` (~50 MB/day), it fits easily. Two parts: **(1)** run the
recorder (fixes coverage); **(2)** optionally run the nightly recompute + deploy
on the VM too, which also unsticks the pings/days/date counters and retires your
Mac from the loop entirely.

### Part 1 — the recorder (the important part)

**A. Create the VM (in your browser — only you can do this):**
1. Sign up at https://cloud.oracle.com → "Always Free". (A card is required for
   identity verification; Always-Free resources are never charged.)
2. Create a Compute instance: image **Ubuntu 22.04/24.04**, shape **Ampere A1
   (Always Free eligible)** — even 1 OCPU / 6 GB is plenty. Download/keep the SSH
   key it gives you. Note the instance's **public IP**.

**B. Set it up (SSH from your Mac Terminal — replace IP and key path):**
```bash
ssh -i ~/path/to/your-oracle-key ubuntu@YOUR_VM_PUBLIC_IP
```
Then on the VM:
```bash
sudo apt-get update && sudo apt-get install -y python3-venv python3-pip git
git clone https://github.com/alexwolfkami-svg/bus-index.git ~/busawful
cd ~/busawful
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```
Create `~/busawful/.env` with your MTA key (type it here; never commit it):
```bash
echo 'MTA_BUS_API_KEY=YOUR_MTA_KEY_HERE' > ~/busawful/.env
chmod 600 ~/busawful/.env
```
Install and start the recorder as a service:
```bash
sudo cp deploy/busawful-recorder.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now busawful-recorder
journalctl -u busawful-recorder -f      # watch it collect; Ctrl-C to stop watching
```
That's it — it now records 24/7 and restarts itself on reboot or error.

> **Note:** the repo clone is the *bus-index* static-site repo. If that repo does
> not contain the `busawful/` Python package + `requirements.txt`, push the full
> project to a private repo and clone that instead (the data/ and .env never get
> committed — they're gitignored).

### Part 2 — nightly recompute + deploy on the VM (optional; unsticks the counters)

This makes pings/days/date advance automatically and frees your Mac completely.

1. **Schedule baseline data** (one-time) — `compute_index.py` needs the static
   GTFS; download it per the header of `metric/compute_index.py` into `data/gtfs/`.
2. **Let the VM push to GitHub** — create a GitHub Personal Access Token (repo
   scope) and store it once:
   ```bash
   git config --global credential.helper store
   # the first push will prompt for username + the token; it's saved after that
   ```
3. **Cron the full refresh** (runs 05:40 daily, recomputes everything + pushes →
   Cloudflare redeploys):
   ```bash
   crontab -e
   # add this line:
   40 5 * * *  cd ~/busawful && PY=.venv/bin/python ./refresh.sh --full >> logs/refresh.log 2>&1
   ```
   A server is always on, so unlike the Mac this actually fires every night.

Once Part 2 runs, you can unload the Mac's launchd jobs
(`com.busawful.recorder`, `com.busawful.refresh`, `com.busawful.refresh-full`)
and stop worrying about keeping the laptop awake.
