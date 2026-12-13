"""Parse GTFS-realtime VehiclePositions protobuf into flat row dicts.

Uses Google's standard ``gtfs_realtime_pb2`` bindings. The NYC subway protobuf
extensions are intentionally not used — the bus feeds are plain GTFS-realtime.

GTFS-realtime is proto2, so every field supports ``HasField``; we check presence
on each field and leave anything absent as ``None`` rather than crashing.
"""

from __future__ import annotations

import html
from typing import Any

from google.transit import gtfs_realtime_pb2


def parse_vehicle_positions(payload: bytes) -> tuple[int | None, list[dict[str, Any]]]:
    """Parse a VehiclePositions payload.

    Returns ``(feed_timestamp, rows)`` where ``feed_timestamp`` is the header's
    unix timestamp (or ``None`` if absent) and ``rows`` is one dict per vehicle
    entity, keyed by the recorder's stable schema field names.
    """
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(payload)

    header = feed.header
    feed_ts = header.timestamp if header.HasField("timestamp") else None

    rows: list[dict[str, Any]] = []
    for entity in feed.entity:
        if not entity.HasField("vehicle"):
            continue
        v = entity.vehicle

        row: dict[str, Any] = {
            "feed_timestamp": feed_ts,
            "vehicle_timestamp": v.timestamp if v.HasField("timestamp") else None,
            "vehicle_id": None,
            "label": None,
            "route_id": None,
            "trip_id": None,
            "direction_id": None,
            "start_date": None,
            "latitude": None,
            "longitude": None,
            "bearing": None,
            "speed": None,
            "current_stop_sequence": None,
            "stop_id": None,
            "current_status": None,
            "occupancy_status": None,
        }

        if v.HasField("vehicle"):
            vd = v.vehicle
            if vd.HasField("id"):
                row["vehicle_id"] = vd.id
            if vd.HasField("label"):
                row["label"] = vd.label

        if v.HasField("trip"):
            trip = v.trip
            if trip.HasField("trip_id"):
                row["trip_id"] = trip.trip_id
            if trip.HasField("route_id"):
                row["route_id"] = trip.route_id
            if trip.HasField("direction_id"):
                row["direction_id"] = trip.direction_id
            if trip.HasField("start_date"):
                row["start_date"] = trip.start_date

        if v.HasField("position"):
            pos = v.position
            if pos.HasField("latitude"):
                row["latitude"] = pos.latitude
            if pos.HasField("longitude"):
                row["longitude"] = pos.longitude
            if pos.HasField("bearing"):
                row["bearing"] = pos.bearing
            if pos.HasField("speed"):
                row["speed"] = pos.speed

        if v.HasField("current_stop_sequence"):
            row["current_stop_sequence"] = v.current_stop_sequence
        if v.HasField("stop_id"):
            row["stop_id"] = v.stop_id
        if v.HasField("current_status"):
            row["current_status"] = v.current_status
        if v.HasField("occupancy_status"):
            row["occupancy_status"] = v.occupancy_status

        rows.append(row)

    return feed_ts, rows


def parse_trip_updates(payload: bytes) -> tuple[int | None, list[dict[str, Any]]]:
    """Parse a TripUpdates payload into per-stop arrival predictions.

    Returns ``(feed_timestamp, rows)`` where each row is one StopTimeUpdate:
    ``{trip_id, route_id, direction_id, stop_id, stop_sequence, arrival, departure}``
    with ``arrival``/``departure`` as unix timestamps (or ``None``). These are the
    live "next bus" predictions that power the arrivals timetable.
    """
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(payload)
    header = feed.header
    feed_ts = header.timestamp if header.HasField("timestamp") else None

    rows: list[dict[str, Any]] = []
    for entity in feed.entity:
        if not entity.HasField("trip_update"):
            continue
        tu = entity.trip_update
        trip = tu.trip
        route_id = trip.route_id if trip.HasField("route_id") else None
        trip_id = trip.trip_id if trip.HasField("trip_id") else None
        direction_id = trip.direction_id if trip.HasField("direction_id") else None
        for stu in tu.stop_time_update:
            stop_id = stu.stop_id if stu.HasField("stop_id") else None
            if stop_id is None:
                continue
            arr = stu.arrival.time if stu.HasField("arrival") and stu.arrival.HasField("time") else None
            dep = stu.departure.time if stu.HasField("departure") and stu.departure.HasField("time") else None
            rows.append({
                "trip_id": trip_id,
                "route_id": route_id,
                "direction_id": direction_id,
                "stop_id": stop_id,
                "stop_sequence": stu.stop_sequence if stu.HasField("stop_sequence") else None,
                "arrival": arr,
                "departure": dep,
            })

    return feed_ts, rows


def _trans(txt) -> str | None:
    """Pull the first (English) translation out of a GTFS-realtime TranslatedString,
    decoding HTML entities and stripping zero-width joiners the MTA feed inserts."""
    if txt is None:
        return None
    for tr in txt.translation:
        if tr.text:
            return (
                html.unescape(tr.text)
                .replace("‌", "")
                .replace("​", "")
                .strip()
            )
    return None


def parse_alerts(payload: bytes) -> tuple[int | None, list[dict[str, Any]]]:
    """Parse an Alerts payload into service-advisory rows.

    Returns ``(feed_timestamp, rows)`` where each row is one alert:
    ``{routes: [route_id,...], header, description}``. Routes come from each
    alert's ``informed_entity`` list; header/description are the English text.
    """
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(payload)
    header = feed.header
    feed_ts = header.timestamp if header.HasField("timestamp") else None

    rows: list[dict[str, Any]] = []
    for entity in feed.entity:
        if not entity.HasField("alert"):
            continue
        al = entity.alert
        routes: list[str] = []
        for ie in al.informed_entity:
            if ie.HasField("route_id") and ie.route_id and ie.route_id not in routes:
                routes.append(ie.route_id)
        rows.append({
            "routes": routes,
            "header": _trans(al.header_text),
            "description": _trans(al.description_text),
        })

    return feed_ts, rows
