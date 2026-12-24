"""Redis client with lazy connection and safe degradation.

Redis backs rate limiting and JWT revocation. Neither is a hard dependency for
serving traffic: when Redis is unavailable the app logs a warning and continues
(fail-open) instead of locking every user out.
"""
from __future__ import annotations

import logging

import redis.asyncio as aioredis

from app.core.config import settings

logger = logging.getLogger(__name__)

_client: aioredis.Redis | None = None


async def init_redis() -> aioredis.Redis | None:
    global _client
    if _client is not None:
        return _client
    try:
        client = aioredis.from_url(
            settings.redis_uri,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
            health_check_interval=30,
        )
        await client.ping()
        _client = client
        logger.info("Redis 连接成功")
    except Exception as exc:  # pragma: no cover - depends on environment
        logger.warning("Redis 不可用，限流与令牌吊销降级为放行：%s", exc)
        _client = None
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        try:
            await _client.aclose()
        except AttributeError:  # redis < 5.0.1
            await _client.close()
        except Exception as exc:  # pragma: no cover
            logger.warning("关闭 Redis 连接失败：%s", exc)
        _client = None


def get_redis() -> aioredis.Redis | None:
    return _client


async def ping_redis() -> bool:
    client = await init_redis()
    if client is None:
        return False
    try:
        return bool(await client.ping())
    except Exception:
        return False
