"""FastAPI backend for the Bus Index.

Endpoints:
  GET /api/index       -> the precomputed reliability index (JSON on disk)
  GET /api/live        -> current bus positions, proxied from MTA Bus Time
                          (the API key stays server-side; cached ~15s)
  GET /api/health      -> liveness + whether the index file exists
  /                     -> the static web UI (web/index.html)

Run:  python -m busawful.webapp
"""

from __future__ import annotations

import logging
import threading
import time

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import config, feeds
from ..parse import parse_alerts, parse_trip_updates, parse_vehicle_positions

logger = logging.getLogger("busawful.webapp")

ROOT = config._PROJECT_ROOT
INDEX_JSON = ROOT / "metric" / "out" / "route_index.json"
WEB_DIR = ROOT / "web"

LIVE_CACHE_SECONDS = 15
ARRIVALS_CACHE_SECONDS = 20
ALERTS_CACHE_SECONDS = 60

app = FastAPI(title="Bus Index API", version="0.2.0")

_live_lock = threading.Lock()
_live_cache: dict = {"ts": 0.0, "buses": []}
_arr_lock = threading.Lock()
_arr_cache: dict = {"ts": 0.0, "by_stop": {}, "by_trip": {}}
_alert_lock = threading.Lock()
_alert_cache: dict = {"ts": 0.0, "alerts": None}
_settings = None
_stop_names: dict | None = None


def _get_stop_names() -> dict:
    """stop_id -> stop name, loaded once from the computed index."""
    global _stop_names
    if _stop_names is None:
        _stop_names = {}
        if INDEX_JSON.exists():
            import json
            data = json.loads(INDEX_JSON.read_text())
            for s in data.get("stops_geo", []):
                if s.get("name"):
                    _stop_names[s["stop_id"]] = s["name"]
    return _stop_names


def _refresh_trip_updates(now: float):
    """Fetch TripUpdates once and group by stop and by trip. Returns (by_stop, by_trip)."""
    with _arr_lock:
        fresh = _arr_cache["by_stop"] and now - _arr_cache["ts"] < ARRIVALS_CACHE_SECONDS
        if fresh:
            return _arr_cache["by_stop"], _arr_cache["by_trip"]
    s = _get_settings()
    payload = feeds.fetch_feed(
        s.trip_updates_url, s.api_key,
        timeout=s.http_timeout_seconds, retries=2,
        backoff_base=s.http_backoff_base_seconds,
    )
    _feed_ts, rows = parse_trip_updates(payload)
    by_stop: dict = {}
    by_trip: dict = {}
    for r in rows:
        t = r.get("arrival") or r.get("departure")
        if t is None:
            continue
        sid = r["stop_id"]
        by_stop.setdefault(sid, []).append(
            {"route": r.get("route_id"), "trip": r.get("trip_id"), "t": int(t)}
        )
        if r.get("trip_id"):
            by_trip.setdefault(r["trip_id"], []).append(
                {"stop_id": sid, "seq": r.get("stop_sequence"), "t": int(t)}
            )
    with _arr_lock:
        _arr_cache["ts"] = now
        _arr_cache["by_stop"] = by_stop
        _arr_cache["by_trip"] = by_trip
    return by_stop, by_trip


def _get_settings():
    """Load settings lazily so a missing API key only disables /api/live,
    rather than crashing the whole site (static pages must still serve)."""
    global _settings
    if _settings is None:
        _settings = config.load_settings()
    return _settings


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "index_present": INDEX_JSON.exists()}


@app.get("/api/index")
def get_index():
    if not INDEX_JSON.exists():
        return JSONResponse({"error": "index not computed yet"}, status_code=503)
    return FileResponse(INDEX_JSON, media_type="application/json")


