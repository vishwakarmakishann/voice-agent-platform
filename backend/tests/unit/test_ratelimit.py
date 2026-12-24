from __future__ import annotations

import pytest
from fastapi import HTTPException

from voice_platform.api.ratelimit import RateLimiter


def test_blocks_after_limit_per_key() -> None:
    limiter = RateLimiter(limit=2)
    limiter.check("a")
    limiter.check("a")
    with pytest.raises(HTTPException) as exc:
        limiter.check("a")
    assert exc.value.status_code == 429
    limiter.check("b")  # other keys are independent


def test_window_expiry() -> None:
    limiter = RateLimiter(limit=1, window_seconds=0.0)
    limiter.check("a")
    limiter.check("a")
