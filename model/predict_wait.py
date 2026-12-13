#!/usr/bin/env python3
"""
Layer 3 — an HONEST expected-wait predictor.

Goal
----
Predict the typical wait a rider faces — mean wait (H/2)(1+CV^2) — for a
route x direction x stop x hour x weekday/weekend cell, from STRUCTURAL features
that are knowable without having watched that cell: the scheduled headway, the
route type and borough, how many stops the route has, how far along the route the
stop sits, the hour, and weekday vs weekend.

Why structural-only features
----------------------------
If the model were allowed to use the cell's own observed bunching or mean, it would
just be copying the answer. By restricting to features you could know from the
schedule and the map alone, the question becomes a real one: *can structure predict
which stops and times will be unreliable?* That is a forecast — it applies to next
week, or to a stop with thin data — not a lookup.

The two rules that keep it honest
---------------------------------
1. BASELINES IT MUST BEAT. "Assume the schedule is kept" (wait = sched_headway/2)
   and "always guess the overall average". If the model can't beat these on data it
   never trained on, it adds nothing — and the report says so.
2. A TRUE HOLDOUT. We hold out WHOLE ROUTES (GroupKFold on route_id): the model is
   scored only on routes absent from its training. Generalising to an unseen route
   is the hard test; a train/test split that shared routes would leak.

Coverage note: we deliberately do NOT do a train-early / test-late backtest here,
because recording coverage drifts across the 120 days (see metric/fall_movers.py)
and would bias it. The unseen-route holdout is the trustworthy skill number. True
forward validation = let the recorder keep running and score these predictions
against future data (a shadow test); this script saves predictions for that.

Output: model/out/predictor_report.json  +  model/out/predictor.joblib
Run   : python3 model/predict_wait.py     (reads 226M rows; ~1-2 min + training)
"""
from __future__ import annotations
import json, re
from pathlib import Path
import duckdb, numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.model_selection import GroupKFold
from sklearn.inspection import permutation_importance
import joblib

ROOT = Path(__file__).resolve().parent.parent
GLOB = str(ROOT / "data" / "vehicle_positions" / "date=*" / "*.parquet")
GTFS = str(ROOT / "data" / "gtfs")
OUT = Path(__file__).resolve().parent / "out"; OUT.mkdir(exist_ok=True)
SCRATCH = "/private/tmp/claude-501/s/756555790555/scratchpad"
MIN_N = 20            # a cell needs this many observed headways to be a trustworthy target
WAIT_CAP = 60.0       # cap target wait (min) so a few pathological cells don't dominate MAE

PERIOD_CASE = """
  CASE WHEN h>=6 AND h<10 THEN 'AM peak' WHEN h>=10 AND h<16 THEN 'Midday'
       WHEN h>=16 AND h<20 THEN 'PM peak' WHEN h>=20 THEN 'Evening' ELSE 'Night' END
"""


def route_type(rid: str) -> str:
    r = rid.upper()
    if "+" in r:                                   return "SBS"
    if re.match(r"^(X|BM|QM|BXM|SIM)", r):          return "express"
    return "local"


def borough(rid: str) -> str:
    r = rid.upper()
    if r.startswith("SIM"): return "SI-express"
    if r.startswith("BXM"): return "BX-express"
    if r.startswith("BM"):  return "BK-express"
    if r.startswith("QM"):  return "Q-express"
    if r.startswith("BX"):  return "Bronx"
    if r.startswith("X"):   return "M-express"
    if r.startswith("M"):   return "Manhattan"
    if r.startswith("B"):   return "Brooklyn"
    if r.startswith("Q"):   return "Queens"
    if r.startswith("S"):   return "StatenIsland"
    return "other"