@app.get("/api/live")
def get_live():
    """Current bus positions for the whole system (both agencies)."""
    now = time.time()
    with _live_lock:
        if _live_cache["buses"] and now - _live_cache["ts"] < LIVE_CACHE_SECONDS:
            return {"cached": True, "count": len(_live_cache["buses"]),
                    "buses": _live_cache["buses"]}
    try:
        s = _get_settings()
        payload = feeds.fetch_feed(
            s.vehicle_positions_url, s.api_key,
            timeout=s.http_timeout_seconds, retries=2,
            backoff_base=s.http_backoff_base_seconds,
        )
        _feed_ts, rows = parse_vehicle_positions(payload)
    except Exception as exc:  # noqa: BLE001
        logger.warning("live fetch failed: %s", exc)
        return JSONResponse(
            {"error": "live feed unavailable (is MTA_BUS_API_KEY set on the server?)"},
            status_code=502,
        )

    buses = [
        {"id": r["vehicle_id"], "route": r["route_id"],
         "lat": r["latitude"], "lon": r["longitude"], "bearing": r["bearing"],
         "stop_id": r["stop_id"], "trip": r["trip_id"], "dir": r["direction_id"]}
        for r in rows
        if r.get("latitude") is not None and r.get("longitude") is not None
    ]
    with _live_lock:
        _live_cache["ts"] = now
        _live_cache["buses"] = buses
    return {"cached": False, "count": len(buses), "buses": buses}


@app.get("/api/arrivals")
def get_arrivals(stop_id: str, limit: int = 8):
    """Live 'next buses' timetable for a stop, from the TripUpdates feed.

    Returns upcoming arrivals (route + minutes away), soonest first. The whole
    feed is parsed and grouped by stop once, then cached ~20s.
    """
    now = time.time()
    try:
        by_stop, _by_trip = _refresh_trip_updates(now)
    except Exception as exc:  # noqa: BLE001
        logger.warning("arrivals fetch failed: %s", exc)
        return JSONResponse(
            {"error": "arrivals feed unavailable (is MTA_BUS_API_KEY set on the server?)"},
            status_code=502,
        )

    items = sorted(by_stop.get(stop_id, []), key=lambda a: a["t"])
    out = []
    for a in items:
        mins = (a["t"] - now) / 60.0
        if mins < -1:  # drop arrivals already well in the past
            continue
        out.append({"route": a["route"], "minutes": round(mins, 1)})
        if len(out) >= limit:
            break
    return {"stop_id": stop_id, "arrivals": out}


@app.get("/api/trip")
def get_trip(trip_id: str, limit: int = 20):
    """The upcoming stop lineup for one bus's trip: ordered stops ahead with the
    live predicted minutes and stop names — the 'whole route lined up' view."""
    now = time.time()
    try:
        _by_stop, by_trip = _refresh_trip_updates(now)
    except Exception as exc:  # noqa: BLE001
        logger.warning("trip fetch failed: %s", exc)
        return JSONResponse(
            {"error": "trip feed unavailable (is MTA_BUS_API_KEY set on the server?)"},
            status_code=502,
        )

    names = _get_stop_names()
    stops = sorted(by_trip.get(trip_id, []), key=lambda a: (a["seq"] if a["seq"] is not None else a["t"]))
    out = []
    for a in stops:
        mins = (a["t"] - now) / 60.0
        if mins < -1.5:  # already passed
            continue
        out.append({
            "stop_id": a["stop_id"],
            "name": names.get(a["stop_id"], a["stop_id"]),
            "minutes": round(mins, 1),
        })
        if len(out) >= limit:
            break
    return {"trip_id": trip_id, "stops": out}


@app.get("/api/alerts")
def get_alerts(route: str | None = None, limit: int = 40):
    """Current MTA bus service alerts. Optionally filter to one route_id."""
    now = time.time()
    with _alert_lock:
        fresh = _alert_cache["alerts"] is not None and now - _alert_cache["ts"] < ALERTS_CACHE_SECONDS
        alerts = _alert_cache["alerts"] if fresh else None
    if alerts is None:
        try:
            s = _get_settings()
            payload = feeds.fetch_feed(
                s.alerts_url, s.api_key,
                timeout=s.http_timeout_seconds, retries=2,
                backoff_base=s.http_backoff_base_seconds,
            )
            _feed_ts, alerts = parse_alerts(payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning("alerts fetch failed: %s", exc)
            return JSONResponse(
                {"error": "alerts feed unavailable (is MTA_BUS_API_KEY set on the server?)"},
                status_code=502,
            )
        with _alert_lock:
            _alert_cache["ts"] = now
            _alert_cache["alerts"] = alerts

    out = alerts
    if route:
        out = [a for a in alerts if route in a.get("routes", [])]
    return {"count": len(out), "alerts": out[:limit]}


# Static UI last, mounted at root so /api/* take precedence.
app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
