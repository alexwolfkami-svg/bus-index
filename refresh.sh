#!/usr/bin/env bash
# Refresh Bus Index from the latest recorded data.
#
#   ./refresh.sh          daily: measure any newly finished days -> route index ->
#                         7-day outlook -> rebuild the site -> push. Only new days are
#                         read from the raw archive, so it takes a minute or two.
#
#   ./refresh.sh --full   also redo the slow-moving pieces: the check against the
#                         MTA's published numbers and the route lines. Weekly is plenty.
#
#   DEPLOY=0 ./refresh.sh   do everything except commit and push.
set -euo pipefail
cd "$(dirname "$0")"
PY="${PY:-.venv/bin/python}"
FULL="${1:-}"

echo "[refresh] $(date '+%Y-%m-%d %H:%M')  mode=${FULL:-daily}"

# 0. pick up a new MTA timetable if one is out (kept beside the old one, never replacing it)
$PY metric/get_timetable.py || echo "[refresh] WARNING: timetable check failed; carrying on with the ones on disk."

# 1. waits: new service days only, then roll every day up into the route index
$PY metric/headways.py
$PY metric/compute_index.py

if [ "$FULL" = "--full" ]; then
  $PY metric/validate_mta.py
  $PY metric/build_shapes.py
fi

# 2. the 7-day outlook
$PY model/forecast_wait.py

# 3. rebuild the local dev site (keeps the Live page for localhost; Cloudflare builds --static itself)
$PY web/build_site.py

# 4. deploy: push the refreshed reports so Cloudflare Pages rebuilds the public site.
#    Cloudflare runs `python3 web/build_site.py --static` on its own servers from these
#    committed reports, so the raw data never leaves this machine.
#    Enabled automatically once an 'origin' remote exists; set DEPLOY=0 to skip.
if [ "${DEPLOY:-1}" = "1" ] && git remote get-url origin >/dev/null 2>&1; then
  git add -A metric/out model/out 2>/dev/null || true
  if git diff --cached --quiet; then
    echo "[refresh] no report changes — nothing to deploy."
  else
    git commit -m "data: daily refresh $(date '+%Y-%m-%d')" >/dev/null
    if git push origin HEAD:main; then
      echo "[refresh] pushed — Cloudflare Pages will rebuild and redeploy the public site."
    else
      echo "[refresh] WARNING: push failed (set up a stored credential; see deploy/DEPLOY.md). Commit is saved locally."
    fi
  fi
else
  echo "[refresh] deploy skipped (no 'origin' remote yet, or DEPLOY=0). Local site rebuilt at web/index.html."
fi

echo "[refresh] done."
