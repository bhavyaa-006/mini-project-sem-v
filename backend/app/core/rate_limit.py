from collections import defaultdict, deque
import threading
import time
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address, default_limits=["200/minute"])


class SlidingWindowUserLimiter:
    """In-memory per-user sliding window limiter keyed solely by opaque user ID."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, user_key: str, *, limit: int, window_seconds: float = 60.0) -> bool:
        """Record a request for user_key and return True if within quota."""
        if limit <= 0:
            return True
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[user_key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True

    def reset(self) -> None:
        """Clear recorded request timestamps (intended for test isolation)."""
        with self._lock:
            self._hits.clear()


scan_user_limiter = SlidingWindowUserLimiter()
alternatives_user_limiter = SlidingWindowUserLimiter()
name_search_user_limiter = SlidingWindowUserLimiter()
