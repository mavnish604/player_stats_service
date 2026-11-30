import asyncio
import time
from collections import deque


class SlidingWindowRateLimiter:
    """Async sliding-window rate limiter to protect upstream sources from 429 bans."""

    def __init__(self, max_requests: int, window_seconds: float = 60.0) -> None:
        self.max_requests = max(1, max_requests)
        self.window_seconds = window_seconds
        self._timestamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                cutoff = now - self.window_seconds
                while self._timestamps and self._timestamps[0] <= cutoff:
                    self._timestamps.popleft()

                if len(self._timestamps) < self.max_requests:
                    self._timestamps.append(now)
                    return

                wait_time = (self._timestamps[0] + self.window_seconds) - now

            await asyncio.sleep(max(0.05, wait_time))
