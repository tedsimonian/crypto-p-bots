"""Polymarket RTDS WebSocket feed for real-time cryptocurrency prices.

Connects to the Real-Time Data Socket at:
    wss://ws-live-data.polymarket.com

Subscribes to ``crypto_prices`` topic (Binance source) for real-time
BTC/USDT price updates.  This is the same data source Polymarket uses
for its crypto prediction markets so it matches their resolution price.

Thread-safe — all public getters acquire the internal lock before reading.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

import websocket  # websocket-client

from crypto_bots.core.models import CandleData

logger = logging.getLogger(__name__)

_WS_URL = "wss://ws-live-data.polymarket.com"
_PING_INTERVAL = 4  # seconds — server expects PING every 5s


class CryptoPriceFeed:
    """Real-time BTC price via Polymarket's RTDS WebSocket.

    Maintains a rolling buffer of price snapshots and exposes the latest
    BTC price.  Works alongside the existing ``BinanceFeed`` — this feed
    provides sub-second price updates from Polymarket's own data pipeline
    so the dashboard always shows what Polymarket sees.

    Usage::

        feed = CryptoPriceFeed(symbol="btcusdt")
        feed.start()

        price = feed.get_current_price()   # latest BTC price
        feed.stop()
    """

    def __init__(self, symbol: str = "btcusdt") -> None:
        self.symbol = symbol.lower()
        self._lock = threading.Lock()
        self._ws: websocket.WebSocketApp | None = None
        self._thread: threading.Thread | None = None
        self._ping_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._reconnect_count: int = 0
        self._rate_limited: bool = False

        # Latest price
        self._current_price: float = 0.0
        self._last_update: float = 0.0  # monotonic timestamp

        # Rolling buffer of recent prices for trend calculation
        self._price_history: deque[tuple[float, float]] = deque(maxlen=600)
        # ^^ (timestamp, price) — ~5 min at 2 updates/sec

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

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
        """Close the WebSocket connection."""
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

    def get_current_price(self) -> float:
        """Return the latest BTC price (0.0 if no data yet)."""
        with self._lock:
            return self._current_price

    def get_price_change_pct(self, lookback_seconds: float = 300.0) -> float:
        """Return the % price change over the last N seconds.

        Compares the latest price to the oldest price in the rolling
        buffer that is at least ``lookback_seconds`` ago.
        """
        with self._lock:
            if not self._price_history or self._current_price == 0:
                return 0.0
            now = time.monotonic()
            cutoff = now - lookback_seconds
            # Find the oldest entry within the lookback window
            oldest_price = self._current_price
            for ts, price in self._price_history:
                if ts >= cutoff:
                    oldest_price = price
                    break
            if oldest_price == 0:
                return 0.0
            return ((self._current_price - oldest_price) / oldest_price) * 100.0

    def get_price_average(self, lookback_seconds: float = 30.0) -> float:
        """Return the average BTC price over the last *lookback_seconds*.

        Returns 0.0 if no data in the window.
        """
        with self._lock:
            if not self._price_history:
                return 0.0
            now = time.monotonic()
            cutoff = now - lookback_seconds
            prices = [p for ts, p in self._price_history if ts >= cutoff]
            if not prices:
                return 0.0
            return sum(prices) / len(prices)

    def get_price_std_dev(self, lookback_seconds: float = 120.0) -> float:
        """Return the standard deviation of BTC prices over the lookback window.

        Returns 0.0 if fewer than 2 data points in the window.
        """
        with self._lock:
            if not self._price_history:
                return 0.0
            now = time.monotonic()
            cutoff = now - lookback_seconds
            prices = [p for ts, p in self._price_history if ts >= cutoff]
            if len(prices) < 2:
                return 0.0
            mean = sum(prices) / len(prices)
            variance = sum((p - mean) ** 2 for p in prices) / len(prices)
            return variance ** 0.5

    @property
    def is_connected(self) -> bool:
        return (
            self._ws is not None
            and self._ws.sock is not None
            and self._ws.sock.connected
        )

    @property
    def has_data(self) -> bool:
        with self._lock:
            return self._current_price > 0

    # ------------------------------------------------------------------ #
    # WebSocket lifecycle
    # ------------------------------------------------------------------ #

    def _run_ws(self) -> None:
        """Run the WebSocket with auto-reconnect."""
        while not self._stop_event.is_set():
            try:
                if self._ws is not None:
                    self._ws.run_forever(
                        ping_interval=0,
                        ping_timeout=None,
                    )
            except Exception as exc:
                logger.warning("CryptoPriceFeed WS error: %s", exc)
            if self._stop_event.is_set():
                break
            if self._rate_limited:
                backoff = 60
                self._rate_limited = False
                logger.warning("CryptoPriceFeed rate-limited (429), backing off %ds", backoff)
            else:
                backoff = min(30, 3 * (2 ** self._reconnect_count))
            self._reconnect_count += 1
            logger.info("CryptoPriceFeed reconnecting in %ds\u2026", backoff)
            time.sleep(backoff)
            self._ws = websocket.WebSocketApp(
                _WS_URL,
                on_open=self._on_open,
                on_message=self._on_message,
                on_error=self._on_error,
                on_close=self._on_close,
            )

    def _on_open(self, ws: websocket.WebSocketApp) -> None:
        self._reconnect_count = 0
        logger.info("CryptoPriceFeed connected to RTDS")
        sub_msg = json.dumps(
            {
                "action": "subscribe",
                "subscriptions": [
                    {
                        "topic": "crypto_prices",
                        "type": "update",
                        "filters": self.symbol,
                    }
                ],
            }
        )
        try:
            ws.send(sub_msg)
            logger.info("Subscribed to %s price feed", self.symbol)
        except Exception as exc:
            logger.warning("Failed to subscribe: %s", exc)
        # Start heartbeat
        self._ping_thread = threading.Thread(target=self._ping_loop, daemon=True)
        self._ping_thread.start()

    def _on_message(self, ws: websocket.WebSocketApp, message: str) -> None:
        if message == "PONG":
            return
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            return

        topic = data.get("topic", "")
        msg_type = data.get("type", "")

        if topic == "crypto_prices" and msg_type == "update":
            payload = data.get("payload", {})
            symbol = payload.get("symbol", "")
            if symbol.lower() == self.symbol:
                value = _safe_float(payload.get("value"))
                if value > 0:
                    now = time.monotonic()
                    with self._lock:
                        self._current_price = value
                        self._last_update = now
                        self._price_history.append((now, value))

    def _on_error(self, ws: websocket.WebSocketApp, error: Exception) -> None:
        if "429" in str(error):
            self._rate_limited = True
        logger.warning("CryptoPriceFeed WS error: %s", error)

    def _on_close(
        self,
        ws: websocket.WebSocketApp,
        close_status_code: int | None,
        close_msg: str | None,
    ) -> None:
        logger.info("CryptoPriceFeed WS closed: %s %s", close_status_code, close_msg)

    def _ping_loop(self) -> None:
        """Send PING every 4 seconds to keep the connection alive."""
        while not self._stop_event.is_set():
            if self._ws is not None and self._ws.sock and self._ws.sock.connected:
                try:
                    self._ws.send("PING")
                except Exception:
                    pass
            if self._stop_event.wait(_PING_INTERVAL):
                break


def _safe_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
