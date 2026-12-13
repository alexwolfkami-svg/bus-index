#!/usr/bin/env python3
"""Milestone 2 (v3): bus reliability index with excess wait time + stop names.

What changed from v2
--------------------
v2 ranked routes by `awfulness = mean(headway)*(1+CV)` of *observed* headways.
That number is dominated by the mean, so it was really a frequency ranking:
infrequent express routes topped it just for running rarely, not for being
unreliable. v3 fixes that by bringing in the **static GTFS schedule** and
computing the industry-standard metric:

  Excess Wait Time (EWT) = Actual Wait - Scheduled Wait   (minutes)

For randomly-arriving riders the average wait for a route with mean headway H
and headway coefficient of variation CV is  (H/2)*(1 + CV^2)  (Welding's formula).
We compute that for the *observed* service (AWT) and the *scheduled* service
(SWT) and subtract. EWT is the extra minutes a rider waits beyond what the
schedule promises — it separates "unreliable" from "just infrequent".

To avoid the time-of-day confound (a route that's every 4 min at rush and every
20 min at night has a huge all-day CV that is NOT irregularity), AWT and SWT are
computed *within* each time-of-day period and then combined, weighted by how
many headways we actually observed in each period.

Also new in v3:
* Real stop names + accurate coordinates from GTFS stops.txt (was: numeric IDs
  and median-ping coordinates).
* Route long names ("First Av / Second Av") from GTFS routes.txt.
* Per route: scheduled vs actual headway, so the UI can say
  "scheduled every 8 min, actually every 12".

Baseline = weekday GTFS schedule; observed headways are therefore restricted to
weekdays (Mon-Fri, NY local) for the EWT comparison. The older observed-only
reliability (mean headway, CV, awfulness) is kept alongside for the map and for
routes/stops the schedule doesn't cover.

Output: metric/out/route_index.json (consumed by the web UI).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
GLOB = str(ROOT / "data" / "vehicle_positions" / "date=*" / "*.parquet")
GTFS = str(ROOT / "data" / "gtfs")
OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(exist_ok=True)
SCRATCH = "/private/tmp/claude-501/s/756555790555/scratchpad"

PERIOD_CASE = """
  CASE
    WHEN h >= 6  AND h < 10 THEN 'AM peak'
    WHEN h >= 10 AND h < 16 THEN 'Midday'
    WHEN h >= 16 AND h < 20 THEN 'PM peak'
    WHEN h >= 20            THEN 'Evening'
    ELSE 'Night'
  END
