import asyncio
import time
from collections import deque
from dataclasses import dataclass

from fastapi import HTTPException, Request, status


@dataclass
class RateLimiter:
    """Sliding window per process. Each replica enforces its own limit."""

    limit: int
    window_seconds: int

    def __post_init__(self):
        self._events: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()

    async def check(self, key: str) -> int | None:
        now = time.monotonic()
        async with self._lock:
            events = self._events.setdefault(key, deque())
            while events and events[0] <= now - self.window_seconds:
                events.popleft()
            if len(events) >= self.limit:
                return max(1, int(events[0] + self.window_seconds - now))
            events.append(now)
            return None


async def enforce_rate_limit(request: Request, client_id: str, sender_key: str) -> None:
    # Keyed by the authenticated client, not by IP: a forwarded-for header must not
    # let a caller open a fresh window, and every caller is an internal service.
    limiter: RateLimiter = request.app.state.rate_limiter
    retry_after = await limiter.check(f"{client_id}:{sender_key}")
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "RATE_LIMITED", "message": "Límite de solicitudes excedido."},
            headers={"Retry-After": str(retry_after)},
        )
