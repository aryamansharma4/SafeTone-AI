"""API security: sliding-window rate limiting and optional API key authentication."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import Header, HTTPException, Request, status

from src.config import get_settings


class InMemoryRateLimiter:
    """Per-client sliding-window rate limiter."""

    def __init__(self, max_requests_per_minute: int) -> None:
        self.limit = max(1, max_requests_per_minute)
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, client_key: str) -> None:
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            bucket = self._buckets[client_key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="API rate limit exceeded. Please retry shortly.",
                )
            bucket.append(now)


_rate_limiter = InMemoryRateLimiter(get_settings().api_rate_limit_per_min)


def enforce_rate_limit(request: Request) -> None:
    """FastAPI dependency enforcing per-IP rate limits."""
    client_ip = request.client.host if request.client else "unknown"
    _rate_limiter.check(client_ip)


def verify_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Optional API key guard when API_AUTH_KEY is configured."""
    expected = get_settings().api_auth_key
    if expected and x_api_key != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key.",
        )