def build_frame() -> pd.DataFrame:
    con = duckdb.connect(); con.execute("SET TimeZone='UTC'")
    con.execute("PRAGMA threads=6"); con.execute("PRAGMA memory_limit='4GB'")
    if Path(SCRATCH).exists():
        con.execute(f"PRAGMA temp_directory='{SCRATCH}'")
    base = f"read_parquet('{GLOB}', hive_partitioning=true, union_by_name=true)"
    g_trips = f"read_csv_auto('{GTFS}/*/trips.txt', union_by_name=true, all_varchar=true)"
    g_st = f"read_csv_auto('{GTFS}/*/stop_times.txt', union_by_name=true, all_varchar=true)"
    g_cal = f"read_csv_auto('{GTFS}/*/calendar.txt', union_by_name=true, all_varchar=true)"

    print("[1/4] observed wait per route/dir/stop/hour/weekend (reads 226M rows)...")
    con.execute(f"""
        CREATE TEMP TABLE obs AS
        WITH pings AS (
            SELECT route_id, direction_id, stop_id,
                   coalesce(trip_id, vehicle_id) AS run_id,
                   coalesce(start_date, strftime(fetched_at,'%Y%m%d')) AS svc_date,
                   coalesce(vehicle_timestamp, epoch(fetched_at)) AS ts
            FROM {base} WHERE route_id IS NOT NULL AND stop_id IS NOT NULL
        ),
        events AS (SELECT route_id,direction_id,stop_id,svc_date,run_id,min(ts) AS t
                   FROM pings GROUP BY 1,2,3,4,5),
        gaps AS (
            SELECT trim(route_id) AS route_id,
                   TRY_CAST(direction_id AS INT) AS direction_id,
                   trim(stop_id) AS stop_id,
                   extract('hour'   FROM timezone('America/New_York', to_timestamp(t))) AS hour,
                   extract('isodow' FROM timezone('America/New_York', to_timestamp(t))) AS dow,
                   (t - lag(t) OVER (PARTITION BY route_id,direction_id,stop_id,svc_date ORDER BY t))/60.0 AS hw
            FROM events)
        SELECT route_id, direction_id, stop_id, hour, dow,
               count(*) AS n, avg(hw) AS mean_hw,
               coalesce(stddev_samp(hw),0)/nullif(avg(hw),0) AS cv
        FROM gaps WHERE hw BETWEEN 1 AND 60
        GROUP BY 1,2,3,4,5 HAVING count(*) >= {MIN_N}
    """)

    print("[2/4] scheduled headway per route/dir/stop/hour (weekday schedule)...")
    con.execute(f"""
        CREATE TEMP TABLE wk_trips AS
        SELECT trim(trip_id) AS trip_id, trim(route_id) AS route_id,
               TRY_CAST(trim(direction_id) AS INT) AS direction_id
        FROM {g_trips}
        WHERE trim(service_id) IN (SELECT trim(service_id) FROM {g_cal} WHERE trim(monday)='1')
    """)
    con.execute(f"""
        CREATE TEMP TABLE sched AS
        WITH arr AS (
          SELECT t.route_id, t.direction_id, trim(s.stop_id) AS stop_id,
                 TRY_CAST(trim(s.stop_sequence) AS INT) AS seq,
                 ( CAST(split_part(trim(s.arrival_time),':',1) AS INT)*3600
                 + CAST(split_part(trim(s.arrival_time),':',2) AS INT)*60
                 + CAST(split_part(trim(s.arrival_time),':',3) AS INT) ) AS sec
          FROM {g_st} s JOIN wk_trips t ON trim(s.trip_id)=t.trip_id
        ),
        hw AS (
          SELECT route_id, direction_id, stop_id, seq, ((sec/3600)%24) AS hour,
                 (sec - lag(sec) OVER (PARTITION BY route_id,direction_id,stop_id ORDER BY sec))/60.0 AS shw
          FROM arr)
        SELECT route_id, direction_id, stop_id, hour,
               any_value(seq) AS seq, avg(shw) AS sched_hw
        FROM hw WHERE shw BETWEEN 1 AND 90 GROUP BY 1,2,3,4
    """)
    # route structure: #stops and max sequence per route/dir (for normalised position)
    con.execute("""
        CREATE TEMP TABLE rstruct AS
        SELECT route_id, direction_id, max(seq) AS max_seq, count(DISTINCT stop_id) AS n_stops
        FROM sched GROUP BY 1,2
    """)

    print("[3/4] joining features...")
    df = con.execute("""
        SELECT o.route_id, o.direction_id, o.hour, o.dow, o.n, o.mean_hw, o.cv,
               s.sched_hw, s.seq, r.max_seq, r.n_stops
        FROM obs o
        JOIN sched s ON o.route_id=s.route_id AND o.direction_id=s.direction_id
                     AND o.stop_id=s.stop_id AND o.hour=s.hour
        JOIN rstruct r ON o.route_id=r.route_id AND o.direction_id=r.direction_id
    """).df()
    con.close()
    return df


