"""In-memory sliding-window rate limiter.

Per API process. With several API replicas the effective limit is multiplied by the replica count;
move to a shared store (Postgres or Redis) if that ever matters. See docs/roadmap.md.
"""

from __future__ import annotations

import time
from collections import deque

from fastapi import HTTPException, status

_MAX_KEYS = 10_000


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float = 60.0) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = {}

    def check(self, key: str) -> None:
        now = time.monotonic()
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many requests, try again shortly",
                headers={"Retry-After": str(int(self.window))},
            )
        hits.append(now)
        if len(self._hits) > _MAX_KEYS:
            self._evict(now)

    def _evict(self, now: float) -> None:
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= now - self.window]:
            del self._hits[key]
