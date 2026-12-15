"""The recorder: poll the GTFS-realtime feeds and append to storage forever.

Run with::

    python -m busawful.recorder

Design notes:
* The vehiclePositions feed is polled on a steady 30s grid. The next tick is
  scheduled against a monotonic clock so cadence does not drift as fetches take
  time; missed slots are skipped rather than fired in a burst.
* tripUpdates and alerts are polled on their own slower (60s) timer in a
  background thread, so a slow low-priority fetch never delays a vehicle poll.
* A failed fetch (after retries) logs and skips the cycle; the loop never dies.
* SIGINT/SIGTERM flip a stop event; the vehicle buffer is flushed before exit.
"""

from __future__ import annotations

import logging
import signal
import threading
import time
from datetime import datetime, timezone
from typing import Any

import requests

from . import config, feeds
from .logging_setup import setup_logging
from .parse import parse_vehicle_positions
from .storage import VehicleParquetWriter, write_raw_feed

logger = logging.getLogger("busawful.recorder")


class Deduper:
    """Suppresses repeated ``(vehicle_id, vehicle_timestamp)`` reports.

    A stationary bus re-reporting the same fix should be written once, not on
    every poll. We remember the last timestamp seen per vehicle. When a vehicle
    has no ``vehicle_timestamp``, we fall back to the header ``feed_timestamp``
    (which changes each fetch) so such vehicles are never wrongly suppressed.
    """

    def __init__(self) -> None:
        self._last_ts: dict[str, int] = {}

    def filter(self, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
        kept: list[dict[str, Any]] = []
        dupes = 0
        for row in rows:
            vid = row.get("vehicle_id")
            ts = row.get("vehicle_timestamp")
            if ts is None:
                ts = row.get("feed_timestamp")

            # Without an id we cannot track a vehicle; keep it rather than drop.
            if vid is None or ts is None:
                kept.append(row)
                continue

            if self._last_ts.get(vid) == ts:
                dupes += 1
                continue

            self._last_ts[vid] = ts
            kept.append(row)
        return kept, dupes


class Recorder:
    def __init__(self, settings: config.Settings) -> None:
        self.settings = settings
        self.stop_event = threading.Event()
        self.deduper = Deduper()
        self.writer = VehicleParquetWriter(settings.vehicle_positions_dir)
        self._last_flush = time.monotonic()

    # -- vehicle positions (fast loop, main thread) ---------------------------

    def _maybe_flush(self, force: bool = False) -> str:
        now = time.monotonic()
        due_by_time = (now - self._last_flush) >= self.settings.flush_interval_seconds
        due_by_size = self.writer.buffered_rows >= self.settings.flush_max_rows
        if not (force or due_by_time or due_by_size):
            return f"buffered={self.writer.buffered_rows}"

        files = self.writer.flush()
        self._last_flush = now
        if not files:
            return "nothing-to-flush"
        return f"flushed {len(files)} file(s)"

    def _vehicle_cycle(self, session: requests.Session) -> None:
        s = self.settings
        fetched_at = datetime.now(timezone.utc)
        try:
            payload = feeds.fetch_feed(
                s.vehicle_positions_url, s.api_key,
                timeout=s.http_timeout_seconds,
                retries=s.http_retries,
                backoff_base=s.http_backoff_base_seconds,
                session=session,
            )
        except feeds.FeedFetchError:
            logger.warning("vehicle cycle skipped: feed unavailable")
            return

        _feed_ts, rows = parse_vehicle_positions(payload)
        kept, dupes = self.deduper.filter(rows)
        self.writer.add(kept, fetched_at)
        active = len({r["vehicle_id"] for r in rows if r.get("vehicle_id")})
        flush_status = self._maybe_flush()

        logger.info(
            "vehicles fetched=%d active=%d dupes=%d kept=%d buffered=%d flush=%s",
            len(rows), active, dupes, len(kept), self.writer.buffered_rows,
            flush_status,
        )

    def _run_vehicle_loop(self) -> None:
        session = requests.Session()
        interval = self.settings.vehicle_poll_seconds
        next_tick = time.monotonic()
        try:
            while not self.stop_event.is_set():
                try:
                    self._vehicle_cycle(session)
                except Exception:  # noqa: BLE001 - loop must never die
                    logger.exception("unexpected error in vehicle cycle; continuing")

                next_tick += interval
                sleep = next_tick - time.monotonic()
                while sleep < 0:  # fell behind: skip missed slots, no burst
                    next_tick += interval
                    sleep = next_tick - time.monotonic()
                self.stop_event.wait(sleep)
        finally:
            session.close()
            status = self._maybe_flush(force=True)
            logger.info("vehicle loop stopped; final flush: %s", status)

    # -- trip updates + alerts (slow loop, background thread) ------------------

    def _slow_cycle(self, session: requests.Session) -> None:
        s = self.settings
        for url, prefix, base_dir in (
            (s.trip_updates_url, "tripupdates", s.trip_updates_dir),
            (s.alerts_url, "alerts", s.alerts_dir),
        ):
            try:
                payload = feeds.fetch_feed(
                    url, s.api_key,
                    timeout=s.http_timeout_seconds,
                    retries=s.http_retries,
                    backoff_base=s.http_backoff_base_seconds,
                    session=session,
                )
            except feeds.FeedFetchError:
                logger.warning("%s cycle skipped: feed unavailable", prefix)
                continue
            write_raw_feed(base_dir, prefix, payload)

    def _run_slow_loop(self) -> None:
        session = requests.Session()
        interval = self.settings.slow_poll_seconds
        next_tick = time.monotonic()
        try:
            while not self.stop_event.is_set():
                try:
                    self._slow_cycle(session)
                except Exception:  # noqa: BLE001 - loop must never die
                    logger.exception("unexpected error in slow cycle; continuing")

                next_tick += interval
                sleep = next_tick - time.monotonic()
                while sleep < 0:
                    next_tick += interval
                    sleep = next_tick - time.monotonic()
                self.stop_event.wait(sleep)
        finally:
            session.close()

    # -- lifecycle ------------------------------------------------------------

    def _handle_signal(self, signum: int, _frame: Any) -> None:
        logger.info("received signal %s; shutting down after current cycle", signum)
        self.stop_event.set()

    def run(self) -> None:
        signal.signal(signal.SIGINT, self._handle_signal)
        signal.signal(signal.SIGTERM, self._handle_signal)

        slow = self.settings.collect_slow_feeds
        logger.info(
            "recorder starting: vehicles every %ds, slow feeds (trip_updates+alerts) %s; "
            "flush every %ds or %d rows; data -> %s",
            self.settings.vehicle_poll_seconds,
            ("every %ds" % self.settings.slow_poll_seconds) if slow else "DISABLED (vehicle_positions only)",
            self.settings.flush_interval_seconds, self.settings.flush_max_rows,
            self.settings.data_dir,
        )

        slow_thread = None
        if slow:
            slow_thread = threading.Thread(
                target=self._run_slow_loop, name="slow-feeds", daemon=True
            )
            slow_thread.start()

        # Vehicle loop runs on the main thread so it exits promptly on signal.
        self._run_vehicle_loop()

        if slow_thread is not None:
            slow_thread.join(timeout=self.settings.http_timeout_seconds + 5)
        logger.info("recorder stopped cleanly")


def main() -> int:
    setup_logging()
    try:
        settings = config.load_settings()
    except config.ConfigError as exc:
        logger.error("%s", exc)
        return 1

    Recorder(settings).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
