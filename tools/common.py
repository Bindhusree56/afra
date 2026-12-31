"""Shared utilities for real financial data tools: UTC normalization, backoff, safe math, caching."""

from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from agent.config import get_settings

logger = logging.getLogger("afra.tools.common")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_timestamp_utc(value: Any) -> str:
    """Normalize epoch seconds, RFC-2822 dates, YYYY-MM-DD, or ISO strings to strict UTC ISO-8601."""
    if value is None or value == "":
        return utc_now_iso()
    if isinstance(value, (int, float)):
        try:
            ts = float(value)
            if ts > 1e12:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        except (ValueError, OSError):
            return utc_now_iso()
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    text = str(value).strip()
    if not text:
        return utc_now_iso()
    try:
        iso_text = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso_text)
        dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(text)
        dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, TypeError):
        pass
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%b %d, %Y", "%B %d, %Y"):
        try:
            dt = datetime.strptime(text[:20].strip(), fmt).replace(tzinfo=timezone.utc)
            return dt.isoformat().replace("+00:00", "Z")
        except ValueError:
            continue
    return utc_now_iso()


def safe_float(value: Any, default: float | None = None) -> float | None:
    if value is None:
        return default
    try:
        f = float(value)
        if math.isnan(f) or math.isinf(f):
            return default
        return f
    except (TypeError, ValueError):
        return default


def safe_round(value: Any, digits: int = 2) -> float | None:
    f = safe_float(value)
    return round(f, digits) if f is not None else None


def format_large_number(value: float | None) -> str:
    if value is None:
        return "N/A"
    abs_v = abs(value)
    sign = "-" if value < 0 else ""
    if abs_v >= 1e12:
        return f"{sign}${abs_v / 1e12:.2f}T"
    if abs_v >= 1e9:
        return f"{sign}${abs_v / 1e9:.2f}B"
    if abs_v >= 1e6:
        return f"{sign}${abs_v / 1e6:.2f}M"
    if abs_v >= 1e3:
        return f"{sign}${abs_v / 1e3:.1f}K"
    return f"{sign}${abs_v:.2f}"


async def http_get_with_backoff(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = 15.0,
    max_retries: int = 2,
) -> httpx.Response:
    """Perform async HTTP GET with exponential backoff for 429/5xx rate limits."""
    settings = get_settings()
    req_headers = {
        "User-Agent": settings.sec_user_agent,
        "Accept": "application/json,text/html,application/xml;q=0.9,*/*;q=0.8",
    }
    if headers:
        req_headers.update(headers)

    last_exc: Exception | None = None
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        for attempt in range(max_retries + 1):
            try:
                resp = await client.get(url, headers=req_headers, params=params)
                if resp.status_code in (429, 502, 503, 504) and attempt < max_retries:
                    wait = 0.6 * (2**attempt)
                    logger.warning("HTTP %s from %s; retrying in %.1fs", resp.status_code, url, wait)
                    await asyncio.sleep(wait)
                    continue
                resp.raise_for_status()
                return resp
            except (httpx.HTTPError, httpx.TimeoutException) as exc:
                last_exc = exc
                if attempt < max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise
    if last_exc:
        raise last_exc
    raise RuntimeError(f"Failed GET {url}")


# Global episodic cache reference wired at startup so tools can fall back to cached real API snapshots
_EPISODIC_CACHE: Any | None = None


def set_episodic_cache(episodic_store: Any) -> None:
    global _EPISODIC_CACHE
    _EPISODIC_CACHE = episodic_store


def save_real_snapshot(
    tool_name: str,
    ticker: str,
    data: dict[str, Any],
    source: str,
    source_url: str | None,
    timestamp_utc: str,
    confidence: float,
) -> None:
    if _EPISODIC_CACHE is None or not data:
        return
    try:
        _EPISODIC_CACHE.save_cached_response(
            tool_name=tool_name,
            ticker=ticker.upper(),
            data=data,
            source=source,
            source_url=source_url,
            timestamp_utc=timestamp_utc,
            confidence=confidence,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not cache snapshot for %s/%s: %s", tool_name, ticker, exc)


def load_real_snapshot(tool_name: str, ticker: str) -> dict[str, Any] | None:
    if _EPISODIC_CACHE is None:
        return None
    try:
        return _EPISODIC_CACHE.get_cached_response(tool_name, ticker.upper())
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not read cached snapshot for %s/%s: %s", tool_name, ticker, exc)
        return None
