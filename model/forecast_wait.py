#!/usr/bin/env python3
"""
What will I wait? A 7-day outlook for every route and time of day.

Day to day, citywide waits barely move (about 3%), so "next week's average" is
not a useful prediction. What changes a rider's wait is the route, the hour, and
which timetable runs that day (weekday, Saturday, Sunday, school break, holiday).
The model is built from exactly those:

    expected wait = that date's own timetable wait
                  + the extra wait this route usually adds at that time of day

The extra is learned from recorded days, weighted by hours recorded, and pulled
toward the route's overall extra when a time slot has little data.

Test: each recent day is predicted using only data from at least 7 days earlier,
then compared with what was recorded. Two simple guesses are scored on the same
days: trusting the timetable, and using the route's one overall average.

Reads : data/headways/ (metric/headways.py), data/gtfs/
Out   : model/out/forecast.json
Run   : .venv/bin/python model/forecast_wait.py
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "metric"))
import headways as H  # noqa: E402

OUT = ROOT / "model" / "out" / "forecast.json"
PERIODS = ["AM peak", "Midday", "PM peak", "Evening"]
HORIZON = 7
MIN_HRS = 1.5         # a period-day needs this much recording to count
MIN_N = 20            # ... and this many headways on the route
SHRINK_H = 6.0        # hours of evidence at which a slot's own average gets half the say
WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def daily(con) -> pd.DataFrame:
    """One row per route x day x period: recorded wait and timetable wait over the same minutes."""
    day = "regexp_extract(filename,'date=([0-9-]+)',1)"
    df = con.execute(f"""
        WITH c AS (SELECT CAST(day AS VARCHAR) AS day, kind, period, hrs FROM read_parquet('{H.OUT}/cover/*.parquet')),
        k AS (SELECT kind, period, sum(hrs) AS hrs FROM c GROUP BY 1,2),
        f AS (SELECT r, d, stop, kind, period, sum(w) AS b FROM read_parquet('{H.OUT}/sched/*.parquet') GROUP BY ALL),
        o AS (SELECT {day} AS day, * EXCLUDE (filename) FROM read_parquet('{H.OUT}/obs/*.parquet', filename=true)),
        s AS (SELECT {day} AS day, * EXCLUDE (filename) FROM read_parquet('{H.OUT}/sched/*.parquet', filename=true)),
        oo AS (SELECT day, r, kind, period, sum(n) AS n, sum(b*whh)/(2*sum(b*wh)) AS wait FROM o JOIN f USING (r,d,stop,kind,period) GROUP BY ALL),
        ss AS (SELECT day, r, kind, period, sum(b*whh)/(2*sum(b*wh)) AS plan FROM s JOIN f USING (r,d,stop,kind,period) GROUP BY ALL)
        SELECT oo.*, ss.plan, c.hrs FROM oo JOIN ss USING (day, r, kind, period) JOIN c USING (day, kind, period)""").df()
    df = df[df.period.isin(PERIODS) & (df.hrs >= MIN_HRS) & (df.n >= MIN_N)].copy()
    df["extra"] = df.wait - df.plan
    df["weekend"] = df.kind != "weekday"
    df["d"] = pd.to_datetime(df.day)
    return df


def learn(tr: pd.DataFrame):
    """extra wait per (route, weekend?, period), shrunk toward the route's own overall extra."""
    g = tr.assign(x=tr.extra * tr.hrs)
    city = g.x.sum() / g.hrs.sum()
    rt = g.groupby("r")[["x", "hrs"]].sum()
    rt = (rt.x + SHRINK_H * city) / (rt.hrs + SHRINK_H)
    c = g.groupby(["r", "weekend", "period"])[["x", "hrs"]].sum()
    slot = (c.x + SHRINK_H * c.index.get_level_values(0).map(rt)) / (c.hrs + SHRINK_H)
    return city, rt.to_dict(), slot.to_dict()


def extra(model, r, weekend, period):
    city, rt, slot = model
    return slot.get((r, weekend, period), rt.get(r, city))


