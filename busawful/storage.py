"""Date-partitioned storage.

Vehicle positions are parsed and appended to zstd-compressed Parquet with an
explicit, stable schema:

    data/vehicle_positions/date=YYYY-MM-DD/part-<ts>-<pid>.parquet

Trip updates and alerts are stored losslessly as their raw protobuf payloads,
gzip-compressed:

    data/trip_updates/date=YYYY-MM-DD/tripupdates-<ts>-<pid>.pb.gz
    data/alerts/date=YYYY-MM-DD/alerts-<ts>-<pid>.pb.gz

We keep those two raw on purpose: their downstream consumption isn't defined yet
(Milestone 2+), and raw bytes let a later layer parse them however it needs
without us guessing a schema now. Every write goes to a brand-new file — we never
rewrite an existing partition, so the recorder is resumable across restarts.
"""

from __future__ import annotations

import gzip
import logging
import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from . import config

logger = logging.getLogger("busawful.storage")

# Explicit, stable pyarrow schema for the vehicle-position rows. Field order and
# types are fixed so every part file across every run is mergeable.
VEHICLE_SCHEMA = pa.schema(
    [
        ("fetched_at", pa.timestamp("us", tz="UTC")),  # our wall clock at fetch
        ("feed_timestamp", pa.int64()),                # header unix seconds
        ("vehicle_timestamp", pa.int64()),             # per-vehicle unix seconds
        ("vehicle_id", pa.string()),
        ("label", pa.string()),
        ("route_id", pa.string()),
        ("trip_id", pa.string()),
        ("direction_id", pa.int32()),
        ("start_date", pa.string()),                   # service date, YYYYMMDD
        ("latitude", pa.float64()),
        ("longitude", pa.float64()),
        ("bearing", pa.float32()),
        ("speed", pa.float32()),
        ("current_stop_sequence", pa.int32()),
        ("stop_id", pa.string()),
        ("current_status", pa.int32()),                # VehicleStopStatus enum
        ("occupancy_status", pa.int32()),              # OccupancyStatus enum
    ]
)

_COLUMNS = [f.name for f in VEHICLE_SCHEMA]


def _utc_date_str(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")


def _part_stamp() -> str:
    """A filename-safe, sortable, collision-resistant stamp for a new part."""
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    return f"{now}-{os.getpid()}"


class VehicleParquetWriter:
    """Buffers vehicle rows in memory and flushes to date-partitioned Parquet.

    Not thread-safe: intended to be owned and driven by a single recorder loop.
    """

    def __init__(self, base_dir: Path, compression: str = config.PARQUET_COMPRESSION):
        self.base_dir = Path(base_dir)
        self.compression = compression
        self._buffer: list[dict[str, Any]] = []

    @property
    def buffered_rows(self) -> int:
        return len(self._buffer)

    def add(self, rows: list[dict[str, Any]], fetched_at: datetime) -> None:
        """Add parsed rows to the buffer, stamping each with the fetch time."""
        stamp = fetched_at.astimezone(timezone.utc)
        for row in rows:
            row["fetched_at"] = stamp
            self._buffer.append(row)

    def flush(self) -> list[Path]:
        """Write buffered rows to Parquet, one part file per UTC date present.

        Returns the list of files written (empty if the buffer was empty).
        """
        if not self._buffer:
            return []

        by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in self._buffer:
            by_date[_utc_date_str(row["fetched_at"])].append(row)

        written: list[Path] = []
        stamp = _part_stamp()
        for date_str, rows in by_date.items():
            part_dir = self.base_dir / f"date={date_str}"
            part_dir.mkdir(parents=True, exist_ok=True)
            path = part_dir / f"part-{stamp}.parquet"

            columns = {name: [r.get(name) for r in rows] for name in _COLUMNS}
            table = pa.table(columns, schema=VEHICLE_SCHEMA)
            pq.write_table(table, path, compression=self.compression)

            written.append(path)
            logger.info("flushed %d rows -> %s", len(rows), path)

        self._buffer.clear()
        return written


def write_raw_feed(base_dir: Path, prefix: str, payload: bytes) -> Path:
    """Write a raw protobuf payload to a new date-partitioned, gzip-compressed file.

    GTFS-realtime protobuf compresses ~75%, so we store ``.pb.gz`` to keep the
    archive from ballooning. A reader just wraps the file in ``gzip.open`` before
    ``ParseFromString``.
    """
    date_str = _utc_date_str(datetime.now(timezone.utc))
    part_dir = Path(base_dir) / f"date={date_str}"
    part_dir.mkdir(parents=True, exist_ok=True)
    path = part_dir / f"{prefix}-{_part_stamp()}.pb.gz"
    with gzip.open(path, "wb", compresslevel=6) as fh:
        fh.write(payload)
    logger.info("wrote %s (%d raw bytes) -> %s", prefix, len(payload), path)
    return path
