"""
Lightweight, cache-based rate-limiting decorator for Django Ninja routers.

Django Ninja view functions receive (request, payload) as positional args,
so the key callable receives (request, body_dict).

Usage::

    from apps.auth.ratelimit import ratelimit

    @router.post("/login")
    @ratelimit(key="ip", rate="5/m")
    def login(request, payload: LoginIn):
        ...

    @router.post("/login")
    @dual_ratelimit(
        primary_key="ip", primary_rate="5/m",
        secondary_key=lambda req, body: body.get("email", ""),
        secondary_rate="5/m",
    )
    def login(request, payload: LoginIn):
        ...
"""

import json
import time
import functools
from typing import Callable, Union

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse


def _client_ip(request) -> str:
    remote = request.META.get("REMOTE_ADDR", "0.0.0.0")
    trusted = getattr(settings, "TRUSTED_PROXIES", [])
    if remote in trusted:
        xff = request.META.get("HTTP_X_FORWARDED_FOR")
        if xff:
            return xff.split(",")[0].strip()
        xri = request.META.get("HTTP_X_REAL_IP")
        if xri:
            return xri.strip()
    return remote


def _parse_rate(rate: str) -> tuple[int, int]:
    """Parse '5/m', '10/h', '100/d', '1/60s' into (count, seconds)."""
    count_str, period = rate.split("/")
    count = int(count_str)
    # Support formats like "60s", "30m", "2h", "1d"
    # If period ends with s/m/h/d and has a number prefix, use that multiplier
    if len(period) > 1 and period[-1] in ("s", "m", "h", "d") and period[:-1].isdigit():
        multiplier = int(period[:-1])
        unit = period[-1]
        period_map = {"s": 1, "m": 60, "h": 3600, "d": 86400}
        seconds = period_map[unit] * multiplier
    else:
        period_map = {"s": 1, "m": 60, "h": 3600, "d": 86400}
        seconds = period_map.get(period)
    if seconds is None:
        raise ValueError(f"Unknown rate period: {period!r} (use s/m/h/d or Ns/Nm/Nh/Nd)")
    return count, seconds


def _read_body_dict(request) -> dict:
    """Best-effort extraction of the JSON body as a dict."""
    body = getattr(request, "_body_dict", None)
    if body is not None:
        return body
    try:
        raw = request.body
        if raw:
            return json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        pass
    return {}


def _resolve_key(key, request, body: dict, endpoint: str = "") -> str:
    """Return the cache key string for the given key config.

    ``endpoint`` is prepended so that different URL paths maintain
    independent counters even when they share the same key type (e.g. "ip").
    """
    prefix = f"rl:{endpoint}:" if endpoint else "rl:"
    if callable(key):
        value = key(request, body)
        return f"{prefix}user:{value}"
    if key == "ip":
        return f"{prefix}ip:{_client_ip(request)}"
    if key == "account":
        email = body.get("email", "").lower().strip()
        return f"{prefix}acct:{email}"
    return f"{prefix}{key}:{_client_ip(request)}"


def _check_and_increment(cache_key: str, limit_count: int, limit_seconds: int) -> JsonResponse | None:
    """Check rate limit. Returns JsonResponse(429) if exceeded, else None."""
    now = time.time()
    hits = cache.get(cache_key, [])
    hits = [t for t in hits if t > now - limit_seconds]

    if len(hits) >= limit_count:
        retry_after = int(hits[0] - (now - limit_seconds)) + 1
        return JsonResponse(
            {"detail": "Rate limit exceeded. Try again later."},
            status=429,
            headers={"Retry-After": str(retry_after)},
        )

    hits.append(now)
    cache.set(cache_key, hits, timeout=limit_seconds)
    return None


def ratelimit(key: Union[str, Callable] = "ip", rate: str = "5/m"):
    """
    Single rate-limit decorator for Django Ninja view functions.

    ``key``  — "ip", "account", or a callable(request, body_dict) -> str
    ``rate`` — "5/m" (5 per minute), "10/h", etc.
    """
    limit_count, limit_seconds = _parse_rate(rate)

    def decorator(view_func):
        @functools.wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not getattr(settings, "RATE_LIMIT_ENABLED", True):
                return view_func(request, *args, **kwargs)
            body = _read_body_dict(request)
            cache_key = _resolve_key(key, request, body, endpoint=getattr(request, "path", ""))
            blocked = _check_and_increment(cache_key, limit_count, limit_seconds)
            if blocked is not None:
                return blocked
            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator


def dual_ratelimit(
    primary_key: Union[str, Callable] = "ip",
    secondary_key: Union[str, Callable] = "account",
    primary_rate: str = "5/m",
    secondary_rate: str = "5/m",
):
    """
    Apply two independent rate limits (e.g. per-IP AND per-account).
    Both must pass; if either is exceeded, return 429.
    """
    primary_count, primary_seconds = _parse_rate(primary_rate)
    secondary_count, secondary_seconds = _parse_rate(secondary_rate)

    def decorator(view_func):
        @functools.wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not getattr(settings, "RATE_LIMIT_ENABLED", True):
                return view_func(request, *args, **kwargs)
            body = _read_body_dict(request)
            endpoint = getattr(request, "path", "")

            primary_cache_key = _resolve_key(primary_key, request, body, endpoint=endpoint)
            blocked = _check_and_increment(primary_cache_key, primary_count, primary_seconds)
            if blocked is not None:
                return blocked

            secondary_cache_key = _resolve_key(secondary_key, request, body, endpoint=endpoint)
            blocked = _check_and_increment(secondary_cache_key, secondary_count, secondary_seconds)
            if blocked is not None:
                return blocked

            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator
