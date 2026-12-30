"""Small in-process sliding-window rate limiter for local auth endpoints.

Limits are per client IP (and per IP + email for failed logins) so a single
client cannot brute-force credentials or flood account creation, while other
users and existing sessions remain unaffected.
"""

import math
import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    def __init__(self, max_requests: int, window_seconds: float):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[object, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, bucket: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def check(self, key: object) -> float | None:
        """Return seconds until a slot opens if blocked, otherwise None."""
        now = time.monotonic()
        with self._lock:
            bucket = self._hits[key]
            self._prune(bucket, now)
            if len(bucket) < self.max_requests:
                return None
            return max(1.0, bucket[0] + self.window_seconds - now)

    def record(self, key: object) -> None:
        now = time.monotonic()
        with self._lock:
            bucket = self._hits[key]
            self._prune(bucket, now)
            bucket.append(now)

    def hit(self, key: object) -> float | None:
        """Check and record an attempt atomically; return retry-after if blocked."""
        now = time.monotonic()
        with self._lock:
            bucket = self._hits[key]
            self._prune(bucket, now)
            if len(bucket) >= self.max_requests:
                return max(1.0, bucket[0] + self.window_seconds - now)
            bucket.append(now)
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def client_ip(request) -> str:
    return request.client.host if request.client else "unknown"


def retry_after_headers(retry_after: float) -> dict[str, str]:
    return {"Retry-After": str(math.ceil(retry_after))}