def backtest(df: pd.DataFrame) -> dict:
    days = sorted(df.d.unique())
    rows = []
    for t in days[int(len(days) * 0.45):]:
        tr = df[df.d <= t - pd.Timedelta(days=7)]
        te = df[df.d == t]
        if tr.empty:
            continue
        m = learn(tr)
        avg = (tr.wait * tr.hrs).groupby(tr.r).sum() / tr.hrs.groupby(tr.r).sum()
        pred = [p + extra(m, r, w, q) for p, r, w, q in zip(te.plan, te.r, te.weekend, te.period)]
        rows.append(pd.DataFrame({"y": te.wait, "pred": pred, "plan": te.plan, "avg": te.r.map(avg), "d": t,
                                  "period": te.period, "weekend": te.weekend, "train": tr.d.nunique()}))
    b = pd.concat(rows).dropna()
    e = (b.pred - b.y).abs()
    ratio = b.y / b.pred
    mae = lambda c: float((b[c] - b.y).abs().mean())
    r2 = lambda c: round(1 - float(((b.y - b[c]) ** 2).sum() / ((b.y - b.y.mean()) ** 2).sum()), 2)
    # Misses on the same day are related, so uncertainty comes from resampling whole days.
    g = b.assign(m=e, t=(b.plan - b.y).abs(), n=1).groupby("d")[["m", "t", "n"]].sum().to_numpy()
    bs = g[np.random.default_rng(0).integers(0, len(g), (5000, len(g)))].sum(axis=1)
    ci = lambda x, k: [round(float(v), k) for v in np.percentile(x, [2.5, 97.5])]
    by = lambda c: {str(k): {"mae": round(float(v.mean()), 2), "n": int(len(v))} for k, v in e.groupby(b[c])}
    return {"days": int(b.d.nunique()), "checks": int(len(b)), "mae": round(float(e.mean()), 2),
            "median_err": round(float(e.median()), 2),
            "within2_pct": round(100 * float((e <= 2).mean())),
            "within": {str(k): round(100 * float((e <= k).mean())) for k in (1, 2, 3, 5)},
            "first": str(b.d.min())[:10], "last": str(b.d.max())[:10], "min_train_days": int(b.train.min()),
            "bias": round(float((b.pred - b.y).mean()), 2), "rmse": round(float(((b.pred - b.y) ** 2).mean() ** .5), 2),
            "r2": {"model": r2("pred"), "timetable": r2("plan"), "average": r2("avg")},
            "mae_ci": ci(bs[:, 0] / bs[:, 2], 2),
            "better_pct": round(100 * (1 - g[:, 0].sum() / g[:, 1].sum())),
            "better_ci": ci(100 * (1 - bs[:, 0] / bs[:, 1]), 0), "days_better": int((g[:, 0] < g[:, 1]).sum()),
            "by_period": by("period"), "by_weekend": by("weekend"),
            "timetable_mae": round(mae("plan"), 2), "average_mae": round(mae("avg"), 2),
            "lo": round(float(ratio.quantile(.1)), 3), "hi": round(float(ratio.quantile(.9)), 3)}


def rain_effect(df: pd.DataFrame) -> dict | None:
    """Are waits longer on wet days? Compared within route, slot and day type."""
    p = ROOT / "data" / "weather" / "nyc_daily.json"
    if not p.exists():
        return None
    wx = json.loads(p.read_text())
    typ = df.groupby(["r", "kind", "period"]).wait.transform("mean")
    g = df.assign(a=df.wait * df.hrs, b=typ * df.hrs).groupby("day")[["a", "b"]].sum()
    g = (g.a / g.b).to_frame("ratio")
    g["rain"] = [(wx.get(d) or {}).get("precip") for d in g.index]
    g = g.dropna()
    wet, dry = g[g.rain >= 5].ratio, g[g.rain < 1].ratio
    if len(wet) < 5:
        return None
    diff = 100 * (wet.mean() / dry.mean() - 1)
    se = 100 * float(np.sqrt(wet.var() / len(wet) + dry.var() / len(dry)))
    return {"wet_days": int(len(wet)), "dry_days": int(len(dry)), "pct": round(float(diff), 1), "se": round(se, 1)}


