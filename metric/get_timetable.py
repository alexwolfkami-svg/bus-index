#!/usr/bin/env python3
"""
Fetch the MTA's bus timetables when a new version is out.

The MTA replaces its GTFS files a few times a year. Each file's ETag is its MD5, so a check costs
six tiny requests and nothing is downloaded unless it changed. A new version is unpacked BESIDE the
old one, as data/gtfs/<borough>@<start>-<id>/, because past days must still be compared with the
timetable that ran then. metric/headways.py picks the right one for each date.

Run: .venv/bin/python metric/get_timetable.py
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import os
import shutil
import ssl
import sys
import urllib.request
import zipfile
from pathlib import Path

import certifi

GTFS = Path(os.environ.get("BUSINDEX_GTFS", Path(__file__).resolve().parent.parent / "data" / "gtfs"))
BASE = os.environ.get("BUSINDEX_GTFS_URL", "https://rrgtfsfeeds.s3.amazonaws.com")
FEEDS = {"bronx": "bx", "brooklyn": "b", "manhattan": "m", "queens": "q", "staten_island": "si", "busco": "busco"}
NEED = ["calendar.txt", "calendar_dates.txt", "routes.txt", "shapes.txt", "stop_times.txt", "stops.txt", "trips.txt"]
ALSO = ["agency.txt", "feed_info.txt"]
TLS = ssl.create_default_context(cafile=certifi.where())   # this Python ships without root certificates


def span(z: zipfile.ZipFile) -> tuple[str, str]:
    rows = lambda f: csv.DictReader(io.TextIOWrapper(z.open(f), "utf-8-sig"))
    days = [d for r in rows("calendar.txt") for d in (r["start_date"].strip(), r["end_date"].strip())]
    days += [r["date"].strip() for r in rows("calendar_dates.txt") if r["exception_type"].strip() == "1"]
    return min(days), max(days)


def check(boro: str, code: str) -> str:
    url = f"{BASE}/gtfs_{code}.zip"
    with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30, context=TLS) as r:
        etag = r.headers.get("ETag", "").strip('"')
    if etag in {hashlib.md5(p.read_bytes()).hexdigest() for p in [*GTFS.glob(f"{boro}.zip"), *GTFS.glob(f"{boro}@*.zip")]}:
        return "no change"
    with urllib.request.urlopen(url, timeout=300, context=TLS) as r:
        body = r.read()
    md5 = hashlib.md5(body).hexdigest()
    if "-" not in etag and md5 != etag:
        raise ValueError("download is incomplete")
    z = zipfile.ZipFile(io.BytesIO(body))
    missing = set(NEED) - set(z.namelist())
    if missing:
        raise ValueError(f"missing {sorted(missing)}")
    start, end = span(z)
    if end < dt.date.today().strftime("%Y%m%d"):
        raise ValueError(f"already expired ({end})")
    name = f"{boro}@{start}-{md5[:6]}"
    tmp = GTFS.parent / ".gtfs_unpacking"        # outside data/gtfs, so a half-finished unpack is never read
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for f in [*NEED, *(f for f in ALSO if f in z.namelist())]:
        with z.open(f) as src, open(tmp / f, "wb") as dst:
            shutil.copyfileobj(src, dst)
    tmp.rename(GTFS / name)
    (GTFS / f"{name}.zip").write_bytes(body)
    return f"NEW timetable, {start} to {end}"


def main() -> int:
    bad = 0
    for boro, code in FEEDS.items():
        try:
            print(f"[timetable] {boro}: {check(boro, code)}", flush=True)
        except Exception as e:                   # one bad file shouldn't stop the others
            bad += 1
            print(f"[timetable] {boro}: FAILED, {type(e).__name__}: {e}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
