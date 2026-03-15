"""Polymarket CLOB WebSocket feed for real-time token prices and orderbook data.

Connects to the Market Channel at:
    wss://ws-subscriptions-clob.polymarket.com/ws/market

Subscribes by asset (token) IDs and receives:
    - ``book``           : Full orderbook snapshot on subscribe and after trades
    - ``price_change``   : Individual price level updates (order placed/cancelled)
    - ``best_bid_ask``   : Best bid/ask price changes (needs custom_feature_enabled)
    - ``last_trade_price``: Trade executions with price/size/side

Thread-safe — all public getters acquire the internal lock before reading.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable, Optional

import websocket  # websocket-client
from crypto_bots.core.utils import safe_float

if TYPE_CHECKING:
    from crypto_bots.analysis.trade_logger import TradeLogger

logger = logging.getLogger(__name__)

_WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
_PING_INTERVAL = 9  # seconds — server expects PING every 10s


class PolymarketFeed:
    """Real-time Polymarket market data via WebSocket.

    Usage::

        feed = PolymarketFeed()
        feed.subscribe(token_id_yes="abc123", token_id_no="def456")
        feed.start()

        # Later …
        up = feed.get_up_price()
        dn = feed.get_down_price()
        book = feed.get_orderbook()

        feed.stop()
    """

    def __init__(self, *, trade_logger: TradeLogger | None = None) -> None:
        self._lock = threading.Lock()
        self._ws: websocket.WebSocketApp | None = None
        self._thread: threading.Thread | None = None
        self._ping_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._reconnect_count: int = 0
        self._rate_limited: bool = False
        self._initial_subscribe_sent: bool = False  # track if first subscribe done
        # Token IDs for the current market
        self._token_id_yes: str = ""
        self._token_id_no: str = ""

        # Subscription state tracking — detect silent subscribe failures
        self._subscribe_pending: bool = False
        self._subscribe_sent_at: float = 0.0  # monotonic timestamp

        # Latest prices — updated on every best_bid_ask / price_change / book
        self._best_bid_yes: float = 0.0
        self._best_ask_yes: float = 0.0
        self._best_bid_no: float = 0.0
        self._best_ask_no: float = 0.0

        # Full orderbook — replaced on ``book`` events
        self._book_bids: list[dict[str, str]] = []
        self._book_asks: list[dict[str, str]] = []
        self._book_timestamp: str = ""

        # Last trade info
        self._last_trade_price: float = 0.0
        self._last_trade_side: str = ""
        self._last_trade_size: float = 0.0
        self._last_price_update: float = 0.0  # monotonic timestamp of last price event

        # Last-known-good prices — survive transient zeros / gaps.
        # Never reset to 0; only overwritten by a valid computed price.
        self._last_good_up_price: float = 0.0
        self._last_good_dn_price: float = 0.0

        # Re-subscribe failure tracking — force reconnect after N failures
        self._resubscribe_failures: int = 0
        self._msg_count: int = 0  # total WS messages received (diagnostic)

        # Optional callback fired on price/book updates (outside the lock).
        # Signature: callback(event_type: str, data: dict) -> None
        self.on_price_update: Optional[Callable[[str, dict[str, Any]], None]] = None

        # Optional trade logger for persisting orderbook snapshots
        self.trade_logger = trade_logger

        self._callback_errors: int = 0
        self._ws_errors: int = 0

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def subscribe(self, token_id_yes: str, token_id_no: str) -> None:
        """Set the asset IDs to subscribe to.

        Call *before* ``start()`` for initial subscription, or call while
        running to dynamically switch markets (will unsubscribe old +
        subscribe new).
        """
        old_yes = self._token_id_yes
        old_no = self._token_id_no

        with self._lock:
            self._token_id_yes = token_id_yes
            self._token_id_no = token_id_no
            # Reset cached data for fresh market
            self._best_bid_yes = 0.0
            self._best_ask_yes = 0.0
            self._best_bid_no = 0.0
            self._best_ask_no = 0.0
            self._book_bids = []
            self._book_asks = []
            self._last_trade_price = 0.0
            self._last_price_update = 0.0

        # Dynamic re-subscription if already connected
        if self._ws is not None and self._ws.sock and self._ws.sock.connected:
            # Unsubscribe from old tokens first (if any)
            old_ids = [i for i in [old_yes, old_no] if i]
            if old_ids:
                self._send_unsubscribe(old_ids)
            # Subscribe to new tokens using the correct format
            self._send_subscribe([token_id_yes, token_id_no])
            self._subscribe_pending = False
            self._subscribe_sent_at = time.monotonic()
        else:
            # WS not connected — mark as pending so ensure_subscribed() can retry
            self._subscribe_pending = True
            logger.warning(
                "Polymarket WS not connected during subscribe for %s / %s — "
                "subscription is pending and will be sent when connection is available",
                token_id_yes[:16],
                token_id_no[:16],
            )

    def unsubscribe(self, asset_ids: list[str]) -> None:
        """Unsubscribe from the given asset IDs and clear cached data.

        Use this when rotating away from a market without immediately
        subscribing to a new one.  Unlike ``subscribe()``, this does NOT
        send a follow-up subscribe message for empty token IDs.
        """
        # Send unsubscribe over WS if connected
        ws_up = (
            self._ws is not None
            and self._ws.sock is not None
            and self._ws.sock.connected
        )
        valid_ids = [i for i in asset_ids if i]
        if ws_up and valid_ids:
            self._send_unsubscribe(valid_ids)

        with self._lock:
            self._token_id_yes = ""
            self._token_id_no = ""
            self._best_bid_yes = 0.0
            self._best_ask_yes = 0.0
            self._best_bid_no = 0.0
            self._best_ask_no = 0.0
            self._book_bids = []
            self._book_asks = []
            self._last_trade_price = 0.0
            self._last_price_update = 0.0

        self._subscribe_pending = False
        self._subscribe_sent_at = 0.0

    def ensure_subscribed(self) -> bool:
        """Verify the WS subscription is active; retry if pending or stale.

        Call this periodically from the trading loop to catch silent
        subscribe failures.  Returns True if the subscription appears
        healthy, False if a re-subscribe was attempted.
        """
        yes_id = self._token_id_yes
        no_id = self._token_id_no
        if not yes_id and not no_id:
            return True  # nothing to subscribe to

        ws_up = (
            self._ws is not None
            and self._ws.sock is not None
            and self._ws.sock.connected
        )

        # Case 1: Subscribe was pending because WS wasn't connected
        if self._subscribe_pending and ws_up:
            logger.info("Polymarket WS now connected — sending pending subscription")
            self._send_subscribe([yes_id, no_id])
            self._subscribe_pending = False
            self._subscribe_sent_at = time.monotonic()
            return False

        # Case 2: Subscribe was sent but no data arrived within 10 seconds
        if not self._subscribe_pending and self._subscribe_sent_at > 0 and ws_up:
            elapsed = time.monotonic() - self._subscribe_sent_at
            age = self.price_data_age()
            if elapsed > 10.0 and age > 10.0:
                self._resubscribe_failures += 1
                if self._resubscribe_failures >= 2:
                    logger.warning(
                        "Subscription dead after re-subscribe attempt — "
                        "forcing full WS reconnect"
                    )
                    self._resubscribe_failures = 0
                    self.force_reconnect()
                    return False
                logger.warning(
                    "No price data %0.fs after subscribe — re-subscribing "
                    "(attempt %d, reconnect on next failure)",
                    elapsed,
                    self._resubscribe_failures,
                )
                self._send_subscribe([yes_id, no_id])
                self._subscribe_sent_at = time.monotonic()
                return False

        return True

    def force_reconnect(self) -> None:
        """Force a WebSocket reconnect by closing the current connection.

        The ``_run_ws`` reconnect loop will automatically re-establish
        the connection and ``_on_open`` will re-subscribe to current tokens.
        """
        logger.warning("Forcing Polymarket WS reconnect to recover stale connection")
        self._subscribe_pending = True  # so _on_open re-subscribes
        self._initial_subscribe_sent = False  # reset for fresh connection
        self._resubscribe_failures = 0
        if self._ws is not None:
            try:
                self._ws.close()
            except Exception:
                logger.debug("WS close failed during forced reconnect", exc_info=True)

    def get_subscribed_tokens(self) -> tuple[str, str]:
        """Return the currently subscribed (token_id_yes, token_id_no)."""
        with self._lock:
            return self._token_id_yes, self._token_id_no

    def start(self) -> None:
        """Open the WebSocket connection in a background thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._ws = websocket.WebSocketApp(
            _WS_URL,
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close,
        )
        self._thread = threading.Thread(target=self._run_ws, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Close the WebSocket connection and stop background threads."""
        self._stop_event.set()
        if self._ws is not None:
            try:
                self._ws.close()
            except Exception:
                logger.debug("WS close failed during shutdown", exc_info=True)
            self._ws = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        if self._ping_thread is not None:
            self._ping_thread.join(timeout=5)
            self._ping_thread = None

    def get_up_price(self) -> float:
        """Midpoint price for the YES (UP) token."""
        with self._lock:
            price = 0.0
            if self._best_bid_yes > 0 and self._best_ask_yes > 0:
                price = (self._best_bid_yes + self._best_ask_yes) / 2
            elif self._best_ask_yes > 0:
                price = self._best_ask_yes
            elif self._best_bid_yes > 0:
                price = self._best_bid_yes
            if price > 0:
                self._last_good_up_price = price
                return price
            return self._last_good_up_price

    def get_down_price(self) -> float:
        """Midpoint price for the NO (DOWN) token."""
        with self._lock:
            price = 0.0
            if self._best_bid_no > 0 and self._best_ask_no > 0:
                price = (self._best_bid_no + self._best_ask_no) / 2
            elif self._best_ask_no > 0:
                price = self._best_ask_no
            elif self._best_bid_no > 0:
                price = self._best_bid_no
            if price > 0:
                self._last_good_dn_price = price
                return price
            return self._last_good_dn_price

    def price_data_age(self) -> float:
        """Seconds since the last price update from the WebSocket.

        Returns ``float('inf')`` if no price data has ever been received.
        """
        with self._lock:
            if self._last_price_update <= 0:
                return float("inf")
            return time.monotonic() - self._last_price_update

    def get_best_bid_ask_yes(self) -> tuple[float, float]:
        """Return ``(best_bid, best_ask)`` for the YES token."""
        with self._lock:
            return self._best_bid_yes, self._best_ask_yes

    def get_best_bid_ask_no(self) -> tuple[float, float]:
        """Return ``(best_bid, best_ask)`` for the NO token."""
        with self._lock:
            return self._best_bid_no, self._best_ask_no

    def get_orderbook(self) -> dict[str, Any]:
        """Return the latest full orderbook snapshot."""
        with self._lock:
            return {
                "bids": list(self._book_bids),
                "asks": list(self._book_asks),
                "timestamp": self._book_timestamp,
            }

    def get_last_trade(self) -> dict[str, float | str]:
        """Return the last trade price/side/size."""
        with self._lock:
            return {
                "price": self._last_trade_price,
                "side": self._last_trade_side,
                "size": self._last_trade_size,
            }

    @property
    def is_connected(self) -> bool:
        return (
            self._ws is not None
            and self._ws.sock is not None
            and self._ws.sock.connected
        )

    # ------------------------------------------------------------------ #
    # WebSocket lifecycle
    # ------------------------------------------------------------------ #

    def _run_ws(self) -> None:
        """Run the WebSocket with auto-reconnect."""
        while not self._stop_event.is_set():
            try:
                if self._ws is not None:
                    self._ws.run_forever(
                        ping_interval=0,  # we send our own PING
                        ping_timeout=None,
                    )
            except Exception as exc:
                self._ws_errors += 1
                logger.warning(
                    "Polymarket WS error (total: %d): %s", self._ws_errors, exc
                )
            if self._stop_event.is_set():
                break
            if self._rate_limited:
                backoff = 60
                self._rate_limited = False
                logger.warning(
                    "Polymarket WS rate-limited (429), backing off %ds", backoff
                )
            else:
                backoff = min(30, 3 * (2**self._reconnect_count))
            self._reconnect_count += 1
            logger.info("Polymarket WS reconnecting in %ds\u2026", backoff)
            time.sleep(backoff)
            # Rebuild the app for a clean reconnect
            self._ws = websocket.WebSocketApp(
                _WS_URL,
                on_open=self._on_open,
                on_message=self._on_message,
                on_error=self._on_error,
                on_close=self._on_close,
            )

    def _on_open(self, ws: websocket.WebSocketApp) -> None:
        logger.info("Polymarket WS connected")
        self._initial_subscribe_sent = False  # fresh connection
        ids = [self._token_id_yes, self._token_id_no]
        ids = [i for i in ids if i]
        if ids:
            self._send_subscribe(ids)
            self._subscribe_pending = False
            self._subscribe_sent_at = time.monotonic()
        self._reconnect_count = 0
        self._rate_limited = False
        # Start heartbeat thread
        self._ping_thread = threading.Thread(target=self._ping_loop, daemon=True)
        self._ping_thread.start()

    def _on_message(self, ws: websocket.WebSocketApp, message: str) -> None:
        self._msg_count += 1
        if message == "PONG":
            return
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            logger.warning("WS received non-JSON message: %s", message[:200])
            return
        # The server sometimes sends an array of events.
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    self._dispatch_event(item)
        elif isinstance(data, dict):
            self._dispatch_event(data)

    def _dispatch_event(self, data: dict[str, Any]) -> None:
        """Route a single event dict to the correct handler."""
        event_type = data.get("event_type", "")
        asset_id = data.get("asset_id", "")
        if event_type == "best_bid_ask":
            self._handle_best_bid_ask(data)
        elif event_type == "book":
            self._handle_book(data)
        elif event_type == "price_change":
            self._handle_price_change(data)
        elif event_type == "last_trade_price":
            self._handle_last_trade(data)
        elif event_type in ("new_market", "market_resolved"):
            # Global broadcast events (not specific to our subscription).
            # Only log at debug level to avoid flooding.
            logger.debug(
                "WS global event %s (msgs=%d)",
                event_type,
                self._msg_count,
            )
        else:
            # Log truly unhandled event types when we have no price data yet
            # (helps diagnose why subscriptions appear dead).
            if self._last_price_update <= 0:
                logger.warning(
                    "WS unhandled event_type=%r asset=%s (msgs=%d)",
                    event_type,
                    asset_id[:16],
                    self._msg_count,
                )

    def _on_error(self, ws: websocket.WebSocketApp, error: Exception) -> None:
        if "429" in str(error):
            self._rate_limited = True
        logger.warning("Polymarket WS error: %s", error)

    def _on_close(
        self,
        ws: websocket.WebSocketApp,
        close_status_code: int | None,
        close_msg: str | None,
    ) -> None:
        logger.info("Polymarket WS closed: %s %s", close_status_code, close_msg)

    def _ping_loop(self) -> None:
        """Send PING every 9 seconds to keep the connection alive."""
        while not self._stop_event.is_set():
            if self._ws is not None and self._ws.sock and self._ws.sock.connected:
                try:
                    self._ws.send("PING")
                except Exception:
                    logger.debug(
                        "Ping failed (expected during reconnection)", exc_info=True
                    )
            if self._stop_event.wait(_PING_INTERVAL):
                break

    # ------------------------------------------------------------------ #
    # Subscription helpers
    # ------------------------------------------------------------------ #

    def _send_subscribe(self, asset_ids: list[str]) -> None:
        """Send a subscribe message using the correct format.

        - First subscribe on a fresh connection: initial format with
          ``type: market`` and ``custom_feature_enabled``.
        - Subsequent subscribes (market rotation): update format with
          ``operation: subscribe``.
        """
        if not self._initial_subscribe_sent:
            # Initial subscription on fresh connection
            msg = json.dumps(
                {
                    "assets_ids": asset_ids,
                    "type": "market",
                    "custom_feature_enabled": True,
                }
            )
            self._initial_subscribe_sent = True
        else:
            # Dynamic subscription update on existing connection
            msg = json.dumps(
                {
                    "operation": "subscribe",
                    "assets_ids": asset_ids,
                }
            )
        try:
            if self._ws is not None:
                self._ws.send(msg)
                logger.info("Subscribed to assets: %s", asset_ids[:2])
        except Exception as exc:
            self._ws_errors += 1
            logger.warning(
                "Failed to send subscribe (total WS errors: %d): %s",
                self._ws_errors,
                exc,
            )

    def _send_unsubscribe(self, asset_ids: list[str]) -> None:
        """Send an unsubscribe message for the given asset IDs.

        Uses the update subscription format per the Polymarket AsyncAPI spec:
        ``{"operation": "unsubscribe", "assets_ids": [...]}``
        """
        if not asset_ids:
            return
        msg = json.dumps(
            {
                "operation": "unsubscribe",
                "assets_ids": asset_ids,
            }
        )
        try:
            if self._ws is not None:
                self._ws.send(msg)
                logger.info("Unsubscribed from assets: %s", [a[:16] for a in asset_ids])
        except Exception as exc:
            self._ws_errors += 1
            logger.warning(
                "Failed to send unsubscribe (total WS errors: %d): %s",
                self._ws_errors,
                exc,
            )

    # ------------------------------------------------------------------ #
    # Message handlers
    # ------------------------------------------------------------------ #

    def _handle_best_bid_ask(self, data: dict[str, Any]) -> None:
        asset_id = data.get("asset_id", "")
        best_bid = safe_float(data.get("best_bid"))
        best_ask = safe_float(data.get("best_ask"))
        with self._lock:
            if asset_id == self._token_id_yes:
                if best_bid > 0:
                    self._best_bid_yes = best_bid
                if best_ask > 0:
                    self._best_ask_yes = best_ask
                self._last_price_update = time.monotonic()
                self._resubscribe_failures = 0
            elif asset_id == self._token_id_no:
                if best_bid > 0:
                    self._best_bid_no = best_bid
                if best_ask > 0:
                    self._best_ask_no = best_ask
                self._last_price_update = time.monotonic()
                self._resubscribe_failures = 0
            elif asset_id == self._token_id_no:
                if best_bid > 0:
                    self._best_bid_no = best_bid
                if best_ask > 0:
                    self._best_ask_no = best_ask
                self._last_price_update = time.monotonic()
                self._resubscribe_failures = 0
                logger.info(
                    "WS best_bid_ask NO: raw bid=%.4f ask=%.4f → stored bid=%.4f ask=%.4f → dn=%.4f",
                    best_bid,
                    best_ask,
                    self._best_bid_no,
                    self._best_ask_no,
                    self._last_good_dn_price,
                )
        # Fire callback outside the lock
        cb = self.on_price_update
        if cb is not None:
            try:
                cb("best_bid_ask", data)
            except Exception:
                self._callback_errors += 1
                logger.exception(
                    "Error in on_price_update callback [best_bid_ask] (total: %d)",
                    self._callback_errors,
                )

    def _handle_book(self, data: dict[str, Any]) -> None:
        asset_id = data.get("asset_id", "")
        bids = data.get("bids", [])
        asks = data.get("asks", [])
        ts = data.get("timestamp", "")

        best_bid = (
            max((safe_float(b["price"]) for b in bids), default=0.0) if bids else 0.0
        )
        best_ask = (
            min(
                (safe_float(a["price"]) for a in asks if safe_float(a["price"]) > 0),
                default=0.0,
            )
            if asks
            else 0.0
        )

        with self._lock:
            if asset_id == self._token_id_yes:
                self._book_bids = bids
                self._book_asks = asks
                self._book_timestamp = ts
                if best_bid > 0:
                    self._best_bid_yes = best_bid
                if best_ask > 0:
                    self._best_ask_yes = best_ask
                self._last_price_update = time.monotonic()
                self._resubscribe_failures = 0
            elif asset_id == self._token_id_no:
                if best_bid > 0:
                    self._best_bid_no = best_bid
                if best_ask > 0:
                    self._best_ask_no = best_ask
                self._last_price_update = time.monotonic()
                self._resubscribe_failures = 0
            elif asset_id == self._token_id_no:
                if best_bid > 0:
                    self._best_bid_no = best_bid
                if best_ask > 0:
                    self._best_ask_no = best_ask
                self._last_price_update = time.monotonic()
                self._resubscribe_failures = 0
                logger.info(
                    "WS book NO: levels=%d/%d best bid=%.4f ask=%.4f → stored bid=%.4f ask=%.4f",
                    len(bids),
                    len(asks),
                    best_bid,
                    best_ask,
                    self._best_bid_no,
                    self._best_ask_no,
                )
        # Fire callback outside the lock
        cb = self.on_price_update
        if cb is not None:
            try:
                cb("book", data)
            except Exception:
                self._callback_errors += 1
                logger.exception(
                    "Error in on_price_update callback [book] (total: %d)",
                    self._callback_errors,
                )

        # Log full orderbook snapshot to SQLite (fire-and-forget)
        if self.trade_logger:
            try:
                snap_bids = data.get("bids", [])[:10]
                snap_asks = data.get("asks", [])[:10]
                tick_id = int(time.time() * 1000)
                for i in range(max(len(snap_bids), len(snap_asks))):
                    self.trade_logger.log_orderbook_snapshot(
                        tick_id=tick_id,
                        level=i + 1,
                        bid_price=float(snap_bids[i]["price"])
                        if i < len(snap_bids)
                        else 0.0,
                        bid_size=float(snap_bids[i]["size"])
                        if i < len(snap_bids)
                        else 0.0,
                        ask_price=float(snap_asks[i]["price"])
                        if i < len(snap_asks)
                        else 0.0,
                        ask_size=float(snap_asks[i]["size"])
                        if i < len(snap_asks)
                        else 0.0,
                    )
            except Exception:
                logger.debug("Orderbook snapshot logging failed", exc_info=True)

    def _handle_price_change(self, data: dict[str, Any]) -> None:
        changes = data.get("price_changes", [])
        with self._lock:
            for change in changes:
                asset_id = change.get("asset_id", "")
                best_bid = safe_float(change.get("best_bid"))
                best_ask = safe_float(change.get("best_ask"))
                if asset_id == self._token_id_yes:
                    if best_bid > 0:
                        self._best_bid_yes = best_bid
                    if best_ask > 0:
                        self._best_ask_yes = best_ask
                    self._last_price_update = time.monotonic()
                elif asset_id == self._token_id_no:
                    if best_bid > 0:
                        self._best_bid_no = best_bid
                    if best_ask > 0:
                        self._best_ask_no = best_ask
                    self._last_price_update = time.monotonic()
        # Fire callback outside the lock
        cb = self.on_price_update
        if cb is not None:
            try:
                cb("price_change", data)
            except Exception:
                self._callback_errors += 1
                logger.exception(
                    "Error in on_price_update callback [price_change] (total: %d)",
                    self._callback_errors,
                )

    def _handle_last_trade(self, data: dict[str, Any]) -> None:
        with self._lock:
            self._last_trade_price = safe_float(data.get("price"))
            self._last_trade_side = data.get("side", "")
            self._last_trade_size = safe_float(data.get("size"))
