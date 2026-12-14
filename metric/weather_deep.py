#!/usr/bin/env python3
"""
Where does weather ACTUALLY bite? — an honest, coverage-controlled signal hunt.

The citywide-daily analysis (metric/weather_analysis.py) found a near-null: rain
moves the median wait only ~+0.26 min once coverage drift is controlled. Before
we build a forecast, we look harder — maybe the signal hides in a sub-population:

  * precipitation dose-response (light vs heavy rain)
  * snow days (reported with n, honestly — the window has very few)
  * wind, and cold (tmin)
  * ROUTE TYPE: express (bridge/highway) vs local vs Select Bus Service
  * BOROUGH
  * TIME OF DAY: PM rush vs midday

Every test uses the SAME honest machinery as the citywide one: build a daily
series from a stable route panel (routes seen ~every weekday, so route mix can't
move it), then residualize both the wait and the weather variable on controls
(linear time trend, log coverage, day-of-week) before correlating. We report the
effect size, the n, and a plain verdict for each — including the nulls.

Reads : data/panel/daily_route_tod.parquet  (build with metric/daily_panel.py)
        data/weather/nyc_daily.json          (Open-Meteo historical cache)
Out   : model/out/weather_deep.json
Run   : .venv/bin/python metric/weather_deep.py
"""
from __future__ import annotations
import json, re, urllib.request
from pathlib import Path
import numpy as np, pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PANEL = ROOT / "data" / "panel" / "daily_route_tod.parquet"
WX_CACHE = ROOT / "data" / "weather" / "nyc_daily.json"
OUT = ROOT / "model" / "out" / "weather_deep.json"
LAT, LON = 40.78, -73.97
START, END = "2026-08-12", "2026-12-13"
RAIN_MM = 5.0
PANEL_COVER = 0.90
MIN_RD_N = 200          # min all-day headways for a route to count on a day


# ---- route classification (mirrors the site's busClass + SBS/express rules) ----
def borough(rid: str) -> str:
    r = rid.upper()
    if r.startswith("S") and not r.startswith("SIM"): return "SI"
    if r.startswith("SIM"): return "SI"
    if r.startswith("BX"): return "BX"
    if r.startswith("B"):  return "BK"
    if r.startswith("Q"):  return "QN"
    if r.startswith("M") or r.startswith("X"): return "MN"
    return "??"

def route_type(rid: str) -> str:
    r = rid.upper()
    if re.match(r"^(SIM|BM|QM|BXM|X)\d", r): return "express"
    if r.endswith("+"): return "sbs"
    return "local"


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
    out = {d["time"][i]: {"precip": d["precipitation_sum"][i] or 0.0, "tmax": d["temperature_2m_max"][i],
                          "tmin": d["temperature_2m_min"][i], "snow": d["snowfall_sum"][i] or 0.0,
                          "wind": d["wind_speed_10m_max"][i]} for i in range(len(d["time"]))}
    WX_CACHE.parent.mkdir(parents=True, exist_ok=True)
    WX_CACHE.write_text(json.dumps(out, indent=0))
    return out


def residualize(y, X):
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return y - X @ beta

def pearson(a, b):
    if len(a) < 4 or np.std(a) == 0 or np.std(b) == 0: return float("nan")
    return float(np.corrcoef(a, b)[0, 1])

def spearman(a, b):
    if len(a) < 4: return float("nan")
    ra = np.argsort(np.argsort(a)); rb = np.argsort(np.argsort(b))
    return pearson(ra.astype(float), rb.astype(float))


def daily_series(df_sub: pd.DataFrame, wx: dict) -> pd.DataFrame:
    """df_sub: panel rows (one tod) for a route subset -> per-day median wait + coverage + weather."""
    day = (df_sub.groupby("svc_date")
           .agg(wait=("wait", "median"), cover=("n", "sum"), dow=("dow", "first"))
           .reset_index())
    day["svc_date"] = day["svc_date"].astype(str)
    day = day[day.svc_date.isin(wx.keys())].reset_index(drop=True)
    for k in ("precip", "tmin", "tmax", "snow", "wind"):
        day[k] = day.svc_date.map(lambda d: wx[d][k])
    day["didx"] = np.arange(len(day))
    return day


def controls(day: pd.DataFrame):
    nd = len(day)
    dowd = np.zeros((nd, 4))
    for j, dv in enumerate([2, 3, 4, 5]):
        dowd[:, j] = (day.dow.values == dv).astype(float)
    cover = np.log(np.clip(day.cover.values, 1, None))
    return np.column_stack([np.ones(nd), day.didx.values, cover, dowd])


