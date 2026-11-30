import asyncio
import time

import pytest

from player_stats.resilience.cache import MatchCache
from player_stats.resilience.circuit_breaker import CircuitBreaker, CircuitState
from player_stats.resilience.rate_limiter import SlidingWindowRateLimiter


def test_circuit_breaker_lifecycle():
    cb = CircuitBreaker(name="test_src", failure_threshold=2, recovery_timeout_seconds=0.05)
    assert cb.state == CircuitState.CLOSED
    assert cb.allow_request() is True

    cb.record_failure("timeout", 100.0)
    assert cb.state == CircuitState.CLOSED
    cb.record_failure("503", 100.0)
    assert cb.state == CircuitState.OPEN
    assert cb.allow_request() is False

    time.sleep(0.06)
    assert cb.allow_request() is True
    assert cb.state == CircuitState.HALF_OPEN

    cb.record_success(45.0)
    assert cb.state == CircuitState.CLOSED
    assert cb.consecutive_failures == 0


@pytest.mark.asyncio
async def test_rate_limiter_allows_burst():
    rl = SlidingWindowRateLimiter(max_requests=3, window_seconds=1.0)
    await rl.acquire()
    await rl.acquire()
    await rl.acquire()
    assert len(rl._timestamps) == 3


@pytest.mark.asyncio
async def test_cache_fresh_and_stale_fallback(tmp_path):
    db_file = str(tmp_path / "test_cache.db")
    cache = MatchCache(db_path=db_file, max_memory_items=10)

    await cache.set("k1", {"hello": "world"}, ttl_seconds=60)
    data, stale = await cache.get("k1", allow_stale=False)
    assert data == {"hello": "world"}
    assert stale is False

    # Write already-expired entry
    await cache.set("k_expired", {"old": True}, ttl_seconds=-1)
    data_fresh, _ = await cache.get("k_expired", allow_stale=False)
    assert data_fresh is None

    data_stale, is_stale = await cache.get("k_expired", allow_stale=True)
    assert data_stale == {"old": True}
    assert is_stale is True
