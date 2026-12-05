"""Fixed-window rate limiting per caller (token hash or client IP) backed by Redis.

If Redis is unavailable the limiter fails open and logs a warning, so an outage of the cache
does not take the API down (architecture review 12.3: Redis is optional on the interim host).
"""

from __future__ import annotations

import hashlib
import logging
import time

import redis.asyncio as redis
from fastapi import Request
from fastapi.responses import JSONResponse

log = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self, url: str, per_minute: int) -> None:
        self._redis = redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=0.5)
        self._limit = per_minute
        self._warned_at = 0.0

    def _key(self, request: Request) -> str:
        auth = request.headers.get("authorization")
        ident = (
            hashlib.sha256(auth.encode()).hexdigest()[:24] if auth else (request.client.host if request.client else "?")
        )
        return f"acf:rl:{ident}:{int(time.time() // 60)}"

    async def check(self, request: Request) -> JSONResponse | None:
        if request.url.path.startswith("/health"):
            return None
        key = self._key(request)
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                count, _ = await pipe.incr(key).expire(key, 70).execute()
        except (redis.RedisError, OSError):
            if time.time() - self._warned_at > 60:
                log.warning("rate limiter unavailable; failing open")
                self._warned_at = time.time()
            return None
        if int(count) > self._limit:
            retry = 60 - int(time.time() % 60)
            return JSONResponse(
                {
                    "type": "https://errors.agentic-cloud-modernization.com/rate_limited",
                    "title": "Too many requests",
                    "status": 429,
                    "code": "rate_limited",
                    "detail": f"Limit is {self._limit} requests per minute",
                },
                status_code=429,
                media_type="application/problem+json",
                headers={"Retry-After": str(retry)},
            )
        return None

    async def healthy(self) -> bool:
        try:
            return bool(await self._redis.ping())
        except (redis.RedisError, OSError):
            return False

    async def close(self) -> None:
        await self._redis.aclose()
