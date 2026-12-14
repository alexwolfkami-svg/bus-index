#!/usr/bin/env bash
# Refresh Bus Index from the latest recorded data.
#
#   ./refresh.sh          fast daily refresh: incremental daily panel -> forecast
#                         (re-pulls the live weather forecast) -> rebuild the site.
#                         Cheap (seconds-ish once the panel cache exists).
#
#   ./refresh.sh --full   also re-scan the whole archive for the slow-moving pieces:
#                         route index / league table, MTA validation, shapes, the
#                         weather studies, and the structural predictor. Heavy
#                         (minutes; reads 226M rows). Run this ~weekly.
#
# The recorder (busawful/recorder.py, see deploy/) appends a new date partition
# each day; this script turns that new day into an updated site + forecast.
set -euo pipefail
cd "$(dirname "$0")"
PY="${PY:-.venv/bin/python}"
FULL="${1:-}"

echo "[refresh] $(date '+%Y-%m-%d %H:%M')  mode=${FULL:-fast}"

# 1. incremental daily reliability panel (only new date partitions are scanned)
$PY metric/daily_panel.py

if [ "$FULL" = "--full" ]; then
  echo "[refresh] full archive rescan (route index, validation, shapes, weather, predictor)"
  $PY metric/compute_index.py
  $PY metric/validate_mta.py
  $PY metric/build_shapes.py
  $PY metric/weather_analysis.py
  $PY metric/weather_deep.py
  $PY model/predict_wait.py
fi

# 2. forecast — always; re-pulls the live Open-Meteo 7-day forecast
$PY model/forecast_wait.py

# 3. rebuild the local dev site (keeps the Live page for localhost; Cloudflare builds --static itself)
$PY web/build_site.py

# 4. deploy: push the refreshed reports so Cloudflare Pages rebuilds the public site.
#    Cloudflare runs `python3 web/build_site.py --static` on its own servers from these
#    committed reports, so the 44GB of raw data never leaves this machine.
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
