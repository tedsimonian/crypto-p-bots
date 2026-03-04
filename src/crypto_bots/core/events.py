"""Thread-safe event bus for real-time price-driven evaluation.

Replaces the 10-second polling loop with an event-driven architecture.
WebSocket feed threads push PriceEvents; the bot's evaluation loop
consumes them via ``get()``.

Throttling: at most one evaluation per ``MIN_EVAL_INTERVAL`` (500 ms).
Significance filters in ``push()`` suppress noise so only meaningful
price changes wake the evaluation loop.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from queue import Empty, Queue
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class PriceEvent:
    """A single price-update event pushed by a WS feed thread.

    Attributes:
        source: Origin identifier — one of ``"btc_price"``,
            ``"token_price"``, ``"orderbook"``, or ``"trade"``.
        timestamp: ``time.monotonic()`` at event creation.
        data: Source-specific payload dict.
    """

    source: str
    timestamp: float
    data: dict[str, Any] = field(default_factory=dict)


class EventBus:
    """Thread-safe event queue connecting WS feeds to the bot loop.

    Feed threads call :meth:`push` (non-blocking).  The bot loop calls
    :meth:`get` which blocks until an event arrives or *timeout* elapses.

    Significance filters prevent flooding:
      - BTC price: only pushed when changed >0.01 % from last pushed value.
      - Token price: only pushed when changed >$0.005 from last pushed value.
      - Orderbook / trade: always pushed (infrequent by nature).

    Throttle:
      After the bot processes an event it calls :meth:`should_evaluate`.
      If fewer than ``MIN_EVAL_INTERVAL`` seconds have elapsed since the
      last evaluation, the caller should skip evaluation and drain stale
      events via :meth:`drain`.
    """

    MIN_EVAL_INTERVAL: float = 0.5  # max 2 evals per second

    def __init__(self) -> None:
        self._queue: Queue[PriceEvent] = Queue()
        self._lock = threading.Lock()
        self._last_eval_time: float = 0.0

        # Significance tracking — last *pushed* values per source
        self._last_btc_price: float = 0.0
        self._last_token_price_up: float = 0.0
        self._last_token_price_dn: float = 0.0

    # ------------------------------------------------------------------ #
    # Producer API (called from WS feed threads)
    # ------------------------------------------------------------------ #

    def push(self, event: PriceEvent) -> None:
        """Enqueue *event* if it passes the significance filter.

        Safe to call from any thread.  Never blocks (queue is unbounded).
        """
        if not self._is_significant(event):
            return
        self._queue.put_nowait(event)

    # ------------------------------------------------------------------ #
    # Consumer API (called from bot evaluation loop)
    # ------------------------------------------------------------------ #

    def get(self, timeout: float = 1.0) -> PriceEvent | None:
        """Block until an event is available or *timeout* seconds elapse.

        Returns ``None`` on timeout (acts as a heartbeat so the bot can
        check market-close, refresh dashboard, etc.).
        """
        try:
            return self._queue.get(timeout=timeout)
        except Empty:
            return None

    def should_evaluate(self) -> bool:
        """Return ``True`` if enough time has passed since the last eval.

        Call this *after* :meth:`get` returns an event.  If it returns
        ``False``, drain the queue and wait for the next event.
        """
        now = time.monotonic()
        with self._lock:
            if now - self._last_eval_time < self.MIN_EVAL_INTERVAL:
                return False
            self._last_eval_time = now
            return True

    def drain(self) -> int:
        """Discard all queued events.  Returns the number discarded.

        Use after processing when ``should_evaluate()`` returns ``False``
        to prevent stale events from piling up.
        """
        count = 0
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
                count += 1
            except Empty:
                break
        return count

    @property
    def qsize(self) -> int:
        """Approximate number of queued events."""
        return self._queue.qsize()

    # ------------------------------------------------------------------ #
    # Significance filters
    # ------------------------------------------------------------------ #

    def _is_significant(self, event: PriceEvent) -> bool:
        """Return ``True`` if *event* represents a meaningful change."""
        source = event.source

        if source == "btc_price":
            price = event.data.get("price", 0.0)
            if price <= 0:
                return False
            if self._last_btc_price <= 0:
                self._last_btc_price = price
                return True
            change_pct = abs(price - self._last_btc_price) / self._last_btc_price
            if change_pct < 0.0001:  # < 0.01 %
                return False
            self._last_btc_price = price
            return True

        if source == "token_price":
            # Check both UP and DN changes; push if either moved enough.
            data = event.data
            up = data.get("up_price", 0.0)
            dn = data.get("dn_price", 0.0)

            up_changed = up > 0 and abs(up - self._last_token_price_up) >= 0.005
            dn_changed = dn > 0 and abs(dn - self._last_token_price_dn) >= 0.005

            if not up_changed and not dn_changed:
                return False

            if up_changed:
                self._last_token_price_up = up
            if dn_changed:
                self._last_token_price_dn = dn
            return True

        # Orderbook snapshots and trades are infrequent — always significant.
        if source in ("orderbook", "trade"):
            return True

        # Unknown source — let it through.
        return True