"""
PERIODS = ["AM peak", "Midday", "PM peak", "Evening", "Night"]


def main() -> None:
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    con.execute("PRAGMA threads=6")
    con.execute("PRAGMA memory_limit='4GB'")
    try:
        con.execute(f"PRAGMA temp_directory='{SCRATCH}'")
    except Exception:
        pass

    base = f"read_parquet('{GLOB}', hive_partitioning=true, union_by_name=true)"
    g_stops = f"read_csv_auto('{GTFS}/*/stops.txt', union_by_name=true, all_varchar=true)"
    g_routes = f"read_csv_auto('{GTFS}/*/routes.txt', union_by_name=true, all_varchar=true)"
    g_trips = f"read_csv_auto('{GTFS}/*/trips.txt', union_by_name=true, all_varchar=true)"
    g_st = f"read_csv_auto('{GTFS}/*/stop_times.txt', union_by_name=true, all_varchar=true)"
    g_cal = f"read_csv_auto('{GTFS}/*/calendar.txt', union_by_name=true, all_varchar=true)"

    # ---------------------------------------------------------------- GTFS ref
    print("[1/6] GTFS reference: stop names, route names...")
    con.execute(f"""
        CREATE TEMP TABLE gstops AS
        SELECT trim(stop_id) AS stop_id,
               any_value(stop_name) AS stop_name,
               avg(TRY_CAST(trim(stop_lat) AS DOUBLE)) AS lat,
               avg(TRY_CAST(trim(stop_lon) AS DOUBLE)) AS lon
        FROM {g_stops} GROUP BY trim(stop_id)
    """)
    con.execute(f"""
        CREATE TEMP TABLE groutes AS
        SELECT trim(route_id) AS route_id,
               any_value(route_long_name) AS long_name
        FROM {g_routes} GROUP BY trim(route_id)
    """)
    # most common destination headsign per route+direction (for "→ Jamaica")
    con.execute(f"""
        CREATE TEMP TABLE ghead AS
        SELECT route_id, direction_id, headsign FROM (
            SELECT trim(route_id) AS route_id,
                   TRY_CAST(trim(direction_id) AS INT) AS direction_id,
                   trim(trip_headsign) AS headsign, count(*) AS c
            FROM {g_trips} WHERE trim(trip_headsign) <> '' GROUP BY 1,2,3
        ) QUALIFY row_number() OVER (PARTITION BY route_id,direction_id ORDER BY c DESC)=1
    """)

    # ------------------------------------------------- scheduled headways (wk)
    print("[2/6] scheduled weekday headways per route/dir/stop/period...")
    con.execute(f"""
        CREATE TEMP TABLE wk_trips AS
        SELECT trim(trip_id) AS trip_id, trim(route_id) AS route_id,
               TRY_CAST(trim(direction_id) AS INT) AS direction_id
        FROM {g_trips}
        WHERE trim(service_id) IN (
            SELECT trim(service_id) FROM {g_cal} WHERE trim(monday)='1'
        )
    """)
    con.execute(f"""
        CREATE TEMP TABLE sched_arr AS
        SELECT t.route_id, t.direction_id, trim(s.stop_id) AS stop_id,
               ( CAST(split_part(trim(s.arrival_time),':',1) AS INT)*3600
               + CAST(split_part(trim(s.arrival_time),':',2) AS INT)*60
               + CAST(split_part(trim(s.arrival_time),':',3) AS INT) ) AS sec
        FROM {g_st} s JOIN wk_trips t ON trim(s.trip_id)=t.trip_id
    """)
    con.execute(f"""
        CREATE TEMP TABLE sched_cell AS
        WITH g AS (
            SELECT route_id, direction_id, stop_id, sec,
                   ((sec/3600) % 24) AS h,
                   (sec - lag(sec) OVER (PARTITION BY route_id,direction_id,stop_id
                                         ORDER BY sec)) / 60.0 AS hw
            FROM sched_arr
        )
        SELECT route_id, direction_id, stop_id, {PERIOD_CASE} AS period,
               count(*) AS s_n, avg(hw) AS s_mean,
               coalesce(stddev_samp(hw),0)/nullif(avg(hw),0) AS s_cv
        FROM g WHERE hw BETWEEN 1 AND 90
        GROUP BY route_id, direction_id, stop_id, {PERIOD_CASE}
    """)

    # ----------------------------------------------- observed headways (one pass)
    print("[3/6] observed headways per route/dir/stop/period (reads 225M rows)...")
    con.execute(f"""
        CREATE TEMP TABLE hw AS
        WITH pings AS (
            SELECT route_id, direction_id, stop_id,
                   coalesce(trip_id, vehicle_id) AS run_id,
                   coalesce(start_date, strftime(fetched_at, '%Y%m%d')) AS svc_date,
                   coalesce(vehicle_timestamp, epoch(fetched_at)) AS ts
            FROM {base}
            WHERE route_id IS NOT NULL AND stop_id IS NOT NULL
        ),
        events AS (
            SELECT route_id, direction_id, stop_id, svc_date, run_id, min(ts) AS t
            FROM pings GROUP BY 1,2,3,4,5
        ),
        gaps AS (
            SELECT route_id, direction_id, stop_id, t,
                   extract('hour' FROM timezone('America/New_York', to_timestamp(t))) AS h,
                   extract('isodow' FROM timezone('America/New_York', to_timestamp(t))) AS dow,
                   (t - lag(t) OVER (PARTITION BY route_id, direction_id, stop_id, svc_date
                                     ORDER BY t)) / 60.0 AS headway_min
            FROM events
        )
        SELECT route_id, direction_id, stop_id, headway_min,
               {PERIOD_CASE} AS period, (dow BETWEEN 1 AND 5) AS weekday
        FROM gaps
        WHERE headway_min BETWEEN 1 AND 60
    """)

    # observed per cell (weekday, to match the weekday schedule baseline)
    con.execute(f"""
        CREATE TEMP TABLE obs_cell AS
        SELECT route_id, direction_id, stop_id, period,
               count(*) AS o_n, avg(headway_min) AS o_mean,
               coalesce(stddev_samp(headway_min),0)/nullif(avg(headway_min),0) AS o_cv
        FROM hw WHERE weekday GROUP BY 1,2,3,4
        HAVING count(*) >= 5
    """)

    # per-cell excess wait time (Welding: wait = H/2 * (1+CV^2))
    print("[4/6] excess wait time per cell + rollups...")
    con.execute("""
        CREATE TEMP TABLE ewt_cell AS
        SELECT o.route_id, o.direction_id, o.stop_id, o.period, o.o_n,
               o.o_mean, o.o_cv, s.s_mean, s.s_cv,
               (o.o_mean/2.0)*(1 + o.o_cv*o.o_cv) AS awt,
               (s.s_mean/2.0)*(1 + s.s_cv*s.s_cv) AS swt,
               (o.o_mean/2.0)*(1 + o.o_cv*o.o_cv)
                 - (s.s_mean/2.0)*(1 + s.s_cv*s.s_cv) AS ewt
        FROM obs_cell o JOIN sched_cell s
          ON o.route_id=s.route_id AND o.direction_id=s.direction_id
         AND o.stop_id=s.stop_id AND o.period=s.period
    """)

    # ---- all-day observed per (route,dir,stop) for the map (unchanged metric)
    con.execute("""
        CREATE TEMP TABLE stop_idx AS
        SELECT route_id, direction_id, stop_id,
               count(*) AS n_hw, avg(headway_min) AS mean_hw,
               stddev_samp(headway_min) AS sd_hw
        FROM hw GROUP BY 1,2,3 HAVING count(*) >= 10
    """)
    con.execute("""
        ALTER TABLE stop_idx ADD COLUMN cv DOUBLE;
        UPDATE stop_idx SET cv = coalesce(sd_hw,0)/nullif(mean_hw,0);
        ALTER TABLE stop_idx ADD COLUMN awful DOUBLE;
        UPDATE stop_idx SET awful = mean_hw*(1+coalesce(sd_hw,0)/nullif(mean_hw,0));
    """)

    con.execute(f"""
        CREATE TEMP TABLE route_buses AS
        SELECT route_id, count(DISTINCT vehicle_id) AS n_buses
        FROM {base} WHERE route_id IS NOT NULL GROUP BY 1
    """)

    # per route+direction+stop excess wait (weekday), for stop-detail panels
    con.execute("""
        CREATE TEMP TABLE rd_ewt AS
        SELECT route_id, direction_id, stop_id,
               sum(ewt*o_n)/sum(o_n) AS ewt, sum(o_n) AS n
        FROM ewt_cell GROUP BY 1,2,3
    """)

    # ------------------------------------------------------------ route rollup
    print("[5/6] route rollups (EWT-ranked) + per-period profiles...")
    # EWT-weighted route metrics (volume = observed headways per cell)
    con.execute("""
        CREATE TEMP TABLE route_ewt AS
        SELECT route_id,
               sum(ewt*o_n)/sum(o_n)   AS ewt,
               sum(awt*o_n)/sum(o_n)   AS awt,
               sum(swt*o_n)/sum(o_n)   AS swt,
               sum(o_mean*o_n)/sum(o_n) AS obs_mean_hw,
               sum(s_mean*o_n)/sum(o_n) AS sched_mean_hw,
               sum(o_n)                AS ewt_n
        FROM ewt_cell GROUP BY route_id
    """)
    # observed-only rollup (all routes, even unscheduled)
    routes = con.execute("""
        SELECT s.route_id,
               sum(n_hw) AS n_headways, count(*) AS n_stops,
               sum(mean_hw*n_hw)/sum(n_hw) AS avg_headway,
               sum(cv*n_hw)/sum(n_hw) AS avg_cv,
               sum(awful*n_hw)/sum(n_hw) AS awfulness,
               any_value(b.n_buses) AS n_buses,
               any_value(e.ewt) AS ewt, any_value(e.awt) AS awt,
               any_value(e.swt) AS swt,
               any_value(e.obs_mean_hw) AS obs_mean_hw,
               any_value(e.sched_mean_hw) AS sched_mean_hw,
               any_value(e.ewt_n) AS ewt_n,
               any_value(r.long_name) AS long_name
        FROM stop_idx s
        LEFT JOIN route_buses b USING (route_id)
        LEFT JOIN route_ewt  e USING (route_id)
        LEFT JOIN groutes    r USING (route_id)
        GROUP BY s.route_id HAVING sum(n_hw) >= 100
    """).fetchall()

    # per route per period: observed + scheduled + ewt
    period_rows = con.execute(f"""
        WITH o AS (
            SELECT route_id, period, count(*) AS n, avg(headway_min) AS o_mean,
                   coalesce(stddev_samp(headway_min),0)/nullif(avg(headway_min),0) AS o_cv
            FROM hw WHERE weekday GROUP BY 1,2
        ),
        s AS (
            SELECT route_id, period, sum(s_n*s_mean)/sum(s_n) AS s_mean
            FROM sched_cell GROUP BY 1,2
        )
        SELECT o.route_id, o.period, o.n, o.o_mean, o.o_cv, s.s_mean
        FROM o LEFT JOIN s USING (route_id, period)
    """).fetchall()
    prof: dict[str, dict] = {}
    for rid, period, n, o_mean, o_cv, s_mean in period_rows:
        awt = (o_mean / 2.0) * (1 + (o_cv or 0) ** 2)
        ewt = None
        if s_mean:
            # scheduled cv within period approximated small; use s_mean only here
            ewt = round(awt - s_mean / 2.0, 1)
        prof.setdefault(rid, {})[period] = {
            "n": int(n), "obs_hw": round(o_mean, 1),
            "sched_hw": round(s_mean, 1) if s_mean else None,
            "cv": round(o_cv or 0, 3),
            "awful": round(o_mean * (1 + (o_cv or 0)), 1),
            "ewt": ewt,
        }

    # ------------------------------------------------------- stop map + worst
    print("[6/6] per-stop map points (with names + EWT) + worst stops...")
    # stop-level EWT (weighted across routes/periods at the stop)
    con.execute("""
        CREATE TEMP TABLE stop_ewt AS
        SELECT stop_id, sum(ewt*o_n)/sum(o_n) AS ewt, sum(o_n) AS ewt_n
        FROM ewt_cell GROUP BY stop_id
    """)
    stops_geo = con.execute("""
        SELECT s.stop_id, g.lat, g.lon, g.stop_name,
               sum(n_hw) AS n_hw,
               sum(mean_hw*n_hw)/sum(n_hw) AS mean_hw,
               sum(cv*n_hw)/sum(n_hw)      AS cv,
               sum(awful*n_hw)/sum(n_hw)   AS awful,
               count(DISTINCT s.route_id)  AS n_routes,
               list(DISTINCT s.route_id)   AS routes,
               any_value(e.ewt) AS ewt
        FROM stop_idx s
        JOIN gstops g USING (stop_id)
        LEFT JOIN stop_ewt e USING (stop_id)
        WHERE g.lat IS NOT NULL
        GROUP BY s.stop_id, g.lat, g.lon, g.stop_name
        HAVING sum(n_hw) >= 20
    """).fetchall()

    # worst stops ranked by EWT (fall back to awfulness if no schedule)
    worst_stops = con.execute("""
        SELECT s.route_id, s.direction_id, s.stop_id, g.stop_name,
               s.n_hw, s.mean_hw, s.cv, s.awful,
               any_value(e.ewt) AS ewt, any_value(e.o_mean) AS o_mean,
               any_value(e.s_mean) AS s_mean
        FROM stop_idx s
        JOIN gstops g USING (stop_id)
        LEFT JOIN ewt_cell e
          ON e.route_id=s.route_id AND e.direction_id=s.direction_id
         AND e.stop_id=s.stop_id
        WHERE s.n_hw >= 30
        GROUP BY s.route_id, s.direction_id, s.stop_id, g.stop_name,
                 s.n_hw, s.mean_hw, s.cv, s.awful
        HAVING any_value(e.ewt) IS NOT NULL
        ORDER BY ewt DESC LIMIT 80
    """).fetchall()

    span = con.execute(f"""
        SELECT CAST(min(fetched_at) AS VARCHAR), CAST(max(fetched_at) AS VARCHAR),
               count(DISTINCT CAST(fetched_at AS DATE)), count(*),
               count(DISTINCT route_id), count(DISTINCT vehicle_id), count(DISTINCT stop_id)
        FROM {base}
    """).fetchone()

    def fnum(x, nd=2):
        return round(x, nd) if x is not None else None

    # sort routes by EWT (scheduled routes first, worst EWT on top),
    # then unscheduled routes by awfulness after
    def route_sort_key(r):
        ewt = r[7]
        return (0, -ewt) if ewt is not None else (1, -r[5])
    routes_sorted = sorted(routes, key=route_sort_key)

    route_list = [{
        "rank": i, "route_id": r[0], "long_name": r[13],
        "n_headways": int(r[1]), "n_stops": int(r[2]),
        "avg_headway": fnum(r[3]), "avg_cv": fnum(r[4], 3),
        "awfulness": fnum(r[5]),
        "n_buses": int(r[6]) if r[6] else None,
        "ewt": fnum(r[7], 1), "awt": fnum(r[8], 1), "swt": fnum(r[9], 1),
        "obs_mean_hw": fnum(r[10], 1), "sched_mean_hw": fnum(r[11], 1),
        "ewt_n": int(r[12]) if r[12] else None,
        "periods": prof.get(r[0], {}),
    } for i, r in enumerate(routes_sorted, 1)]

    stops_list = [{
        "stop_id": s[0], "lat": round(s[1], 5), "lon": round(s[2], 5),
        "name": s[3],
        "n_headways": int(s[4]), "mean_headway": round(s[5], 1),
        "cv": round(s[6], 3), "awfulness": round(s[7], 2),
        "n_routes": int(s[8]), "routes": sorted(s[9])[:8],
        "ewt": fnum(s[10], 1),
    } for s in stops_geo]

    worst = [{
        "route_id": w[0], "direction_id": w[1], "stop_id": w[2], "name": w[3],
        "n_headways": int(w[4]), "mean_headway": round(w[5], 1),
        "cv": round(w[6], 3), "awfulness": round(w[7], 2),
        "ewt": fnum(w[8], 1), "obs_hw": fnum(w[9], 1), "sched_hw": fnum(w[10], 1),
    } for w in worst_stops]

    # per-stop detail: each route+direction serving a mapped stop, with its
    # destination headsign, all-day headway/bunching, and weekday excess wait.
    print("      per-stop route/direction detail...")
    detail_rows = con.execute("""
        SELECT s.stop_id, s.route_id, s.direction_id, h.headsign,
               s.mean_hw, s.cv, s.n_hw, e.ewt
        FROM stop_idx s
        LEFT JOIN rd_ewt e USING (route_id, direction_id, stop_id)
        LEFT JOIN ghead  h ON h.route_id=s.route_id AND h.direction_id=s.direction_id
    """).fetchall()
    mapped = {s["stop_id"] for s in stops_list}
    stop_detail: dict[str, list] = {}
    for sid, rid, did, head, hw, cv, n, ewt in detail_rows:
        if sid not in mapped:
            continue
        stop_detail.setdefault(sid, []).append({
            "r": rid, "d": did, "to": head,
            "hw": round(hw, 1), "cv": round(cv, 3), "n": int(n),
            "e": round(ewt, 1) if ewt is not None else None,
        })
    for sid, rows_ in stop_detail.items():
        rows_.sort(key=lambda d: (d["e"] is None, -(d["e"] or 0)))
        del rows_[12:]

    n_scheduled = sum(1 for r in route_list if r["ewt"] is not None)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data_span": {"first": span[0], "last": span[1], "days": int(span[2])},
        "totals": {
            "rows": int(span[3]), "routes_seen": int(span[4]), "vehicles": int(span[5]),
            "stops": int(span[6]), "routes_scored": len(route_list),
            "routes_with_schedule": n_scheduled,
            "stops_mapped": len(stops_list),
        },
        "periods": PERIODS,
        "primary_metric": "ewt",
        "method": (
            "Excess Wait Time (min) = actual wait - scheduled wait, where wait = "
            "(mean headway / 2) * (1 + CV^2), computed per time-of-day period from "
            "observed stop headways vs. the weekday GTFS schedule, then volume-weighted. "
            "Observed-only awfulness = mean(headway)*(1+CV) is kept for the map."
        ),
        "routes": route_list,
        "stops_geo": stops_list,
        "worst_stops": worst,
        "stop_detail": stop_detail,
    }
    (OUT / "route_index.json").write_text(json.dumps(payload))
    print(f"\nwrote {OUT/'route_index.json'}")
    print(f"  {len(route_list)} routes ({n_scheduled} with schedule), "
          f"{len(stops_list)} mapped stops, {payload['data_span']['days']} days")


if __name__ == "__main__":
    main()