def test_weather(day: pd.DataFrame, var: str, wet_hi: float | None = None, label: str = ""):
    """Controlled correlation of residualized wait vs residualized `var`, + hi/lo delta."""
    if len(day) < 8:
        return {"label": label, "n_days": len(day), "note": "too few days"}
    Xc = controls(day)
    y = day.wait.values.astype(float)
    v = day[var].values.astype(float)
    ry, rv = residualize(y, Xc), residualize(v, Xc)
    out = {"label": label, "n_days": int(len(day)),
           "raw_pearson": round(pearson(y, v), 3),
           "controlled_pearson": round(pearson(ry, rv), 3),
           "controlled_spearman": round(spearman(ry, rv), 3)}
    if wet_hi is not None:
        hi = v >= wet_hi
        if hi.sum() >= 2 and (~hi).sum() >= 2:
            out["hi_days"] = int(hi.sum()); out["lo_days"] = int((~hi).sum())
            out["raw_delta_min"] = round(float(y[hi].mean() - y[~hi].mean()), 2)
            out["controlled_delta_min"] = round(float(ry[hi].mean() - ry[~hi].mean()), 2)
    return out


def main():
    if not PANEL.exists():
        raise SystemExit(f"missing {PANEL} — run metric/daily_panel.py first")
    wx = get_weather()
    pan = pd.read_parquet(PANEL)
    pan = pan[pan.dow.between(1, 5)]                      # weekdays
    allday = pan[pan.tod == "all"].copy()

    # stable panel: routes present on >=90% of observed weekdays (all-day, enough obs)
    strong = allday[allday.n >= MIN_RD_N]
    wkn = strong.svc_date.nunique()
    seen = strong.groupby("route_id").svc_date.nunique()
    panel_routes = set(seen[seen >= PANEL_COVER * wkn].index)
    P = strong[strong.route_id.isin(panel_routes)].copy()
    P["rtype"] = P.route_id.map(route_type)
    P["boro"] = P.route_id.map(borough)

    report = {
        "question": "Where does weather actually move NYC bus waits?",
        "window": f"{START}..{END} (weekdays)", "weather_source": "Open-Meteo historical archive",
        "panel_routes": len(panel_routes), "weekdays": int(wkn),
        "controls": "linear time trend, log(daily coverage), day-of-week",
        "method": "residualize daily median wait AND the weather variable on controls, then correlate",
        "tests": {},
    }

    base = daily_series(P, wx)
    report["wet_days_ge5mm"] = int((base.precip.values >= RAIN_MM).sum())
    report["snow_days"] = int((base.snow.values > 0).sum())

    # --- citywide weather battery ---
    T = report["tests"]
    T["precip_citywide"] = test_weather(base, "precip", RAIN_MM, "Rain vs wait, citywide")
    T["heavy_rain_citywide"] = test_weather(base, "precip", 15.0, "Heavy rain (>=15mm) vs wait")
    T["wind_citywide"] = test_weather(base, "wind", float(np.percentile(base.wind, 80)), "Wind vs wait")
    T["cold_citywide"] = test_weather(base, "tmin", None, "Cold (tmin) vs wait")
    snow_hi = 0.1 if (base.snow.values > 0).any() else None
    T["snow_citywide"] = test_weather(base, "snow", snow_hi, "Snow vs wait (watch n)")

    # --- route type: does rain hit bridge/highway express routes harder? ---
    for rt in ("express", "local", "sbs"):
        sub = P[P.rtype == rt]
        if sub.route_id.nunique() >= 5:
            T[f"precip_{rt}"] = test_weather(daily_series(sub, wx), "precip", RAIN_MM,
                                             f"Rain vs wait — {rt} routes ({sub.route_id.nunique()})")

    # --- borough ---
    for b in ("MN", "BK", "BX", "QN", "SI"):
        sub = P[P.boro == b]
        if sub.route_id.nunique() >= 5:
            T[f"precip_boro_{b}"] = test_weather(daily_series(sub, wx), "precip", RAIN_MM,
                                                 f"Rain vs wait — {b} ({sub.route_id.nunique()} routes)")

    # --- time of day: PM rush vs midday (needs the tod rows, same panel routes) ---
    for tod, name in (("pm", "PM rush"), ("mid", "midday"), ("am", "AM rush")):
        sub = pan[(pan.tod == tod) & (pan.route_id.isin(panel_routes)) & (pan.n >= 40)]
        if len(sub) >= 8:
            T[f"precip_tod_{tod}"] = test_weather(daily_series(sub, wx), "precip", RAIN_MM,
                                                  f"Rain vs wait — {name}")

    # --- overall honest verdict: strongest controlled effect found ---
    cand = [(k, v) for k, v in T.items()
            if isinstance(v, dict) and isinstance(v.get("controlled_pearson"), float)
            and not np.isnan(v["controlled_pearson"])]
    cand.sort(key=lambda kv: abs(kv[1]["controlled_pearson"]), reverse=True)
    if cand:
        bk, bv = cand[0]
        strong_enough = abs(bv["controlled_pearson"]) >= 0.25
        report["strongest_effect"] = {"test": bk, **bv}
        report["verdict"] = (
            f"Strongest controlled signal: {bv['label']} (r={bv['controlled_pearson']:+.2f}"
            + (f", {bv.get('controlled_delta_min'):+.2f} min hi-vs-lo" if bv.get('controlled_delta_min') is not None else "")
            + "). "
            + ("A real, usable sub-signal to feature in the forecast — honestly, as a modest factor."
               if strong_enough else
               "Even looking this hard, weather stays a weak factor once coverage drift is controlled. "
               "The forecast should lean on day-of-week and recent trend, with weather shown as the minor input it is."))
    OUT.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
