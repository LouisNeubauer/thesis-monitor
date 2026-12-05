"""HTTP client for SEC EDGAR: identifies us, throttles, retries, caches.

This is the only module that talks to sec.gov. Everything else goes through
filings.py, which calls these two functions.

Three rules from docs/spec.md section 5, all enforced here:
  1. Send a User-Agent naming us and a contact email -- refuse to run without it.
  2. Stay at 5 requests/second, half the SEC's published 10/s cap.
  3. Never download the same file twice: if the cache file exists, use it.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import requests

from . import config


class SECRequestError(RuntimeError):
    """A request to the SEC failed and we gave up retrying."""


# --- throttle ---------------------------------------------------------------
#
# One shared gate for the whole process. _lock makes it correct if we ever add
# threads; with a single thread it costs nothing.

_lock = threading.Lock()
_last_request_at = 0.0

# 5 requests/second -> at least 0.2 seconds between requests.
_MIN_INTERVAL = 1.0 / config.SEC_MAX_RPS


def _wait_for_turn() -> None:
    """Block until enough time has passed since the previous request."""
    global _last_request_at
    with _lock:
        elapsed = time.monotonic() - _last_request_at
        if elapsed < _MIN_INTERVAL:
            time.sleep(_MIN_INTERVAL - elapsed)
        # Stamp *after* sleeping, so the gap is measured between actual sends.
        _last_request_at = time.monotonic()


# --- retry ------------------------------------------------------------------

# Status codes worth trying again: 429 = we were too fast, 503 = SEC is busy.
_RETRY_STATUSES = frozenset({429, 503})

# Backoff in seconds. len() of this is the number of retries after the first try.
_BACKOFF_SECONDS = (1.0, 2.0, 4.0)


def _headers() -> dict[str, str]:
    """Headers for every SEC request.

    require_sec_user_agent() raises if the contact string is missing, so a
    misconfigured setup fails here rather than getting us blocked.
    """
    return {
        "User-Agent": config.require_sec_user_agent(),
        # The SEC asks clients to accept compressed responses.
        "Accept-Encoding": "gzip, deflate",
    }


def get(url: str, cache_path: Path | None = None) -> bytes:
    """GET a URL from the SEC and return the raw bytes.

    If cache_path is given and that file already exists, its bytes are returned
    and no request is made at all. Otherwise we fetch, then write the file
    before returning, so the next run is free.
    """
    # 1. Cache hit: no network, no throttle, no retry.
    if cache_path is not None and cache_path.exists():
        return cache_path.read_bytes()

    last_error: str = ""

    # One initial attempt plus one per backoff value.
    for attempt in range(len(_BACKOFF_SECONDS) + 1):
        _wait_for_turn()

        try:
            response = requests.get(url, headers=_headers(), timeout=30)
        except requests.RequestException as exc:
            # Network-level failure (DNS, connection reset, timeout). Worth a
            # retry for the same reason a 503 is.
            last_error = f"{type(exc).__name__}: {exc}"
        else:
            if response.status_code == 200:
                content = response.content
                if cache_path is not None:
                    _write_cache(cache_path, content)
                return content

            if response.status_code not in _RETRY_STATUSES:
                # 404, 403 and friends will not get better by asking again.
                raise SECRequestError(
                    f"GET {url} returned HTTP {response.status_code} "
                    f"(not retryable)"
                )

            last_error = f"HTTP {response.status_code}"

        # Out of attempts -> fall through to the raise below.
        if attempt < len(_BACKOFF_SECONDS):
            time.sleep(_BACKOFF_SECONDS[attempt])

    raise SECRequestError(
        f"GET {url} failed after {len(_BACKOFF_SECONDS) + 1} attempts. "
        f"Last error: {last_error}"
    )


def _write_cache(cache_path: Path, content: bytes) -> None:
    """Write bytes to the cache.

    We write to a temporary file in the same directory and then rename it.
    Rename is atomic, so an interrupted run can never leave a half-written file
    that a later run would happily treat as a complete cache hit.
    """
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(cache_path.suffix + ".part")
    tmp.write_bytes(content)
    tmp.replace(cache_path)


def get_json(url: str, cache_path: Path | None = None) -> dict:
    """GET a URL and parse the response as JSON. Same caching rules as get()."""
    raw = get(url, cache_path=cache_path)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SECRequestError(f"GET {url} did not return valid JSON: {exc}") from exc
