import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable


class RateLimitExceededError(RuntimeError):
    """Raised when requests in a sliding window exceed configured quota (HTTP 429)."""

    def __init__(self, *, bucket: str, retry_after_seconds: int) -> None:
        self.bucket = bucket
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"Rate limit exceeded for {bucket}; retry in {retry_after_seconds}s.")


class SlidingWindowRateLimiter:
    """In-memory sliding-window rate limiter keyed by endpoint bucket and principal/IP.

    Note: In-memory storage protects single-process deployments and local SQLite instances;
    multi-worker production topologies must front this with shared Redis counters.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._clock = clock or time.monotonic
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check_and_record(
        self,
        *,
        bucket: str,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> None:
        """Record request if within sliding window quota, or raise ``RateLimitExceededError``."""
        now = self._clock()
        cutoff = now - float(window_seconds)
        composite = (bucket, key)
        with self._lock:
            queue = self._events[composite]
            while queue and queue[0] <= cutoff:
                queue.popleft()
            if len(queue) >= limit:
                retry_after = max(1, int(window_seconds - (now - queue[0])) + 1)
                raise RateLimitExceededError(bucket=bucket, retry_after_seconds=retry_after)
            queue.append(now)

    def reset(self) -> None:
        """Clear rate limiter windows explicitly (used across isolated test harnesses)."""
        with self._lock:
            self._events.clear()
