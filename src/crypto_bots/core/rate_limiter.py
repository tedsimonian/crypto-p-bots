"""Rate limiter for Polymarket API endpoints using sliding window algorithm."""

from collections import deque
import time
import threading


class RateLimiter:
    """Thread-safe rate limiter using sliding window algorithm.

    Tracks request timestamps in a deque and enforces rate limits by:
    - Removing timestamps outside the window
    - Blocking (wait_if_needed) or rejecting (try_acquire) when at limit
    """

    def __init__(self, max_requests: int, window_seconds: float):
        """Initialize rate limiter.

        Args:
            max_requests: Maximum number of requests allowed in the window
            window_seconds: Time window in seconds
        """
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.requests = deque()
        self.lock = threading.Lock()

    def wait_if_needed(self) -> None:
        """Block until a request is allowed, then record it.

        Removes old timestamps outside the window, sleeps if at limit,
        then adds current timestamp to the deque.
        """
        with self.lock:
            now = time.time()

            # Remove timestamps outside the window
            while self.requests and self.requests[0] < now - self.window_seconds:
                self.requests.popleft()

            # If at limit, sleep until oldest request expires
            if len(self.requests) >= self.max_requests:
                sleep_time = self.requests[0] + self.window_seconds - now
                if sleep_time > 0:
                    # Release lock while sleeping to allow other threads
                    self.lock.release()
                    time.sleep(sleep_time)
                    self.lock.acquire()
                    now = time.time()

            # Add current request timestamp
            self.requests.append(now)

    def try_acquire(self) -> bool:
        """Non-blocking attempt to acquire a request slot.

        Returns:
            True if request allowed (timestamp added), False if at limit
        """
        with self.lock:
            now = time.time()

            # Remove timestamps outside the window
            while self.requests and self.requests[0] < now - self.window_seconds:
                self.requests.popleft()

            # Check if we can acquire
            if len(self.requests) < self.max_requests:
                self.requests.append(now)
                return True
            return False


# Pre-configured limiters for Polymarket APIs
# Conservative limits: 1/30th of actual limits to avoid bot detection

# CLOB API general endpoint: 9,000 req/10s → 300 req/10s
CLOB_LIMITER = RateLimiter(max_requests=300, window_seconds=10)

# Gamma API /events endpoint: 500 req/10s → 40 req/10s (conservative)
GAMMA_LIMITER = RateLimiter(max_requests=40, window_seconds=10)

# CLOB /order endpoint: 3,500 req/10s burst → 200 req/10s (conservative)
ORDER_LIMITER = RateLimiter(max_requests=200, window_seconds=10)
