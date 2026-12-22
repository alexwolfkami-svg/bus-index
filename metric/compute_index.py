#!/usr/bin/env python3
"""
Bus Index: roll the cleaned headways up into the numbers the site shows.

Input is data/headways/ (built by metric/headways.py, which explains how raw
pings become trustworthy headways). This script does no cleaning of its own.

  wait       = sum(h^2) / (2*sum(h))   what someone turning up at random waits
  timetable  = the same sum over the scheduled buses, same dates, same hours
  extra wait = wait - timetable

Everything here is weekday service. Stops are weighted by how many buses are
scheduled there, and times of day by how many buses run in them, so a recorder
that happened to be awake more in the evening doesn't tilt the result.

Out: metric/out/route_index.json
Run: .venv/bin/python metric/compute_index.py      (after metric/headways.py)
"""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
VP = str(ROOT / "data" / "vehicle_positions" / "date=*" / "*.parquet")
HW = ROOT / "data" / "headways"
GTFS = str(ROOT / "data" / "gtfs")
OUT = Path(__file__).resolve().parent / "out"
PERIODS = ["AM peak", "Midday", "PM peak", "Evening", "Night"]
MIN_CELL = 8        # headways needed before a stop/period cell counts
MIN_STOP = 60       # ... before a stop goes on the map
MIN_ROUTE = 300     # ... before a route is scored


def load_cells(con):
    """cell = route x direction x stop x day type x period, observed beside scheduled."""
    con.execute(f"""CREATE TABLE cov AS SELECT kind, period, sum(hrs) AS hrs,
        CASE period WHEN 'AM peak' THEN 4 WHEN 'Midday' THEN 6 WHEN 'PM peak' THEN 4 WHEN 'Evening' THEN 4 ELSE 6 END AS len
        FROM read_parquet('{HW}/cover/*.parquet') GROUP BY kind, period""")
    for t in ("obs", "sched"):
        con.execute(f"""CREATE TABLE {t} AS SELECT r, d, stop, kind, period, sum(n) AS n, sum(w) AS w,
            sum(wh) AS wh, sum(whh) AS whh, sum(late15) AS late15 FROM read_parquet('{HW}/{t}/*.parquet') GROUP BY ALL""")
    con.execute(f"""CREATE TABLE cell AS
        SELECT o.r, o.d, o.stop, o.kind, o.period, o.n,
               o.whh/(2*o.wh) AS awt, s.whh/(2*s.wh) AS swt,
               o.wh/o.w AS ohw, s.wh/s.w AS shw, o.late15/o.wh AS p15,
               sqrt(greatest(0, o.whh/o.w - (o.wh/o.w)*(o.wh/o.w)))/(o.wh/o.w) AS cv,
               s.w/c.hrs AS bph,            -- scheduled buses per hour
               s.w/c.hrs*c.len AS buses     -- scheduled buses per day in this period
        FROM obs o JOIN sched s USING (r, d, stop, kind, period) JOIN cov c USING (kind, period)
        WHERE o.n >= {MIN_CELL} AND c.hrs >= 5""")


ROLL = ("sum(n) AS n, sum(awt*buses)/sum(buses) AS awt, sum(swt*buses)/sum(buses) AS swt, "
        "sum(ohw*buses)/sum(buses) AS ohw, sum(shw*buses)/sum(buses) AS shw, sum(cv*buses)/sum(buses) AS cv, "
        "sum(p15*buses)/sum(buses) AS p15")