def main():
    df = build_frame()
    print(f"    cells with schedule+observed: {len(df):,}")
    # target: observed typical wait, capped
    df["target"] = np.minimum((df.mean_hw/2.0)*(1.0+df.cv**2), WAIT_CAP)
    df["norm_seq"] = (df["seq"] / df["max_seq"].replace(0, np.nan)).clip(0, 1).fillna(0.5)
    df["route_type"] = df.route_id.map(route_type).astype("category")
    df["borough"] = df.route_id.map(borough).astype("category")
    _DOW = {1:"Mon",2:"Tue",3:"Wed",4:"Thu",5:"Fri",6:"Sat",7:"Sun"}
    df["dow"] = df.dow.map(_DOW).astype("category")

    feats_num = ["sched_hw", "hour", "n_stops", "norm_seq"]
    feats_cat = ["route_type", "borough", "dow"]
    X = df[feats_num + feats_cat].copy()
    y = df["target"].to_numpy()
    w = np.sqrt(df["n"].to_numpy())          # trust well-observed cells more
    groups = df["route_id"].to_numpy()
    sched_wait = (df["sched_hw"]/2.0).to_numpy()   # baseline 1: assume schedule kept

    gkf = GroupKFold(n_splits=5)
    oof = np.full(len(df), np.nan)
    for tr, te in gkf.split(X, y, groups):
        m = HistGradientBoostingRegressor(
            max_depth=6, learning_rate=0.06, max_iter=600, l2_regularization=1.0,
            categorical_features=feats_cat, random_state=0)
        m.fit(X.iloc[tr], y[tr], sample_weight=w[tr])
        oof[te] = m.predict(X.iloc[te])

    def mae(p):  return float(np.average(np.abs(p - y), weights=w))
    def r2(p):
        ybar = np.average(y, weights=w)
        ss_res = np.average((y-p)**2, weights=w); ss_tot = np.average((y-ybar)**2, weights=w)
        return float(1 - ss_res/ss_tot)

    base_sched = mae(sched_wait)
    base_mean  = mae(np.full_like(y, np.average(y, weights=w)))
    model_mae  = mae(oof)
    report = {
        "n_cells": int(len(df)), "n_routes": int(df.route_id.nunique()),
        "target": "typical rider wait (min), (H/2)(1+CV^2), capped at 60",
        "validation": "GroupKFold by route_id (whole routes held out)",
        "features": feats_num + feats_cat,
        "mae_min": {"model": round(model_mae,2),
                    "baseline_schedule_kept": round(base_sched,2),
                    "baseline_global_mean": round(base_mean,2)},
        "r2_vs_mean_model": round(r2(oof),3),
        "improvement_vs_schedule_pct": round(100*(base_sched-model_mae)/base_sched,1),
        "improvement_vs_mean_pct": round(100*(base_mean-model_mae)/base_mean,1),
        "beats_both_baselines": bool(model_mae < base_sched and model_mae < base_mean),
    }

    # feature importance on a final full-data fit (held-out-route scores above stand)
    final = HistGradientBoostingRegressor(
        max_depth=6, learning_rate=0.06, max_iter=600, l2_regularization=1.0,
        categorical_features=feats_cat, random_state=0).fit(X, y, sample_weight=w)
    joblib.dump({"model": final, "feats_num": feats_num, "feats_cat": feats_cat}, OUT/"predictor.joblib")
    try:
        pi = permutation_importance(final, X, y, sample_weight=w, n_repeats=4,
                                    random_state=0, scoring="neg_mean_absolute_error")
        report["feature_importance"] = {f: round(float(v),3)
            for f, v in sorted(zip(X.columns, pi.importances_mean), key=lambda t:-t[1])}
    except Exception as e:
        report["feature_importance_error"] = str(e)

    # ---- partial dependence: not just WHICH features matter, but HOW they bend the wait ----
    # Friedman PDP: for each grid value of a feature, set that column across a background
    # sample and average the model's prediction. Shows the shape the model actually learned.
    try:
        rng = np.random.RandomState(0)
        bg = X.iloc[rng.choice(len(X), size=min(6000, len(X)), replace=False)].copy()

        def pdp_num(col, grid):
            ys = []
            for v in grid:
                Xc = bg.copy(); Xc[col] = float(v)
                ys.append(round(float(final.predict(Xc).mean()), 3))
            return [round(float(g), 3) for g in grid], ys

        def pdp_cat(col, order=None):
            cats = list(X[col].cat.categories)
            if order:  # keep only present, in requested order
                cats = [c for c in order if c in cats] + [c for c in cats if c not in order]
            ys = []
            for v in cats:
                Xc = bg.copy()
                Xc[col] = pd.Categorical([v] * len(Xc), categories=X[col].cat.categories)
                ys.append(round(float(final.predict(Xc).mean()), 3))
            return cats, ys

        def qgrid(col, n=11, lo=0.03, hi=0.97):
            vals = np.unique(np.quantile(X[col].to_numpy(), np.linspace(lo, hi, n)))
            return vals

        pd_out = {"baseline": round(float(np.average(y, weights=w)), 3), "num": {}, "cat": {}}
        hx, hy = pdp_num("hour", list(range(0, 24)));          pd_out["num"]["hour"] = {"x": hx, "y": hy}
        sx, sy = pdp_num("sched_hw", qgrid("sched_hw"));       pd_out["num"]["sched_hw"] = {"x": sx, "y": sy}
        nx, ny = pdp_num("n_stops", qgrid("n_stops"));         pd_out["num"]["n_stops"] = {"x": nx, "y": ny}
        qx, qy = pdp_num("norm_seq", np.linspace(0, 1, 11));   pd_out["num"]["norm_seq"] = {"x": qx, "y": qy}
        cx, cy = pdp_cat("route_type");                        pd_out["cat"]["route_type"] = {"x": cx, "y": cy}
        bx, by = pdp_cat("borough");                           pd_out["cat"]["borough"] = {"x": bx, "y": by}
        dx, dy = pdp_cat("dow", order=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"])
        pd_out["cat"]["dow"] = {"x": dx, "y": dy}
        report["partial_dependence"] = pd_out
    except Exception as e:
        report["partial_dependence_error"] = str(e)

    (OUT/"predictor_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    verdict = ("BEATS both baselines — real structural skill."
               if report["beats_both_baselines"] else
               "does NOT beat both baselines — honest null result.")
    print(f"\nVERDICT: the model {verdict}")


if __name__ == "__main__":
    main()
