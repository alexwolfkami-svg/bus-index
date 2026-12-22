#!/usr/bin/env python3
"""Build simplified route-line geometry for the map (the 'network' look).

Reads the static GTFS shapes.txt + trips.txt + routes.txt (already downloaded to
data/gtfs/), picks the most-used shape per route+direction, decimates it to keep
the payload small, and tags each route with its official GTFS colour.

Output: metric/out/route_shapes.json  = { route_id: {"c": "#hex", "lines": [ [[lat,lon],...], ... ]} }
Only routes that appear in route_index.json (scored) are included.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
GTFS = str(ROOT / "data" / "gtfs")
OUT = Path(__file__).resolve().parent / "out"
INDEX = OUT / "route_index.json"

MIN_SEG_M = 90      # drop points closer than this along the line
DP_KEEP_DEC = 5     # coord rounding


def decimate(points: list[tuple[int, float, float]]) -> list[list[float]]:
    """Keep the first/last point and thin intermediate points by min spacing."""
    out: list[list[float]] = []
    last: tuple[float, float] | None = None
    for _seq, lat, lon in points:
        if last is None:
            out.append([round(lat, DP_KEEP_DEC), round(lon, DP_KEEP_DEC)])
            last = (lat, lon)
            continue
        dy = (lat - last[0]) * 111_000
        dx = (lon - last[1]) * 111_000 * math.cos(math.radians(lat))
        if (dx * dx + dy * dy) ** 0.5 >= MIN_SEG_M:
            out.append([round(lat, DP_KEEP_DEC), round(lon, DP_KEEP_DEC)])
            last = (lat, lon)
    if points:
        tail = [round(points[-1][1], DP_KEEP_DEC), round(points[-1][2], DP_KEEP_DEC)]
        if not out or out[-1] != tail:
            out.append(tail)
    return out


def main() -> None:
    con = duckdb.connect()
    con.execute("PRAGMA threads=4")
    trips = f"read_csv_auto('{GTFS}/*/trips.txt', union_by_name=true, all_varchar=true)"
    shapes = f"read_csv_auto('{GTFS}/*/shapes.txt', union_by_name=true, all_varchar=true)"
    routes = f"read_csv_auto('{GTFS}/*/routes.txt', union_by_name=true, all_varchar=true)"

    # representative shape per route+direction = the one used by the most trips
    rep = con.execute(f"""
        SELECT route_id, dir, shape_id FROM (
            SELECT trim(route_id) AS route_id,
                   TRY_CAST(trim(direction_id) AS INT) AS dir,
                   trim(shape_id) AS shape_id, count(*) AS c
            FROM {trips} WHERE trim(shape_id) <> '' GROUP BY 1,2,3
        ) QUALIFY row_number() OVER (PARTITION BY route_id,dir ORDER BY c DESC)=1
        ORDER BY route_id, dir   -- the live map relies on direction 0 coming first
    """).fetchall()

    colors = dict(con.execute(f"""
        SELECT trim(route_id), any_value(trim(route_color)) FROM {routes}
        WHERE trim(route_color) <> '' GROUP BY trim(route_id)
    """).fetchall())

    # only keep shapes we actually need
    needed = {s for _r, _d, s in rep}
    pts = con.execute(f"""
        SELECT trim(shape_id) AS shape_id,
               TRY_CAST(trim(shape_pt_sequence) AS INT) AS seq,
               TRY_CAST(trim(shape_pt_lat) AS DOUBLE) AS lat,
               TRY_CAST(trim(shape_pt_lon) AS DOUBLE) AS lon
        FROM {shapes}
    """).fetchall()

    shape_pts: dict[str, list] = defaultdict(list)
    for sid, seq, lat, lon in pts:
        if sid in needed and lat is not None and lon is not None and seq is not None:
            shape_pts[sid].append((seq, lat, lon))
    for sid in shape_pts:
        shape_pts[sid].sort()

    scored = {r["route_id"] for r in json.loads(INDEX.read_text())["routes"]}

    out: dict[str, dict] = {}
    for route_id, _dir, shape_id in rep:
        if route_id not in scored:
            continue
        poly = decimate(shape_pts.get(shape_id, []))
        if len(poly) >= 2:
            entry = out.setdefault(route_id, {"c": "#" + colors.get(route_id, "5b9dff"), "lines": []})
            entry["lines"].append(poly)

    dest = OUT / "route_shapes.json"
    dest.write_text(json.dumps(out, separators=(",", ":")))
    npoly = sum(len(v["lines"]) for v in out.values())
    npts = sum(len(p) for v in out.values() for p in v["lines"])
    print(f"wrote {dest}  ({dest.stat().st_size//1024} KB)")
    print(f"  {len(out)} routes, {npoly} polylines, {npts} points")


if __name__ == "__main__":
    main()
