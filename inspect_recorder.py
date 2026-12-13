#!/usr/bin/env python3
"""Inspect the recorded vehicle-position Parquet with DuckDB.

Prints, for the last hour of recorded data:
  * total rows
  * unique vehicles
  * unique routes
  * rows-per-route for the top 20 routes

Optionally scatter-plots recent positions for a single route so you can eyeball
that the points land on real NYC streets.

Examples::

    python inspect_recorder.py
    python inspect_recorder.py --hours 3
    python inspect_recorder.py --route M15 --save m15.png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb

DATA_DIR = Path(__file__).resolve().parent / "data" / "vehicle_positions"
GLOB = str(DATA_DIR / "date=*" / "*.parquet")


def _connect_with_data(con: duckdb.DuckDBPyConnection) -> bool:
    """Return True if any parquet parts exist to query."""
    matches = list(DATA_DIR.glob("date=*/*.parquet"))
    return len(matches) > 0


def summarize(con: duckdb.DuckDBPyConnection, hours: float) -> None:
    where = f"fetched_at >= now() - INTERVAL '1 hour' * {hours}"
    base = f"read_parquet('{GLOB}', hive_partitioning=true)"

    totals = con.execute(
        f"""
        SELECT
            count(*)                       AS rows,
            count(DISTINCT vehicle_id)     AS vehicles,
            count(DISTINCT route_id)       AS routes,
            CAST(min(fetched_at) AS VARCHAR) AS first_seen,
            CAST(max(fetched_at) AS VARCHAR) AS last_seen
        FROM {base}
        WHERE {where}
        """
    ).fetchone()

    rows, vehicles, routes, first_seen, last_seen = totals
    print(f"\n== Recorded vehicle positions — last {hours:g}h ==")
    print(f"  total rows      : {rows:,}")
    print(f"  unique vehicles : {vehicles:,}")
    print(f"  unique routes   : {routes:,}")
    print(f"  window (UTC)    : {first_seen}  ->  {last_seen}")

    if not rows:
        print("\n  (no rows in this window — is the recorder running?)")
        return

    print("\n  top routes by rows:")
    top = con.execute(
        f"""
        SELECT route_id, count(*) AS n, count(DISTINCT vehicle_id) AS buses
        FROM {base}
        WHERE {where} AND route_id IS NOT NULL
        GROUP BY route_id
        ORDER BY n DESC
        LIMIT 20
        """
    ).fetchall()
    print(f"    {'route':<12}{'rows':>10}{'buses':>8}")
    for route_id, n, buses in top:
        print(f"    {route_id:<12}{n:>10,}{buses:>8,}")


def sample_rows(con: duckdb.DuckDBPyConnection, hours: float, n: int = 8) -> None:
    base = f"read_parquet('{GLOB}', hive_partitioning=true)"
    print(f"\n  sample rows (most recent {n}):")
    df = con.execute(
        f"""
        SELECT CAST(fetched_at AS VARCHAR) AS fetched_at, route_id, vehicle_id,
               latitude, longitude, bearing, current_status, stop_id
        FROM {base}
        WHERE fetched_at >= now() - INTERVAL '1 hour' * {hours}
        ORDER BY fetched_at DESC
        LIMIT {n}
        """
    ).df()
    with_opts = df.to_string(index=False)
    print("\n".join("    " + line for line in with_opts.splitlines()))


def plot_route(con: duckdb.DuckDBPyConnection, route: str, hours: float,
               save: str | None) -> None:
    base = f"read_parquet('{GLOB}', hive_partitioning=true)"
    df = con.execute(
        f"""
        SELECT longitude, latitude
        FROM {base}
        WHERE route_id = ?
          AND fetched_at >= now() - INTERVAL '1 hour' * {hours}
          AND latitude IS NOT NULL AND longitude IS NOT NULL
        """,
        [route],
    ).df()

    if df.empty:
        print(f"\n  no positions for route {route!r} in the last {hours:g}h.")
        return

    try:
        import matplotlib
        if save:
            matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("\n  matplotlib not installed; skipping plot.")
        return

    fig, ax = plt.subplots(figsize=(8, 8))
    ax.scatter(df["longitude"], df["latitude"], s=6, alpha=0.5)
    ax.set_title(f"Route {route} — {len(df):,} positions, last {hours:g}h")
    ax.set_xlabel("longitude")
    ax.set_ylabel("latitude")
    ax.set_aspect("equal", adjustable="datalim")
    fig.tight_layout()

    if save:
        fig.savefig(save, dpi=120)
        print(f"\n  saved plot -> {save}")
    else:
        plt.show()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hours", type=float, default=1.0,
                        help="look-back window in hours (default: 1)")
    parser.add_argument("--route", type=str, default=None,
                        help="scatter-plot recent positions for this route_id")
    parser.add_argument("--save", type=str, default=None,
                        help="save the plot to this path instead of showing it")
    parser.add_argument("--no-sample", action="store_true",
                        help="skip printing sample rows")
    args = parser.parse_args()

    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    if not _connect_with_data(con):
        print(f"No parquet files found under {DATA_DIR}.")
        print("Run the recorder first:  python -m busawful.recorder")
        return 1

    summarize(con, args.hours)
    if not args.no_sample:
        sample_rows(con, args.hours)
    if args.route:
        plot_route(con, args.route, args.hours, args.save)
    return 0


if __name__ == "__main__":
    sys.exit(main())
