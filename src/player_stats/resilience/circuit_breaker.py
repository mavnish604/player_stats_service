import time
from enum import Enum
from dataclasses import dataclass, field


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class CircuitBreaker:
    """Per-source circuit breaker with latency and reliability telemetry."""

    name: str
    failure_threshold: int = 3
    recovery_timeout_seconds: float = 120.0

    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    last_failure_time: float = 0.0
    total_calls: int = 0
    total_failures: int = 0
    total_successes: int = 0
    last_error: str | None = None
    _latency_sum_ms: float = field(default=0.0, repr=False)

    def allow_request(self) -> bool:
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.OPEN:
            elapsed = time.monotonic() - self.last_failure_time
            if elapsed >= self.recovery_timeout_seconds:
                self.state = CircuitState.HALF_OPEN
                return True
            return False
        # HALF_OPEN: allow probe
        return True

    def record_success(self, latency_ms: float) -> None:
        self.total_calls += 1
        self.total_successes += 1
        self._latency_sum_ms += latency_ms
        self.consecutive_failures = 0
        self.last_error = None
        self.state = CircuitState.CLOSED

    def record_failure(self, error: str, latency_ms: float = 0.0) -> None:
        self.total_calls += 1
        self.total_failures += 1
        self._latency_sum_ms += latency_ms
        self.consecutive_failures += 1
        self.last_failure_time = time.monotonic()
        self.last_error = error

        if self.state == CircuitState.HALF_OPEN or self.consecutive_failures >= self.failure_threshold:
            self.state = CircuitState.OPEN

    def reset(self) -> None:
        self.state = CircuitState.CLOSED
        self.consecutive_failures = 0
        self.last_error = None

    def status_dict(self) -> dict:
        avg_latency = (
            round(self._latency_sum_ms / self.total_calls, 2) if self.total_calls > 0 else 0.0
        )
        success_rate = (
            round((self.total_successes / self.total_calls) * 100.0, 2)
            if self.total_calls > 0
            else 100.0
        )
        return {
            "source": self.name,
            "state": self.state.value,
            "consecutive_failures": self.consecutive_failures,
            "total_calls": self.total_calls,
            "total_successes": self.total_successes,
            "total_failures": self.total_failures,
            "success_rate_pct": success_rate,
            "avg_latency_ms": avg_latency,
            "last_error": self.last_error,
        }
