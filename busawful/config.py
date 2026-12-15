"""Configuration and feed URLs.

All tunables live here. Secrets come from the environment (loaded from a local
``.env`` via python-dotenv) and are never hardcoded or logged.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load .env from the project root (the directory that contains this package),
# falling back to the current working directory. Existing real environment
# variables always win over the file.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_PROJECT_ROOT / ".env")
load_dotenv()  # also pick up a .env in CWD if present

# --- Feed endpoints (MTA Bus Time, GTFS-realtime protobuf) --------------------
# One feed set covers both MTA bus agencies (MTA NYCT and MTABC); we do not
# filter either out. The key is interpolated at request time so it is never
# stored in the URLs we log.
VEHICLE_POSITIONS_URL = "https://gtfsrt.prod.obanyc.com/vehiclePositions"
TRIP_UPDATES_URL = "https://gtfsrt.prod.obanyc.com/tripUpdates"
ALERTS_URL = "https://gtfsrt.prod.obanyc.com/alerts"

# --- Cadence (seconds) --------------------------------------------------------
# Buses report roughly every 30s; polling faster mostly returns duplicates.
VEHICLE_POLL_SECONDS = 30
# tripUpdates and alerts change slowly; 60s is plenty.
SLOW_POLL_SECONDS = 60

# --- What to collect ----------------------------------------------------------
# vehicle_positions is all the ranking + forecast need (~50 MB/day). The raw
# tripUpdates + alerts feeds are only useful for a local Live/arrivals backend;
# the public site now serves Live via the Cloudflare proxy, so these default OFF
# (tripUpdates alone was ~38 GB). Set BUSAWFUL_SLOW_FEEDS=1 to collect them.
COLLECT_SLOW_FEEDS = os.environ.get("BUSAWFUL_SLOW_FEEDS", "0").strip().lower() in ("1", "true", "yes", "on")

# --- HTTP ---------------------------------------------------------------------
HTTP_TIMEOUT_SECONDS = 15
HTTP_RETRIES = 3
HTTP_BACKOFF_BASE_SECONDS = 1.0  # 1s, 2s, 4s (plus jitter) between tries

# --- Storage / flushing -------------------------------------------------------
# Flush the in-memory vehicle buffer to a new Parquet part file whenever either
# threshold is crossed. Bounds memory to a few hundred thousand rows.
FLUSH_INTERVAL_SECONDS = 300      # ~5 minutes
FLUSH_MAX_ROWS = 200_000
PARQUET_COMPRESSION = "zstd"

# --- Paths --------------------------------------------------------------------
DATA_DIR = _PROJECT_ROOT / "data"
LOG_DIR = _PROJECT_ROOT / "logs"

VEHICLE_POSITIONS_DIR = DATA_DIR / "vehicle_positions"
TRIP_UPDATES_DIR = DATA_DIR / "trip_updates"
ALERTS_DIR = DATA_DIR / "alerts"

# --- Logging ------------------------------------------------------------------
LOG_FILE = LOG_DIR / "recorder.log"
LOG_MAX_BYTES = 20 * 1024 * 1024  # 20 MB per file
LOG_BACKUP_COUNT = 5


@dataclass(frozen=True)
class Settings:
    """Resolved runtime settings, including the secret API key."""

    api_key: str
    vehicle_positions_url: str = VEHICLE_POSITIONS_URL
    trip_updates_url: str = TRIP_UPDATES_URL
    alerts_url: str = ALERTS_URL
    vehicle_poll_seconds: int = VEHICLE_POLL_SECONDS
    slow_poll_seconds: int = SLOW_POLL_SECONDS
    http_timeout_seconds: int = HTTP_TIMEOUT_SECONDS
    http_retries: int = HTTP_RETRIES
    http_backoff_base_seconds: float = HTTP_BACKOFF_BASE_SECONDS
    flush_interval_seconds: int = FLUSH_INTERVAL_SECONDS
    flush_max_rows: int = FLUSH_MAX_ROWS
    collect_slow_feeds: bool = COLLECT_SLOW_FEEDS
    data_dir: Path = DATA_DIR
    vehicle_positions_dir: Path = VEHICLE_POSITIONS_DIR
    trip_updates_dir: Path = TRIP_UPDATES_DIR
    alerts_dir: Path = ALERTS_DIR


class ConfigError(RuntimeError):
    """Raised when required configuration (e.g. the API key) is missing."""


def load_settings() -> Settings:
    """Build :class:`Settings`, requiring ``MTA_BUS_API_KEY`` to be present.

    Raises :class:`ConfigError` with an actionable message if the key is absent,
    so callers can stop before touching the live feed.
    """
    api_key = os.environ.get("MTA_BUS_API_KEY", "").strip()
    if not api_key:
        raise ConfigError(
            "MTA_BUS_API_KEY is not set. Copy .env.example to .env and add your "
            "free MTA Bus Time key (see the README, 'Getting an API key')."
        )
    return Settings(api_key=api_key)
