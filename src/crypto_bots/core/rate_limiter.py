"""Rate limiter for Polymarket API endpoints.

Supports both simple sliding-window limits and dual-window limits
(burst + sustained) matching Polymarket's actual rate limit structure.
"""

from collections import deque
import time
import threading


class RateLimiter:
    """Thread-safe rate limiter using sliding window algorithm."""

    def __init__(self, max_requests: int, window_seconds: float):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.requests: deque[float] = deque()
        self.lock = threading.Lock()

    def wait_if_needed(self) -> None:
        with self.lock:
            now = time.time()

            while self.requests and self.requests[0] < now - self.window_seconds:
                self.requests.popleft()

            if len(self.requests) >= self.max_requests:
                sleep_time = self.requests[0] + self.window_seconds - now
                if sleep_time > 0:
                    self.lock.release()
                    time.sleep(sleep_time)
                    self.lock.acquire()
                    now = time.time()

            self.requests.append(now)

    def try_acquire(self) -> bool:
        with self.lock:
            now = time.time()

            while self.requests and self.requests[0] < now - self.window_seconds:
                self.requests.popleft()

            if len(self.requests) < self.max_requests:
                self.requests.append(now)
                return True
            return False


class DualWindowRateLimiter:
    """Rate limiter with separate burst (short) and sustained (long) windows.

    Polymarket trading endpoints enforce both:
      - Burst:     e.g. 3,500 req / 10s  (short spikes allowed)
      - Sustained: e.g. 36,000 req / 10min (longer-term average)

    A request is only allowed when BOTH windows have capacity.
    """

    def __init__(
        self,
        burst_max: int,
        burst_window_s: float,
        sustained_max: int,
        sustained_window_s: float,
    ):
        self._burst = RateLimiter(burst_max, burst_window_s)
        self._sustained = RateLimiter(sustained_max, sustained_window_s)

    def wait_if_needed(self) -> None:
        self._sustained.wait_if_needed()
        self._burst.wait_if_needed()

    def try_acquire(self) -> bool:
        if not self._sustained.try_acquire():
            return False
        if not self._burst.try_acquire():
            return False
        return True


# ---------------------------------------------------------------------------
# Pre-configured limiters matching Polymarket's documented rate limits.
#
# We apply a conservative safety margin (~50% of actual) to avoid triggering
# Cloudflare throttling while still being much more generous than the
# previous blanket 200 req/10s for ALL endpoints.
# ---------------------------------------------------------------------------

# CLOB POST /order — burst: 3,500/10s, sustained: 36,000/10min
ORDER_LIMITER = DualWindowRateLimiter(
    burst_max=1500,
    burst_window_s=10,
    sustained_max=18000,
    sustained_window_s=600,
)

# CLOB DELETE /order — burst: 3,000/10s, sustained: 30,000/10min
CANCEL_LIMITER = DualWindowRateLimiter(
    burst_max=1500,
    burst_window_s=10,
    sustained_max=15000,
    sustained_window_s=600,
)

# CLOB GET /book, /price, /midpoint — 1,500/10s
BOOK_LIMITER = RateLimiter(max_requests=750, window_seconds=10)

# CLOB GET balance allowance — 200/10s
BALANCE_LIMITER = RateLimiter(max_requests=100, window_seconds=10)

# Gamma API /events, /markets — 500/10s (conservative for discovery)
GAMMA_LIMITER = RateLimiter(max_requests=40, window_seconds=10)
