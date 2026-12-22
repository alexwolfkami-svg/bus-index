#!/usr/bin/env python3
"""
Turn raw pings into trustworthy headways, one service day at a time (cached).

Why this exists: the first version of the metric had two faults, both pushing
"extra wait" up:
  * it stacked every weekday timetable in the GTFS (school-day, no-school and
    holiday) on top of each other, so buses looked scheduled 2-3x too often;
  * the laptop recorder naps, and a nap was counted as "no bus came".

What it does now, for every service day:
  1. RECORDING SEGMENTS. Only stretches of >= 2 h with no polling gap over 150 s
     count. A headway must start and end inside the same segment. Long headways
     are likelier to be cut off by a segment's end, so each one is weighted by
     L/(L-h) to undo that (Horvitz-Thompson).
  2. ARRIVALS. The feed reports a bus's NEXT stop, so the last ping naming a stop
     is the moment it gets there. Stops passed between two 30 s pings are filled
     in by interpolating along the trip's own timetable.
  3. THE TIMETABLE THAT ACTUALLY RAN. Scheduled headways come from the services
     active on that exact date, cut to the same segments and put through the
     same maths, so both sides are like for like.

wait           = sum(w*h^2) / (2*sum(w*h))        identical to (mean/2)*(1+CV^2)
P(wait > 15 m) = sum(w*max(h-15,0)) / sum(w*h)

Out: data/headways/{obs,sched}/date=YYYY-MM-DD.parquet
Run: .venv/bin/python metric/headways.py [--rebuild]
"""
from __future__ import annotations

import datetime as dt
import glob
import os
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

ROOT = Path(__file__).resolve().parent.parent
VP = ROOT / "data" / "vehicle_positions"
GTFS = ROOT / "data" / "gtfs"
OUT = ROOT / "data" / "headways"
NY = ZoneInfo("America/New_York")
MAX_POLL_GAP_S = 150
MIN_SEG_MIN = 120
MAX_HW = 90
MIN_TRIP_MATCH = 0.6     # below this the GTFS on disk is not the timetable that ran

PERIOD = """CASE WHEN {h} >= 6 AND {h} < 10 THEN 'AM peak' WHEN {h} >= 10 AND {h} < 16 THEN 'Midday'
                 WHEN {h} >= 16 AND {h} < 20 THEN 'PM peak' WHEN {h} >= 20 THEN 'Evening' ELSE 'Night' END"""


def connect():
    con = duckdb.connect()
    con.execute("SET TimeZone='America/New_York'")
    con.execute("PRAGMA memory_limit='4GB'")
    con.execute("PRAGMA preserve_insertion_order=false")
    con.execute(f"PRAGMA temp_directory='{tempfile.gettempdir()}/busindex_duck'")
    return con


def load_segments(con):
    """Unbroken recording stretches, in epoch seconds."""
    con.execute(f"""
        CREATE OR REPLACE TABLE seg AS
        WITH p AS (SELECT DISTINCT epoch(fetched_at) AS t
                   FROM read_parquet('{VP}/date=*/*.parquet', hive_partitioning=true, union_by_name=true)),
        a AS (SELECT t, CASE WHEN t - lag(t) OVER (ORDER BY t) <= {MAX_POLL_GAP_S} THEN 0 ELSE 1 END AS b FROM p),
        c AS (SELECT t, sum(b) OVER (ORDER BY t) AS s FROM a)
        SELECT s, min(t) AS a, max(t) AS b, (max(t)-min(t))/60.0 AS len
        FROM c GROUP BY s HAVING max(t)-min(t) >= {MIN_SEG_MIN}*60""")


def load_gtfs(con):
    def rd(f):
        return (f"read_csv_auto('{GTFS}/*/{f}.txt', union_by_name=true, all_varchar=true, filename=true)")
    con.execute(f"""CREATE OR REPLACE TABLE cal AS SELECT split_part(filename,'/',-2) AS f, trim(service_id) AS s,
        [trim(monday),trim(tuesday),trim(wednesday),trim(thursday),trim(friday),trim(saturday),trim(sunday)] AS dows,
        trim(start_date) AS a, trim(end_date) AS b FROM {rd('calendar')}""")
    con.execute(f"""CREATE OR REPLACE TABLE cald AS SELECT split_part(filename,'/',-2) AS f, trim(service_id) AS s,
        trim(date) AS d, trim(exception_type) AS e FROM {rd('calendar_dates')}""")
    con.execute(f"""CREATE OR REPLACE TABLE trips_all AS SELECT split_part(filename,'/',-2) AS f, trim(trip_id) AS trip,
        trim(route_id) AS r, TRY_CAST(trim(direction_id) AS INT) AS d, trim(service_id) AS s FROM {rd('trips')}""")
    sec = "+".join(f"CAST(split_part(trim(arrival_time),':',{i}) AS INT)*{m}" for i, m in ((1, 3600), (2, 60), (3, 1)))
    con.execute(f"""CREATE OR REPLACE TABLE st AS
        SELECT split_part(filename,'/',-2) AS f, trim(trip_id) AS trip, trim(stop_id) AS stop,
               CAST(stop_sequence AS INT) AS q, {sec} AS sec FROM {rd('stop_times')}
        QUALIFY row_number() OVER (PARTITION BY filename, trip_id, stop_id ORDER BY CAST(stop_sequence AS INT)) = 1""")
    con.execute("""CREATE OR REPLACE TABLE feeds AS SELECT f, split_part(f,'@',1) AS boro, min(a) AS a, max(b) AS b
        FROM (SELECT f, a, b FROM cal UNION ALL SELECT f, d, d FROM cald WHERE e='1') GROUP BY f""")


