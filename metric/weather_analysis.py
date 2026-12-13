#!/usr/bin/env python3
"""
Does weather make your bus worse?  (an HONEST day-level analysis)

The trap
--------
My recording coverage drifted across the 120 days (see metric/fall_movers.py).
So a naive "average wait on rainy days vs dry days" could just be re-measuring
that drift if wet days happen to cluster in high- or low-coverage stretches.

The fix
-------
Work at the day level, then CONTROL THE CONFOUNDS OUT before correlating:
  1. Per weekday, take a coverage-robust daily wait = the MEDIAN across a stable
     panel of routes (routes seen on ~every weekday), so route mix can't move it.
  2. Residualize both daily-wait and daily-precip on the same controls —
     a linear time trend (kills coverage drift / seasonality), log(coverage),
     and day-of-week — then correlate the residuals. That isolates "wetter than
     normal for this point in the window" vs "slower than normal", net of drift.
Report the raw AND the controlled number. If the signal only exists raw, it's
the drift talking, and the write-up says so.

Weather: Open-Meteo historical archive (free, no key), NYC (Central Park area).
Output : model/out/weather_report.json   (cache: data/weather/nyc_daily.json)
Run    : python3 metric/weather_analysis.py   (reads 226M rows; run in background)
"""
from __future__ import annotations
import json, urllib.request
from pathlib import Path
import duckdb, numpy as np

ROOT = Path(__file__).resolve().parent.parent
GLOB = str(ROOT / "data" / "vehicle_positions" / "date=*" / "*.parquet")
OUT = ROOT / "model" / "out"; OUT.mkdir(parents=True, exist_ok=True)
WX_DIR = ROOT / "data" / "weather"; WX_DIR.mkdir(parents=True, exist_ok=True)
WX_CACHE = WX_DIR / "nyc_daily.json"
SCRATCH = "/private/tmp/claude-501/s/756555790555/scratchpad"
LAT, LON = 40.78, -73.97
START, END = "2026-08-12", "2026-12-13"
RAIN_MM = 5.0          # a "wet day" threshold (moderate rain)
MIN_RD_N = 200         # min observed headways for a route to count on a given day
PANEL_COVER = 0.90     # a route must appear on >=90% of weekdays to join the stable panel


def get_weather() -> dict:
    if WX_CACHE.exists():
        return json.loads(WX_CACHE.read_text())
    url = (f"https://archive-api.open-meteo.com/v1/archive?latitude={LAT}&longitude={LON}"
           f"&start_date={START}&end_date={END}"
           f"&daily=precipitation_sum,temperature_2m_max,temperature_2m_min,snowfall_sum,wind_speed_10m_max"
           f"&timezone=America%2FNew_York")
    with urllib.request.urlopen(url, timeout=60) as r:
        js = json.load(r)
    d = js["daily"]
    out = {d["time"][i]: {"precip": d["precipitation_sum"][i], "tmax": d["temperature_2m_max"][i],
                          "tmin": d["temperature_2m_min"][i], "snow": d["snowfall_sum"][i],
                          "wind": d["wind_speed_10m_max"][i]} for i in range(len(d["time"]))}
    WX_CACHE.write_text(json.dumps(out, indent=0))
    print(f"[wx] fetched {len(out)} days -> {WX_CACHE}")
    return out


def daily_wait_panel() -> "pd.DataFrame":
    import pandas as pd, glob, os
    con = duckdb.connect(); con.execute("PRAGMA threads=3"); con.execute("PRAGMA memory_limit='2GB'")
    con.execute("PRAGMA preserve_insertion_order=false")
    tmp = SCRATCH if Path(SCRATCH).exists() else str(OUT.parent / "_duck_tmp")
    Path(tmp).mkdir(parents=True, exist_ok=True)
    con.execute(f"PRAGMA temp_directory='{tmp}'")
    # Process ONE DAY AT A TIME: each date partition is independent for the headway
    # (lag) calc, so DuckDB only ever holds ~1 day (~1.8M rows) in memory. This keeps
    # the window-function pass tiny and avoids the whole-table OOM.
    day_dirs = sorted(glob.glob(str(ROOT / "data" / "vehicle_positions" / "date=*")))
    rows = []
    for i, dd in enumerate(day_dirs):
        svc_date = os.path.basename(dd).split("=", 1)[1]
        pq = f"{dd}/*.parquet"
        try:
            d = con.execute(f"""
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
                         (t - lag(t) OVER (PARTITION BY route_id,direction_id,stop_id ORDER BY t))/60.0 AS hw
                  FROM ev
                )
                SELECT route_id, any_value(dow) AS dow, count(*) AS n,
                       (avg(hw)/2)*(1+pow(coalesce(stddev_samp(hw),0)/nullif(avg(hw),0),2)) AS wait
                FROM g WHERE hw BETWEEN 1 AND 60 AND dow BETWEEN 1 AND 5
                GROUP BY 1 HAVING count(*) >= {MIN_RD_N}
            """).df()
        except Exception as e:
            print(f"  [skip {svc_date}] {e}"); continue
        d["svc_date"] = svc_date
        rows.append(d)
        if (i + 1) % 20 == 0: print(f"  ...{i+1}/{len(day_dirs)} days")
    con.close()
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def residualize(y, X):
    """Return residuals of y regressed on design matrix X (with intercept already in X)."""
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return y - X @ beta


