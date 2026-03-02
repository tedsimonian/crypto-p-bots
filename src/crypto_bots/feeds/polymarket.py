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
from typing import Any

import websocket  # websocket-client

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

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ws: websocket.WebSocketApp | None = None
        self._thread: threading.Thread | None = None
        self._ping_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._reconnect_count: int = 0
        self._rate_limited: bool = False
        # Token IDs for the current market
        self._token_id_yes: str = ""
        self._token_id_no: str = ""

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

        # Dynamic re-subscription if already connected
        if self._ws is not None and self._ws.sock and self._ws.sock.connected:
            if old_yes or old_no:
                self._send_unsubscribe([old_yes, old_no])
            self._send_subscribe([token_id_yes, token_id_no])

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
                pass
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
            if self._best_bid_yes > 0 and self._best_ask_yes > 0:
                return (self._best_bid_yes + self._best_ask_yes) / 2
            if self._best_ask_yes > 0:
                return self._best_ask_yes
            if self._best_bid_yes > 0:
                return self._best_bid_yes
            return 0.0

    def get_down_price(self) -> float:
        """Midpoint price for the NO (DOWN) token."""
        with self._lock:
            if self._best_bid_no > 0 and self._best_ask_no > 0:
                return (self._best_bid_no + self._best_ask_no) / 2
            if self._best_ask_no > 0:
                return self._best_ask_no
            if self._best_bid_no > 0:
                return self._best_bid_no
            return 0.0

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
                logger.warning("Polymarket WS error: %s", exc)
            if self._stop_event.is_set():
                break
            if self._rate_limited:
                backoff = 60
                self._rate_limited = False
                logger.warning("Polymarket WS rate-limited (429), backing off %ds", backoff)
            else:
                backoff = min(30, 3 * (2 ** self._reconnect_count))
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

    def _on_open(self, ws: websocket.WebSocket) -> None:
        logger.info("Polymarket WS connected")
        ids = [self._token_id_yes, self._token_id_no]
        ids = [i for i in ids if i]
        if ids:
            self._send_subscribe(ids)
        self._reconnect_count = 0
        self._rate_limited = False
        # Start heartbeat thread
        self._ping_thread = threading.Thread(target=self._ping_loop, daemon=True)
        self._ping_thread.start()

    def _on_message(self, ws: websocket.WebSocket, message: str) -> None:
        if message == "PONG":
            return
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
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
        if event_type == "best_bid_ask":
            self._handle_best_bid_ask(data)
        elif event_type == "book":
            self._handle_book(data)
        elif event_type == "price_change":
            self._handle_price_change(data)
        elif event_type == "last_trade_price":
            self._handle_last_trade(data)
    def _on_error(self, ws: websocket.WebSocket, error: Exception) -> None:
        if "429" in str(error):
            self._rate_limited = True
        logger.warning("Polymarket WS error: %s", error)

    def _on_close(
        self,
        ws: websocket.WebSocket,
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
                    pass
            if self._stop_event.wait(_PING_INTERVAL):
                break

    # ------------------------------------------------------------------ #
    # Subscription helpers
    # ------------------------------------------------------------------ #

    def _send_subscribe(self, asset_ids: list[str]) -> None:
        msg = json.dumps(
            {
                "assets_ids": asset_ids,
                "type": "market",
                "custom_feature_enabled": True,
            }
        )
        try:
            if self._ws is not None:
                self._ws.send(msg)
                logger.info("Subscribed to assets: %s", asset_ids[:2])
        except Exception as exc:
            logger.warning("Failed to send subscribe: %s", exc)

    def _send_unsubscribe(self, asset_ids: list[str]) -> None:
        asset_ids = [i for i in asset_ids if i]
        if not asset_ids:
            return
        msg = json.dumps(
            {
                "assets_ids": asset_ids,
                "operation": "unsubscribe",
            }
        )
        try:
            if self._ws is not None:
                self._ws.send(msg)
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # Message handlers
    # ------------------------------------------------------------------ #

    def _handle_best_bid_ask(self, data: dict[str, Any]) -> None:
        asset_id = data.get("asset_id", "")
        best_bid = _safe_float(data.get("best_bid"))
        best_ask = _safe_float(data.get("best_ask"))
        with self._lock:
            if asset_id == self._token_id_yes:
                self._best_bid_yes = best_bid
                self._best_ask_yes = best_ask
            elif asset_id == self._token_id_no:
                self._best_bid_no = best_bid
                self._best_ask_no = best_ask

    def _handle_book(self, data: dict[str, Any]) -> None:
        asset_id = data.get("asset_id", "")
        bids = data.get("bids", [])
        asks = data.get("asks", [])
        ts = data.get("timestamp", "")

        # Extract best bid/ask from the full book
        best_bid = _safe_float(bids[0]["price"]) if bids else 0.0
        best_ask = _safe_float(asks[0]["price"]) if asks else 0.0

        with self._lock:
            if asset_id == self._token_id_yes:
                self._book_bids = bids
                self._book_asks = asks
                self._book_timestamp = ts
                if best_bid > 0:
                    self._best_bid_yes = best_bid
                if best_ask > 0:
                    self._best_ask_yes = best_ask
            elif asset_id == self._token_id_no:
                if best_bid > 0:
                    self._best_bid_no = best_bid
                if best_ask > 0:
                    self._best_ask_no = best_ask

    def _handle_price_change(self, data: dict[str, Any]) -> None:
        changes = data.get("price_changes", [])
        with self._lock:
            for change in changes:
                asset_id = change.get("asset_id", "")
                best_bid = _safe_float(change.get("best_bid"))
                best_ask = _safe_float(change.get("best_ask"))
                if asset_id == self._token_id_yes:
                    if best_bid > 0:
                        self._best_bid_yes = best_bid
                    if best_ask > 0:
                        self._best_ask_yes = best_ask
                elif asset_id == self._token_id_no:
                    if best_bid > 0:
                        self._best_bid_no = best_bid
                    if best_ask > 0:
                        self._best_ask_no = best_ask

    def _handle_last_trade(self, data: dict[str, Any]) -> None:
        with self._lock:
            self._last_trade_price = _safe_float(data.get("price"))
            self._last_trade_side = data.get("side", "")
            self._last_trade_size = _safe_float(data.get("size"))


def _safe_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