def expired(con, day: dt.date):
    """Boroughs whose newest timetable on disk ends before this date."""
    return [b for (b,) in con.execute("SELECT boro FROM feeds GROUP BY boro HAVING max(b) < ? ORDER BY 1",
                                      [day.strftime("%Y%m%d")]).fetchall()]


def active_services(con, day: dt.date):
    """Sets `trips` and `svc` to what ran on this date. Several timetables per borough can sit in
    data/gtfs (bronx, bronx@20270103-ab12cd, ...). Exactly one per borough is used for a date: the
    newest. Adding them together is what once made waits look double the timetable. A timetable's
    first day can hold only a few late-night trips, so a newer one takes over once it has at least
    half as many trips as the other."""
    ymd = day.strftime("%Y%m%d")
    con.execute(f"""CREATE OR REPLACE TABLE svc AS
        SELECT f, s FROM cal WHERE dows[{day.isoweekday()}]='1' AND '{ymd}' BETWEEN a AND b
          AND NOT EXISTS (SELECT 1 FROM cald x WHERE x.f=cal.f AND x.s=cal.s AND x.d='{ymd}' AND x.e='2')
        UNION SELECT f, s FROM cald WHERE d='{ymd}' AND e='1'""")
    con.execute("""CREATE OR REPLACE TABLE feed AS
        WITH n AS (SELECT boro, f, a, count(*) AS n FROM trips_all JOIN svc USING (f, s) JOIN feeds USING (f) GROUP BY ALL)
        SELECT f FROM (SELECT *, max(n) OVER (PARTITION BY boro) AS top FROM n) WHERE n >= 0.5*top
        QUALIFY row_number() OVER (PARTITION BY boro ORDER BY a DESC, f DESC) = 1""")
    con.execute("DELETE FROM svc WHERE f NOT IN (SELECT f FROM feed)")
    con.execute("CREATE OR REPLACE TEMP VIEW trips AS SELECT * FROM trips_all SEMI JOIN feed USING (f)")
    return con.execute("SELECT count(*) FROM svc").fetchone()[0]


def day_type(con) -> str:
    """Which timetable ran: weekday / saturday / sunday (holidays run as one of these)."""
    row = con.execute("""SELECT CASE WHEN s ILIKE '%saturday%' THEN 'saturday' WHEN s ILIKE '%sunday%' THEN 'sunday'
                                     ELSE 'weekday' END AS k, count(*) AS n
                         FROM trips JOIN svc USING (f, s) GROUP BY 1 ORDER BY n DESC LIMIT 1""").fetchone()
    return row[0]


def headway_sql(src: str) -> str:
    """src has r,d,stop,t (epoch s), sid (segment), sa, sl (segment length in minutes)."""
    hr = "extract('hour' FROM to_timestamp(t0))"
    return f"""
        WITH g AS (SELECT r, d, stop, sl, lag(t) OVER (PARTITION BY r,d,stop,sid ORDER BY t) AS t0, t FROM {src})
        SELECT r, d, stop, {PERIOD.format(h=hr)} AS period, (t-t0)/60.0 AS h, sl/(sl-(t-t0)/60.0) AS w
        FROM g WHERE t0 IS NOT NULL AND t > t0 AND (t-t0)/60.0 <= {MAX_HW}"""