def pearson(a, b): return float(np.corrcoef(a, b)[0, 1])
def spearman(a, b):
    ra = np.argsort(np.argsort(a)); rb = np.argsort(np.argsort(b))
    return pearson(ra.astype(float), rb.astype(float))


def main():
    wx = get_weather()
    df = daily_wait_panel()
    # stable panel: routes present on >=90% of the weekdays we observed
    wkdays = sorted(df["svc_date"].unique())
    n_wk = len(wkdays)
    counts = df.groupby("route_id")["svc_date"].nunique()
    panel = set(counts[counts >= PANEL_COVER * n_wk].index)
    dfp = df[df.route_id.isin(panel)].copy()
    # per-day: median route wait (robust), total coverage
    day = dfp.groupby("svc_date").agg(wait=("wait", "median"), cover=("n", "sum"),
                                      dow=("dow", "first")).reset_index()
    day["svc_date"] = day["svc_date"].astype(str)
    day = day[day.svc_date.isin(set(wx.keys()))].reset_index(drop=True)
    day["precip"] = day.svc_date.map(lambda d: wx[d]["precip"] or 0.0)
    day["tmax"]   = day.svc_date.map(lambda d: wx[d]["tmax"])
    day["tmin"]   = day.svc_date.map(lambda d: wx[d]["tmin"])
    day["didx"]   = np.arange(len(day))                       # linear time index (drift control)
    nd = len(day)

    # design matrix of controls: intercept, time trend, log coverage, day-of-week dummies
    dowd = np.zeros((nd, 4))
    for j, dv in enumerate([2, 3, 4, 5]):                     # Tue..Fri vs Mon baseline
        dowd[:, j] = (day.dow.values == dv).astype(float)
    Xc = np.column_stack([np.ones(nd), day.didx.values,
                          np.log(day.cover.values), dowd])

    wait = day.wait.values.astype(float)
    precip = day.precip.values.astype(float)
    wet = precip >= RAIN_MM

    # raw vs controlled (residualized) correlation of wait with precipitation
    r_wait = residualize(wait, Xc); r_prec = residualize(precip, Xc)
    raw_p, raw_s = pearson(wait, precip), spearman(wait, precip)
    ctl_p, ctl_s = pearson(r_wait, r_prec), spearman(r_wait, r_prec)

    # wet vs dry, controlled: compare residualized wait on wet vs dry days
    rw_wet, rw_dry = r_wait[wet], r_wait[~wet]
    delta_raw = float(wait[wet].mean() - wait[~wet].mean())
    delta_ctl = float(rw_wet.mean() - rw_dry.mean())

    # temperature (cold-day) check, controlled
    r_tmin = residualize(day.tmin.values.astype(float), Xc)
    cold_p = pearson(r_wait, r_tmin)   # negative => colder (lower tmin) -> longer wait

    report = {
        "question": "Do NYC bus riders wait longer in bad weather?",
        "window": f"{START}..{END} (weekdays only)",
        "weather_source": "Open-Meteo historical archive, NYC (Central Park area)",
        "panel_routes": len(panel), "weekdays": nd,
        "wet_day_threshold_mm": RAIN_MM, "wet_days": int(wet.sum()), "dry_days": int((~wet).sum()),
        "daily_wait_vs_precip": {
            "raw_pearson": round(raw_p, 3), "raw_spearman": round(raw_s, 3),
            "controlled_pearson": round(ctl_p, 3), "controlled_spearman": round(ctl_s, 3),
            "controls": "linear time trend (removes coverage drift/seasonality), log(daily coverage), day-of-week",
        },
        "wet_vs_dry_min": {"raw_delta": round(delta_raw, 2), "controlled_delta": round(delta_ctl, 2)},
        "cold_day_controlled_pearson_wait_vs_tmin": round(cold_p, 3),
        "median_daily_wait_min": round(float(np.median(wait)), 2),
    }
    sig = abs(ctl_p) >= 0.20 and (ctl_p * raw_p > 0)
    report["verdict"] = (
        f"After removing coverage drift, wetter-than-normal days are associated with "
        f"{'LONGER' if ctl_p>0 else 'shorter'} waits (controlled r={ctl_p:+.2f}); "
        f"≈{delta_ctl:+.2f} min on wet days vs dry, net of drift. "
        + ("A real, if modest, weather effect." if sig else
           "The effect is weak/near-zero once drift is controlled — honest null: at the daily citywide level I can't cleanly show weather moving the wait.")
    )
    (OUT / "weather_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
