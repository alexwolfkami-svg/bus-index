#!/usr/bin/env python3
"""
Fall Movers — NEGATIVE RESULT, NOT SHIPPED (kept as a documented dead end).

When run (2026-12-13), this produced a nonsensical "every route improved, none got
worse" trend with absurd z-scores. The cause is a data-collection confound, not real
service change: recording coverage nearly DOUBLED over the 120 days (early window
~1.3M pings/day, late window ~2.4M/day, because the recording Mac slept less later).
Headway measurement is coverage-sensitive — a missed bus merges two headways into one
long gap — so higher coverage late systematically SHORTENS measured waits late. The
"trend" is the recorder getting better, not the buses. A defensible trend would need a
coverage-invariant measure or coverage normalisation, which isn't attempted here.
Left in the repo on purpose: it shows the check that stopped a bad number from shipping.

--- original description ---
Fall Movers — which routes' typical wait changed most over the 120-day window.

The MTA publishes snapshots; it does not publish a continuous day-by-day record.
This project has 120 consecutive days of pings, so it can answer a question no
official source can: did a given route get better or worse over the fall?

Method
------
Split the window into an EARLY bucket (first 35 days) and a LATE bucket (last 35
days), skipping the muddy middle so the contrast is clean. For each route, in each
bucket, compute the typical rider wait AWT = (mean_headway/2)*(1+CV^2) per
time-of-day period (controls the rush-vs-night mix), then volume-weight across
periods. Weekdays only, to match the rest of the site.

Honesty gate (this is the whole point)
--------------------------------------
Weekly/5-week buckets are smaller samples than the all-window average, so a change
can be noise. We therefore:
  * require a minimum number of observed headways in BOTH buckets, and
  * keep a route only if the early->late change clears ~2 standard errors.
Everything that doesn't pass is suppressed, not shown greyed. "We only rank routes
where the change exceeds noise" is itself the defensible claim.

Output: metric/out/fall_movers.json  (consumed by web/build_site.py)
Run   : python3 metric/fall_movers.py
"""
from __future__ import annotations
import json, math
from pathlib import Path
import duckdb

ROOT = Path(__file__).resolve().parent.parent
GLOB = str(ROOT / "data" / "vehicle_positions" / "date=*" / "*.parquet")
OUT = Path(__file__).resolve().parent / "out"
SCRATCH = "/private/tmp/claude-501/s/756555790555/scratchpad"

BUCKET_DAYS = 35      # size of the early and late windows
MIN_N       = 2000    # min observed headways per bucket per route to be eligible
Z_MIN       = 2.0     # change must clear ~2 standard errors
MAX_ROWS    = 40      # most movers to emit per direction (worse / better)

PERIOD_CASE = """
  CASE
    WHEN h >= 6  AND h < 10 THEN 'AM peak'
    WHEN h >= 10 AND h < 16 THEN 'Midday'
    WHEN h >= 16 AND h < 20 THEN 'PM peak'
    WHEN h >= 20            THEN 'Evening'
    ELSE 'Night' END
"""