def timetable_wait(con, day: dt.date):
    """Planned wait per route and period for one future date, or None if no timetable covers it."""
    if not H.active_services(con, day):
        return None, None
    kind = H.day_type(con)
    con.execute("""CREATE OR REPLACE TABLE fplan AS
        WITH p AS (SELECT tr.r, tr.d, st.stop, st.sec AS t, st.q, max(st.q) OVER (PARTITION BY tr.f, tr.trip) AS lastq
                   FROM trips tr JOIN svc USING (f, s) JOIN st ON st.trip=tr.trip AND st.f=tr.f)
        SELECT r, d, stop, t FROM p WHERE q < lastq""")
    rows = con.execute(f"""
        WITH g AS (SELECT r, d, stop, lag(t) OVER (PARTITION BY r,d,stop ORDER BY t) AS t0, t FROM fplan),
        h AS (SELECT r, d, stop, {H.PERIOD.format(h='((t0//3600)%24)')} AS period, (t-t0)/60.0 AS h
              FROM g WHERE t0 IS NOT NULL AND t>t0 AND t-t0 <= {H.MAX_HW}*60),
        c AS (SELECT r, period, count(*) AS b, sum(h) AS wh, sum(h*h) AS whh FROM h GROUP BY r, d, stop, period)
        SELECT r, period, sum(b*whh)/(2*sum(b*wh)) FROM c GROUP BY 1,2""").fetchall()
    return kind, {(r, p): w for r, p, w in rows}


def main():
    con = H.connect()
    df = daily(con)
    bt = backtest(df)
    model = learn(df)
    known = set(df.r.unique())
    H.load_gtfs(con)

    today = dt.datetime.now(H.NY).date()
    days, routes, plans = [], {}, {}
    for i in range(HORIZON):
        day = today + dt.timedelta(days=i)
        kind, plan = timetable_wait(con, day)
        if plan is None:                     # past the end of the timetable on disk
            print(f"[forecast] no timetable covers {day}; outlook stops at {i} days")
            break
        usual = "weekday" if day.weekday() < 5 else ("saturday" if day.weekday() == 5 else "sunday")
        n_trips = con.execute("SELECT count(*) FROM trips JOIN svc USING (f, s)").fetchone()[0]
        days.append({"date": str(day), "dow": WD[day.weekday()], "kind": kind, "trips": n_trips,
                     "note": f"buses run on a {kind.capitalize()} timetable" if kind != usual else ""})
        plans[i] = plan
    full = max((d["trips"] for d in days if d["kind"] == "weekday"), default=0)
    for d in days:
        if d["kind"] == "weekday" and not d["note"] and full and d["trips"] < 0.97 * full:
            d["note"] = "fewer buses, school is out"
    for r in sorted(known):
        grid = []
        for i, d in enumerate(days):
            grid.append([round(plans[i][(r, p)] + extra(model, r, d["kind"] != "weekday", p), 1)
                         if (r, p) in plans[i] else None for p in PERIODS])
        if any(v is not None for row in grid for v in row):
            routes[r] = grid

    report = {"generated_at": dt.datetime.now(H.NY).isoformat(timespec="minutes"),
              "data_through": df.day.max(), "train_days": int(df.day.nunique()),
              "periods": PERIODS, "days": days, "routes": routes, "backtest": bt, "rain": rain_effect(df)}
    OUT.write_text(json.dumps(report, separators=(",", ":")))
    print(json.dumps({k: report[k] for k in ("data_through", "train_days", "days", "backtest", "rain")}, indent=1))
    for r in ("M15", "Q58", "B12"):
        print(r, routes.get(r))
    print(f"{len(routes)} routes, {OUT.stat().st_size//1024} KB")


if __name__ == "__main__":
    main()
