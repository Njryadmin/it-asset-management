"""Sliding-window rate limiting as a FastAPI dependency.

The previous implementation was a decorator that scanned positional arguments
for the `Request` object. FastAPI calls endpoints with keyword arguments only,
so the limiter never fired and login had no brute-force protection at all.
"""
from __future__ import annotations

import logging
import time

from fastapi import Depends, HTTPException, Request, status

from app.core.config import settings
from app.core.redis import get_redis, init_redis

logger = logging.getLogger(__name__)

_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_UNIT_WORDS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}


def parse_limit(limit: str) -> tuple[int, int]:
    """Parse "20/minute", "10/5m", "3/1h", "2/30s" into (count, window_seconds).

    Raises ValueError for anything else so a typo in configuration fails loudly
    instead of silently disabling the limiter.
    """
    count_str, sep, window_str = limit.partition("/")
    if not sep:
        raise ValueError(f"无法解析限流配置: {limit}")
    try:
        count = int(count_str)
    except ValueError:
        raise ValueError(f"无法解析限流配置: {limit}") from None
    if count <= 0:
        raise ValueError(f"无法解析限流配置: {limit}")

    window = window_str.strip().lower()
    if not window:
        raise ValueError(f"无法解析限流配置: {limit}")

    # Word form, with or without a plural "s": minute / minutes.
    word = window[:-1] if window.endswith("s") and window[:-1] in _UNIT_WORDS else window
    if word in _UNIT_WORDS:
        return count, _UNIT_WORDS[word]

    # Compact form: <number><unit>, e.g. 30s, 5m, 1h, 1d.
    if len(window) < 2:
        raise ValueError(f"无法解析限流配置: {limit}")
    unit, value_str = window[-1], window[:-1]
    if unit not in _UNIT_SECONDS or not value_str.isdigit():
        raise ValueError(f"无法解析限流配置: {limit}")
    seconds = int(value_str) * _UNIT_SECONDS[unit]
    if seconds <= 0:
        raise ValueError(f"无法解析限流配置: {limit}")
    return count, seconds


def client_ip(request: Request) -> str:
    """Resolve the caller IP, trusting proxy headers only when configured."""
    if settings.TRUST_PROXY_HEADERS:
        real_ip = request.headers.get("x-real-ip")
        if real_ip:
            return real_ip.strip()
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def _hit(key: str, limit: int, window: int) -> tuple[bool, int]:
    """Record a hit and report (is_limited, retry_after_seconds)."""
    client = get_redis() or await init_redis()
    if client is None:
        return False, 0
    now = time.time()
    try:
        async with client.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, 0, now - window)
            pipe.zadd(key, {f"{now:.6f}": now})
            pipe.zcard(key)
            pipe.expire(key, window)
            _, _, current, _ = await pipe.execute()
    except Exception as exc:  # fail open, never lock everyone out
        logger.warning("限流器降级放行（Redis 异常）：%s", exc)
        return False, 0
    if current > limit:
        return True, window
    return False, 0


def rate_limit(limit: str, scope: str):
    """Build a dependency enforcing `limit` per client IP for `scope`."""
    count, window = parse_limit(limit)

    async def dependency(request: Request) -> None:
        if not settings.RATE_LIMIT_ENABLED:
            return
        key = f"rl:{scope}:{client_ip(request)}"
        limited, retry_after = await _hit(key, count, window)
        if limited:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="操作过于频繁，请稍后再试",
                headers={"Retry-After": str(retry_after)},
            )

    return Depends(dependency)