def main() -> None:
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    con.execute("PRAGMA threads=6")
    con.execute("PRAGMA memory_limit='4GB'")
    if Path(SCRATCH).exists():
        con.execute(f"PRAGMA temp_directory='{SCRATCH}'")
    base = f"read_parquet('{GLOB}', hive_partitioning=true, union_by_name=true)"

    # window bounds (service dates as YYYYMMDD ints)
    lo, hi = con.execute(f"""
        SELECT min(d), max(d) FROM (
          SELECT CAST(coalesce(start_date, strftime(fetched_at,'%Y%m%d')) AS INT) AS d
          FROM {base} WHERE route_id IS NOT NULL
        ) WHERE d IS NOT NULL
    """).fetchone()
    # ordinal day index via a date cast so BUCKET_DAYS means calendar days
    print(f"[fall-movers] window {lo}..{hi}")

    # per-headway rows, tagged early / late by calendar position
    print("[1/2] observed headways with early/late bucket (reads 225M rows)...")
    con.execute(f"""
        CREATE TEMP TABLE hw AS
        WITH pings AS (
            SELECT route_id, direction_id, stop_id,
                   coalesce(trip_id, vehicle_id) AS run_id,
                   coalesce(start_date, strftime(fetched_at,'%Y%m%d')) AS svc_date,
                   coalesce(vehicle_timestamp, epoch(fetched_at)) AS ts
            FROM {base}
            WHERE route_id IS NOT NULL AND stop_id IS NOT NULL
        ),
        events AS (
            SELECT route_id, direction_id, stop_id, svc_date, run_id, min(ts) AS t
            FROM pings GROUP BY 1,2,3,4,5
        ),
        gaps AS (
            SELECT route_id, direction_id, stop_id, svc_date, t,
                   extract('hour'   FROM timezone('America/New_York', to_timestamp(t))) AS h,
                   extract('isodow' FROM timezone('America/New_York', to_timestamp(t))) AS dow,
                   (t - lag(t) OVER (PARTITION BY route_id, direction_id, stop_id, svc_date
                                     ORDER BY t)) / 60.0 AS headway_min
            FROM events
        ),
        dated AS (
            SELECT *, strptime(svc_date,'%Y%m%d')::DATE AS d FROM gaps
        )
        SELECT route_id, headway_min, {PERIOD_CASE} AS period,
               CASE
                 WHEN d <  strptime('{lo}','%Y%m%d')::DATE + INTERVAL '{BUCKET_DAYS}' DAY THEN 'early'
                 WHEN d >= strptime('{hi}','%Y%m%d')::DATE - INTERVAL '{BUCKET_DAYS}' DAY THEN 'late'
                 ELSE 'mid' END AS bucket
        FROM dated
        WHERE headway_min BETWEEN 1 AND 60 AND (dow BETWEEN 1 AND 5)
    """)

    # per route+bucket+period: mean, cv, n  ->  AWT per period
    print("[2/2] route-level typical wait per bucket + significance gate...")
    rows = con.execute(f"""
        WITH cell AS (
          SELECT route_id, bucket, period,
                 count(*) AS n, avg(headway_min) AS mean_hw,
                 coalesce(stddev_samp(headway_min),0) AS sd_hw
          FROM hw WHERE bucket IN ('early','late') GROUP BY 1,2,3
          HAVING count(*) >= 20
        ),
        perrt AS (
          SELECT route_id, bucket,
                 sum(n) AS n,
                 -- volume-weighted AWT across periods
                 sum( (mean_hw/2.0)*(1 + pow(coalesce(sd_hw,0)/nullif(mean_hw,0),2)) * n ) / sum(n) AS awt,
                 -- volume-weighted mean headway + its pooled relative SE (for the noise band)
                 sum(mean_hw*n)/sum(n) AS mean_hw,
                 sqrt(sum( pow(sd_hw,2) )) / sum(n) AS se_meanhw
          FROM cell GROUP BY 1,2
        )
        SELECT e.route_id, e.awt, l.awt, e.n, l.n, e.mean_hw, l.mean_hw, e.se_meanhw, l.se_meanhw
        FROM perrt e JOIN perrt l USING(route_id)
        WHERE e.bucket='early' AND l.bucket='late'
    """).fetchall()

    movers = []
    for rid, awt_e, awt_l, n_e, n_l, mh_e, mh_l, se_e, se_l in rows:
        if n_e < MIN_N or n_l < MIN_N or not mh_e or not mh_l:
            continue
        diff = awt_l - awt_e
        # propagate rel. SE of mean headway to AWT (cv held ~fixed within route)
        se_awt_e = awt_e * (se_e / mh_e) if mh_e else 0
        se_awt_l = awt_l * (se_l / mh_l) if mh_l else 0
        se_diff = math.sqrt(se_awt_e**2 + se_awt_l**2)
        z = diff / se_diff if se_diff else 0
        if abs(z) < Z_MIN:
            continue
        movers.append({
            "route_id": rid,
            "early": round(awt_e, 1), "late": round(awt_l, 1),
            "diff": round(diff, 1), "pct": round(100*diff/awt_e, 0) if awt_e else 0,
            "z": round(z, 1), "n_early": int(n_e), "n_late": int(n_l),
        })

    worse = sorted([m for m in movers if m["diff"] > 0], key=lambda m: -m["diff"])[:MAX_ROWS]
    better = sorted([m for m in movers if m["diff"] < 0], key=lambda m: m["diff"])[:MAX_ROWS]
    result = {
        "bucket_days": BUCKET_DAYS, "min_n": MIN_N, "z_min": Z_MIN,
        "window_lo": str(lo), "window_hi": str(hi),
        "eligible": len(rows), "passed": len(movers),
        "worse": worse, "better": better,
    }
    (OUT / "fall_movers.json").write_text(json.dumps(result))
    print(f"eligible routes={len(rows)}  passed noise gate={len(movers)}  "
          f"worse={len(worse)} better={len(better)}")
    if worse:
        w = worse[0]; print(f"  biggest degradation: {w['route_id']} {w['early']}->{w['late']} min "
                             f"(+{w['diff']}, {w['pct']:+.0f}%, z={w['z']})")
    if better:
        b = better[0]; print(f"  biggest improvement: {b['route_id']} {b['early']}->{b['late']} min "
                             f"({b['diff']}, {b['pct']:+.0f}%, z={b['z']})")


if __name__ == "__main__":
    main()
