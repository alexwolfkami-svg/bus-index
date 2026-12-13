#!/usr/bin/env python3
"""
Validate Bus Index against the MTA's own published reliability numbers.

What it does
------------
Bus Index estimates, for every route, the typical wait a rider faces at the stop
(from 226M self-recorded GPS pings). This script checks those estimates against a
completely independent source: the MTA's published **Bus Customer Journey-Focused
Metrics** ("additional bus stop time", customer-weighted) on data.ny.gov.

It reports:
  * Spearman (rank) and Pearson correlations of Bus Index typical-wait vs the MTA,
  * the same for the secondary "excess wait" (bunching) lens,
  * a PARTIAL correlation controlling for each route's scheduled frequency — the
    honest test of whether the agreement is real signal or just "both datasets
    saw the same timetable".

Source dataset : MTA Bus Customer Journey-Focused Metrics (2017-2019)
                 https://data.ny.gov/d/8mkn-d32t   (Socrata id 8mkn-d32t)
                 columns: route_id, period, number_of_customers, additional_bus_stop_time

Output         : metric/out/mta_validation.json  (consumed by web/build_site.py)

Run            : python3 metric/validate_mta.py
Note           : urllib hit CERTIFICATE_VERIFY_FAILED on the author's machine, so the
                 pull goes through `curl`. Re-run any time to refresh the comparison.
"""
import json, math, subprocess, statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT  = ROOT / "metric" / "out"
ROUTE_INDEX = OUT / "route_index.json"
SOCRATA_ID  = "8mkn-d32t"
API = (f"https://data.ny.gov/resource/{SOCRATA_ID}.json"
       "?$limit=100000&$select=route_id,period,number_of_customers,additional_bus_stop_time")
SOURCE = ("MTA Bus Customer Journey-Focused Metrics 2017-2019 "
          "(data.ny.gov / 8mkn-d32t), additional_bus_stop_time customer-weighted per route")
URL = f"https://data.ny.gov/d/{SOCRATA_ID}"


def pull_mta():
    """Customer-weighted mean additional_bus_stop_time per route_id, via curl."""
    raw = subprocess.run(["curl", "-s", API], capture_output=True, text=True, check=True).stdout
    rows = json.loads(raw)
    agg = {}
    for r in rows:
        rid = (r.get("route_id") or "").strip().upper()
        try:
            a = float(r["additional_bus_stop_time"]); c = float(r.get("number_of_customers") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if not rid or c <= 0:
            continue
        g = agg.setdefault(rid, [0.0, 0.0])
        g[0] += a * c; g[1] += c
    return {k: v[0] / v[1] for k, v in agg.items() if v[1] > 0}


def pearson(a, b):
    n = len(a); ma = st.mean(a); mb = st.mean(b)
    num = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den else 0.0


def ranks(a):
    order = sorted(range(len(a)), key=lambda k: a[k]); rk = [0] * len(a)
    for i, idx in enumerate(order):
        rk[idx] = i
    return rk


def spearman(a, b):
    return pearson(ranks(a), ranks(b))


def partial(x, y, z):
    """partial corr of x,y controlling for z."""
    rxy, rxz, ryz = pearson(x, y), pearson(x, z), pearson(y, z)
    denom = math.sqrt((1 - rxz * rxz) * (1 - ryz * ryz))
    return (rxy - rxz * ryz) / denom if denom else 0.0


def main():
    mta = pull_mta()
    routes = {r["route_id"].strip().upper(): r for r in json.loads(ROUTE_INDEX.read_text())["routes"]}
    common = sorted(r for r in mta
                    if r in routes and routes[r].get("awt") is not None and routes[r].get("sched_mean_hw"))
    Y  = [mta[r] for r in common]                    # MTA additional wait
    X  = [routes[r]["awt"] for r in common]          # Bus Index typical wait
    Xe = [routes[r]["ewt"] for r in common]          # Bus Index excess wait (bunching lens)
    Zs = [routes[r]["sched_mean_hw"] for r in common]  # scheduled headway (free from GTFS)

    result = {
        "n": len(common),
        "wait_spearman":   round(spearman(X, Y), 3),
        "wait_pearson":    round(pearson(X, Y), 3),
        "excess_spearman": round(spearman(Xe, Y), 3),
        "excess_pearson":  round(pearson(Xe, Y), 3),
        # honest test: does the agreement survive controlling for scheduled frequency?
        "wait_partial_pearson":   round(partial(X, Y, Zs), 3),
        "wait_partial_spearman":  round(partial(ranks(X), ranks(Y), ranks(Zs)), 3),
        "excess_partial_pearson": round(partial(Xe, Y, Zs), 3),
        "sched_wait_pearson":     round(pearson([z / 2 for z in Zs], Y), 3),  # what GTFS alone gives
        "mta":    [round(v, 2) for v in Y],
        "wait":   [round(v, 2) for v in X],
        "excess": [round(v, 2) for v in Xe],
        "source": SOURCE,
        "url": URL,
    }
    (OUT / "mta_validation.json").write_text(json.dumps(result))
    print(f"n={result['n']}  wait: spearman {result['wait_spearman']:+}  pearson {result['wait_pearson']:+}")
    print(f"  partial (| scheduled headway): pearson {result['wait_partial_pearson']:+} "
          f"spearman {result['wait_partial_spearman']:+}")
    print(f"  GTFS-only (schedule) vs MTA:   pearson {result['sched_wait_pearson']:+}")
    print(f"  excess lens: spearman {result['excess_spearman']:+}  "
          f"partial {result['excess_partial_pearson']:+}")
    print(f"wrote {OUT / 'mta_validation.json'}")


if __name__ == "__main__":
    main()
