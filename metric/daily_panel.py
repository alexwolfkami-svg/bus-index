#!/usr/bin/env python3
"""
Build a cached DAILY reliability panel — scan the 226M-row ping archive ONCE.

Everything downstream (the deep weather investigation, the forecast model) reads
this small parquet instead of rescanning the archive. Grain:

    one row per (service_date, route_id, time-of-day bucket)
    plus a tod='all' all-day row per (date, route)

Columns: svc_date, route_id, dow(1=Mon..7=Sun), tod, n, mean_hw, cv, wait
  wait = actual typical wait = (mean_hw/2)*(1+cv^2)   [the site's validated metric]

Memory-safe: process ONE date partition at a time (each ~1.8M rows), so the
lag/window pass never holds more than a day. Incremental: dates already in the
cache are skipped, so the nightly recorder's new partitions cost ~1 day each.

Run: .venv/bin/python metric/daily_panel.py        (reads 226M rows; ~minutes)
Out: data/panel/daily_route_tod.parquet
"""
from __future__ import annotations
import glob, os
from pathlib import Path
import duckdb

ROOT = Path(__file__).resolve().parent.parent
VP_DIR = ROOT / "data" / "vehicle_positions"
OUT_DIR = ROOT / "data" / "panel"; OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT = OUT_DIR / "daily_route_tod.parquet"
SCRATCH = "/private/tmp/claude-501/s/756555790555/scratchpad"
MIN_N = 20          # drop (date,route,tod) cells with fewer than this many headways


def connect():
    con = duckdb.connect()
    con.execute("PRAGMA threads=3")
    con.execute("PRAGMA memory_limit='2GB'")
    con.execute("PRAGMA preserve_insertion_order=false")
    tmp = SCRATCH if Path(SCRATCH).exists() else str(OUT_DIR / "_duck_tmp")
    Path(tmp).mkdir(parents=True, exist_ok=True)
    con.execute(f"PRAGMA temp_directory='{tmp}'")
    return con


DAY_SQL = """
WITH ev AS (
  SELECT trim(route_id) AS route_id, direction_id, stop_id,
         coalesce(trip_id, vehicle_id) AS run_id,
         min(coalesce(vehicle_timestamp, epoch(fetched_at))) AS t
  FROM read_parquet('{pq}', union_by_name=true)
  WHERE route_id IS NOT NULL AND stop_id IS NOT NULL
  GROUP BY 1,2,3,4
),
g AS (
  SELECT route_id,
         extract('isodow' FROM timezone('America/New_York', to_timestamp(t))) AS dow,
         CASE
           WHEN extract('hour' FROM timezone('America/New_York', to_timestamp(t))) BETWEEN 6 AND 9  THEN 'am'
           WHEN extract('hour' FROM timezone('America/New_York', to_timestamp(t))) BETWEEN 10 AND 15 THEN 'mid'
           WHEN extract('hour' FROM timezone('America/New_York', to_timestamp(t))) BETWEEN 16 AND 19 THEN 'pm'
           WHEN extract('hour' FROM timezone('America/New_York', to_timestamp(t))) BETWEEN 20 AND 23 THEN 'eve'
           ELSE 'night' END AS tod,
         (t - lag(t) OVER (PARTITION BY route_id,direction_id,stop_id ORDER BY t))/60.0 AS hw
  FROM ev
)
SELECT route_id,
       any_value(dow) AS dow,
       coalesce(tod, 'all') AS tod,
       count(*) AS n,
       avg(hw) AS mean_hw,
       coalesce(stddev_samp(hw),0)/nullif(avg(hw),0) AS cv,
       (avg(hw)/2)*(1+pow(coalesce(stddev_samp(hw),0)/nullif(avg(hw),0),2)) AS wait
FROM g
WHERE hw BETWEEN 1 AND 60
GROUP BY GROUPING SETS ((route_id), (route_id, tod))
HAVING count(*) >= {min_n}
"""


def main():
    con = connect()
    done = set()
    if OUT.exists():
        done = set(con.execute(
            f"SELECT DISTINCT svc_date FROM read_parquet('{OUT}')").df()["svc_date"].astype(str))
        print(f"[panel] cache has {len(done)} dates already")

    day_dirs = sorted(glob.glob(str(VP_DIR / "date=*")))
    todo = [d for d in day_dirs if os.path.basename(d).split("=", 1)[1] not in done]
    print(f"[panel] {len(day_dirs)} partitions, {len(todo)} new to process")
    if not todo:
        print("[panel] up to date, nothing to do."); return

    frames = []
    import pandas as pd
    for i, dd in enumerate(todo):
        svc_date = os.path.basename(dd).split("=", 1)[1]
        pq = f"{dd}/*.parquet"
        try:
            d = con.execute(DAY_SQL.format(pq=pq, min_n=MIN_N)).df()
        except Exception as e:
            print(f"  [skip {svc_date}] {e}"); continue
        d.insert(0, "svc_date", svc_date)
        frames.append(d)
        if (i + 1) % 15 == 0:
            print(f"  ...{i+1}/{len(todo)}  (last {svc_date}: {len(d)} cells)")

    new = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if OUT.exists() and len(new):
        old = con.execute(f"SELECT * FROM read_parquet('{OUT}')").df()
        allp = pd.concat([old, new], ignore_index=True)
    else:
        allp = new
    allp = allp.sort_values(["svc_date", "route_id", "tod"]).reset_index(drop=True)
    allp.to_parquet(OUT, index=False)
    con.close()
    nd = allp["svc_date"].nunique()
    print(f"[panel] wrote {OUT}  ({len(allp):,} rows, {nd} dates, "
          f"{allp['route_id'].nunique()} routes)")


if __name__ == "__main__":
    main()