def process(con, day: dt.date) -> str:
    ymd = day.strftime("%Y%m%d")
    if not active_services(con, day):
        return "no timetable on disk for this date"
    if expired(con, day):        # leave the day unmeasured; it is retried once the new timetable arrives
        return f"timetable expired for {', '.join(expired(con, day))}"
    start = dt.datetime.combine(day, dt.time(0), NY).timestamp()
    end = start + 30 * 3600
    nseg = con.execute("SELECT count(*) FROM seg WHERE b > ? AND a < ?", [start, end]).fetchone()[0]
    if not nseg:
        return "no unbroken recording"
    files = [f for k in (0, 1) for f in glob.glob(f"{VP}/date={day + dt.timedelta(days=k)}/*.parquet")]
    if not files:
        return "no data"
    con.execute(f"""CREATE OR REPLACE TABLE sight AS
        SELECT trim(route_id) AS r, direction_id AS d, trim(stop_id) AS stop, trip_id AS trip, g.s AS sid,
               max(coalesce(vehicle_timestamp, epoch(fetched_at))) AS t, max(epoch(fetched_at)) AS f,
               any_value(g.b) AS sb, any_value(g.len) AS sl
        FROM read_parquet({files}, union_by_name=true) v JOIN seg g ON epoch(v.fetched_at) BETWEEN g.a AND g.b
        WHERE route_id IS NOT NULL AND stop_id IS NOT NULL AND trip_id IS NOT NULL AND start_date='{ymd}'
        GROUP BY 1,2,3,4,5""")
    n, m = con.execute("SELECT count(DISTINCT trip), count(DISTINCT trip) FILTER (WHERE trip IN "
                       "(SELECT trip FROM trips)) FROM sight").fetchone()
    if not n or m / n < MIN_TRIP_MATCH:
        return f"timetable mismatch ({m}/{n} trips known)"
    # the last ping naming a stop = arrival, unless the segment simply ended there
    con.execute("""CREATE OR REPLACE TABLE arr AS
        WITH tq AS (SELECT DISTINCT trip, sid, sl FROM sight),
        k AS (SELECT tq.trip, tq.sid, tq.sl, tr.r, tr.d, st.stop, st.q, st.sec,
                     CASE WHEN x.f < x.sb-90 THEN x.t END AS t,
                     max(st.q) OVER (PARTITION BY tq.trip, tq.sid) AS lastq
              FROM tq JOIN trips tr USING (trip) JOIN st ON st.trip=tr.trip AND st.f=tr.f
              LEFT JOIN sight x ON x.trip=tq.trip AND x.sid=tq.sid AND x.stop=st.stop),
        i AS (SELECT *, last_value(t IGNORE NULLS) OVER b AS t1,
                     last_value(CASE WHEN t IS NOT NULL THEN sec END IGNORE NULLS) OVER b AS s1,
                     first_value(t IGNORE NULLS) OVER a AS t2,
                     first_value(CASE WHEN t IS NOT NULL THEN sec END IGNORE NULLS) OVER a AS s2
              FROM k WINDOW b AS (PARTITION BY trip,sid ORDER BY q ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),
                            a AS (PARTITION BY trip,sid ORDER BY q ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING))
        SELECT r, d, stop, sid, sl, coalesce(t, t1+(t2-t1)*(sec-s1)/nullif(s2-s1,0)) AS t
        FROM i WHERE q < lastq AND (t IS NOT NULL OR (t2 >= t1 AND t2-t1 <= 900 AND s2 > s1))
        UNION ALL
        SELECT r, d, stop, sid, sl, t FROM sight WHERE f < sb-90 AND trip NOT IN (SELECT trip FROM trips)""")
    con.execute(f"""CREATE OR REPLACE TABLE plan AS
        WITH p AS (SELECT tr.r, tr.d, st.stop, {start}+st.sec AS t, st.q,
                          max(st.q) OVER (PARTITION BY tr.f, tr.trip) AS lastq
                   FROM trips tr JOIN svc USING (f, s) JOIN st ON st.trip=tr.trip AND st.f=tr.f)
        SELECT r, d, stop, t, g.s AS sid, g.len AS sl FROM p JOIN seg g ON p.t BETWEEN g.a AND g.b WHERE q < lastq""")
    kind = day_type(con)
    for name, src in (("obs", "arr"), ("sched", "plan")):
        con.execute(f"CREATE OR REPLACE TABLE hw AS {headway_sql(src)}")
        path = OUT / name / f"date={day}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        con.execute(f"""COPY (SELECT r, d, stop, period, '{kind}' AS kind, count(*) AS n, sum(w) AS w,
                               sum(w*h) AS wh, sum(w*h*h) AS whh,
                               sum(w*greatest(h-15,0)) AS late15   -- late15/wh = chance of waiting over 15 min
                        FROM hw GROUP BY ALL) TO '{path}' (FORMAT parquet, COMPRESSION zstd)""")
    # hours of unbroken recording per period, for weighting and for honesty
    con.execute(f"""CREATE OR REPLACE TABLE mins AS
        SELECT to_timestamp({start}+60*i) AS ts, extract('hour' FROM to_timestamp({start}+60*i)) AS hr
        FROM range(0,1440) x(i) JOIN seg g ON {start}+60*i BETWEEN g.a AND g.b""")
    path = OUT / "cover" / f"date={day}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"""COPY (SELECT DATE '{day}' AS day, '{kind}' AS kind, {PERIOD.format(h='hr')} AS period,
                           count(*)/60.0 AS hrs FROM mins GROUP BY ALL) TO '{path}' (FORMAT parquet)""")
    return f"ok ({kind}, {m}/{n} trips matched)"


def main():
    con = connect()
    load_segments(con)
    load_gtfs(con)
    now = dt.datetime.now(NY)
    # a service day runs past midnight: it is complete only after 5 am the next day
    last = (now - dt.timedelta(hours=29)).date()
    first = dt.datetime.strptime(con.execute("SELECT min(a) FROM cal").fetchone()[0], "%Y%m%d").date()
    done = set() if "--rebuild" in sys.argv else \
        {os.path.basename(p)[5:15] for p in glob.glob(str(OUT / "cover" / "*.parquet"))}
    day = first
    while day <= last:
        if str(day) not in done:
            print(f"[headways] {day}: {process(con, day)}", flush=True)
        day += dt.timedelta(days=1)
    print("[headways] up to date through", last)


if __name__ == "__main__":
    main()
