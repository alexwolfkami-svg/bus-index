"""HTTP fetching for the GTFS-realtime feeds, with timeout and backoff retry."""

from __future__ import annotations

import logging
import random
import time

import requests

logger = logging.getLogger("busawful.feeds")


class FeedFetchError(RuntimeError):
    """Raised when a feed could not be fetched after all retries."""


def fetch_feed(
    url: str,
    api_key: str,
    *,
    timeout: int,
    retries: int,
    backoff_base: float,
    session: requests.Session | None = None,
) -> bytes:
    """Fetch a feed's raw protobuf bytes.

    The API key is passed as a query parameter at request time and is never
    logged (we log only the feed's path, never the full URL). Retries with
    exponential backoff plus jitter; raises :class:`FeedFetchError` if every
    attempt fails.
    """
    http = session or requests
    params = {"key": api_key}
    feed_name = url.rsplit("/", 1)[-1]

    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = http.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            content = resp.content
            if not content:
                raise FeedFetchError(f"{feed_name}: empty response body")
            return content
        except Exception as exc:  # noqa: BLE001 - we retry on any transport error
            last_exc = exc
            if attempt < retries:
                delay = backoff_base * (2 ** (attempt - 1))
                delay += random.uniform(0, backoff_base)  # jitter
                logger.warning(
                    "fetch %s failed (attempt %d/%d): %s; retrying in %.1fs",
                    feed_name, attempt, retries, exc, delay,
                )
                time.sleep(delay)
            else:
                logger.error(
                    "fetch %s failed after %d attempts: %s",
                    feed_name, retries, exc,
                )

    raise FeedFetchError(f"{feed_name}: all {retries} attempts failed") from last_exc