def main() -> None:
    con = duckdb.connect()
    con.execute("PRAGMA memory_limit='4GB'")
    con.execute("SET TimeZone='America/New_York'")
    load_cells(con)

    def gtfs(f):
        return f"read_csv_auto('{GTFS}/*/{f}.txt', union_by_name=true, all_varchar=true)"
    names = dict(con.execute(f"SELECT trim(route_id), any_value(trim(route_long_name)) FROM {gtfs('routes')} GROUP BY 1").fetchall())
    heads = {(r, d): h for r, d, h in con.execute(f"""
        SELECT trim(route_id) r, TRY_CAST(trim(direction_id) AS INT) d, trim(trip_headsign) h FROM {gtfs('trips')}
        WHERE trim(trip_headsign)<>'' GROUP BY 1, 2, 3
        QUALIFY row_number() OVER (PARTITION BY r, d ORDER BY count(*) DESC)=1""").fetchall()}
    con.execute(f"""CREATE TABLE gstops AS SELECT trim(stop_id) AS stop, any_value(trim(stop_name)) AS name,
        avg(TRY_CAST(trim(stop_lat) AS DOUBLE)) AS lat, avg(TRY_CAST(trim(stop_lon) AS DOUBLE)) AS lon
        FROM {gtfs('stops')} GROUP BY 1""")

    def f(x, nd=1):
        return None if x is None else round(x, nd)

    periods: dict[str, dict] = {}
    for r, p, n, awt, swt, ohw, shw, _cv, _p in con.execute(
            f"SELECT r, period, {ROLL} FROM cell WHERE kind='weekday' GROUP BY r, period").fetchall():
        periods.setdefault(r, {})[p] = {"n": int(n), "awt": f(awt), "swt": f(swt), "ewt": f(awt - swt),
                                        "obs_hw": f(ohw), "sched_hw": f(shw)}
    routes = []
    for r, n, awt, swt, ohw, shw, cv, p15, stops in con.execute(f"""
            SELECT r, {ROLL}, count(DISTINCT stop) FROM cell WHERE kind='weekday' GROUP BY r
            HAVING sum(n) >= {MIN_ROUTE} ORDER BY sum((awt-swt)*buses)/sum(buses) DESC""").fetchall():
        routes.append({"route_id": r, "long_name": names.get(r), "n_headways": int(n), "n_stops": int(stops),
                       "awt": f(awt), "swt": f(swt), "ewt": f(awt - swt), "obs_mean_hw": f(ohw),
                       "sched_mean_hw": f(shw), "avg_cv": f(cv, 3), "p15": f(p15, 3), "periods": periods.get(r, {})})
    scored = {x["route_id"] for x in routes}

    stops_geo = []
    for sid, name, lat, lon, rts, n, awt, swt, ohw, shw, _cv, _p in con.execute(f"""
            SELECT stop, any_value(name), any_value(lat), any_value(lon), list(DISTINCT r ORDER BY r), {ROLL}
            FROM cell JOIN gstops USING (stop) WHERE kind='weekday' AND lat IS NOT NULL GROUP BY stop
            HAVING sum(n) >= {MIN_STOP} ORDER BY stop""").fetchall():
        rts = [x for x in rts if x in scored]
        if rts:
            stops_geo.append({"stop_id": sid, "name": name, "lat": round(lat, 5), "lon": round(lon, 5), "routes": rts,
                              "n": int(n), "awt": f(awt), "ewt": f(awt - swt)})
    mapped = {s["stop_id"] for s in stops_geo}

    detail: dict[str, list] = {}
    for sid, r, d, n, awt, swt, ohw, shw, _cv, _p in con.execute(
            f"SELECT stop, r, d, {ROLL} FROM cell WHERE kind='weekday' GROUP BY stop, r, d HAVING sum(n)>=20").fetchall():
        if sid in mapped and r in scored:
            detail.setdefault(sid, []).append({"r": r, "d": d, "to": heads.get((r, d)), "n": int(n),
                                               "w": f(awt), "e": f(awt - swt)})
    for rows in detail.values():
        rows.sort(key=lambda x: -x["w"])

    span = con.execute(f"""SELECT CAST(min(fetched_at) AS VARCHAR), CAST(max(fetched_at) AS VARCHAR), count(DISTINCT CAST(fetched_at AS DATE)), count(*),
        count(DISTINCT vehicle_id) FROM read_parquet('{VP}', hive_partitioning=true, union_by_name=true)""").fetchone()
    used = con.execute(f"SELECT count(DISTINCT day), min(day), max(day), sum(hrs) FROM read_parquet('{HW}/cover/*.parquet')").fetchone()
    payload = {
        "generated_at": datetime.now(ZoneInfo("America/New_York")).isoformat(timespec="seconds"),
        "data_span": {"first": str(span[0])[:10], "last": str(span[1])[:10], "days": int(span[2]),
                      "used_days": int(used[0]), "used_first": str(used[1]), "used_last": str(used[2]),
                      "used_hours": round(used[3])},
        "totals": {"rows": int(span[3]), "vehicles": int(span[4]), "routes_scored": len(routes),
                   "stops_mapped": len(stops_geo), "headways": sum(x["n_headways"] for x in routes)},
        "periods": PERIODS, "routes": routes, "stops_geo": stops_geo, "stop_detail": detail,
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "route_index.json").write_text(json.dumps(payload, separators=(",", ":")))
    med = lambda k: sorted(x[k] for x in routes)[len(routes) // 2]
    print(f"{len(routes)} routes, {len(stops_geo)} stops, {used[0]} usable days; "
          f"median wait {med('awt')} vs timetable {med('swt')} (extra {med('ewt')})")


if __name__ == "__main__":
    main()
