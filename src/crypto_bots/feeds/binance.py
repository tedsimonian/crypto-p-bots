"""Binance WebSocket feed for real-time BTC/USDT candle data."""

import logging
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Callable, Optional

from binance import ThreadedWebsocketManager

from crypto_bots.core.console import BotConsole
from crypto_bots.core.models import CandleData
from crypto_bots.feeds.base import BaseFeed

logger = logging.getLogger(__name__)


class BinanceFeed(BaseFeed):
    """Real-time Binance kline feed using ThreadedWebsocketManager.

    Streams BTC/USDT 1-minute candle data and maintains a rolling buffer
    of closed candles for indicator calculation. Only closed candles
    (kline['x'] == True) are appended to the buffer.
    """

    def __init__(self, symbol: str = "BTCUSDT", interval: str = "1m") -> None:
        """Initialize the Binance feed.

        Args:
            symbol: Trading pair symbol (default: BTCUSDT).
            interval: Candle interval (default: 1m).
        """
        super().__init__()
        self.symbol = symbol
        self.interval = interval
        self.on_candle_close: Optional[Callable[[CandleData], None]] = None

        # Internal state
        self._candles: deque[CandleData] = deque(maxlen=100)
        self._current_candle: Optional[CandleData] = None
        self._lock = threading.Lock()
        self._twm: Optional[ThreadedWebsocketManager] = None
        self._console = BotConsole()

    def start(self) -> None:
        """Start the ThreadedWebsocketManager and subscribe to kline stream."""
        self._twm = ThreadedWebsocketManager()
        self._twm.start()
        self._twm.start_kline_socket(
            callback=self._handle_kline,
            symbol=self.symbol,
            interval=self.interval,
        )
        self._console.info("Connected to Bitcoin price feed")
        logger.info("BinanceFeed started: %s %s", self.symbol, self.interval)

    def stop(self) -> None:
        """Stop the WebSocket manager and release resources."""
        if self._twm is not None:
            self._twm.stop()
            self._twm = None
        logger.info("BinanceFeed stopped")

    def get_latest(self) -> Optional[CandleData]:
        """Get the most recent closed candle.

        Returns:
            Most recent CandleData, or None if no closed candles yet.
        """
        with self._lock:
            if not self._candles:
                return None
            return self._candles[-1]

    def get_history(self, count: int = 100) -> list[CandleData]:
        """Get the last N closed candles from the rolling buffer.

        Args:
            count: Number of candles to retrieve (default: 100).

        Returns:
            List of CandleData, ordered from oldest to newest.
        """
        with self._lock:
            candles = list(self._candles)
            return candles[-count:]

    def _handle_kline(self, msg: dict) -> None:
        """Handle incoming kline WebSocket message.

        Updates the current candle on every tick. When the candle closes
        (kline['x'] == True), appends it to the rolling buffer and
        invokes the on_candle_close callback if set.

        Args:
            msg: Raw WebSocket message from Binance.
        """
        if msg.get("e") == "error":
            logger.error("WebSocket error: %s", msg.get("m", "unknown"))
            self._console.error("Price feed connection error")
            return

        kline = msg.get("k")
        if kline is None:
            return

        candle = CandleData(
            open=float(kline["o"]),
            high=float(kline["h"]),
            low=float(kline["l"]),
            close=float(kline["c"]),
            volume=float(kline["v"]),
            timestamp=datetime.fromtimestamp(kline["t"] / 1000, tz=timezone.utc),
            is_closed=bool(kline["x"]),
        )

        with self._lock:
            self._current_candle = candle

            if kline["x"]:
                # Candle is closed — append to rolling buffer
                self._candles.append(candle)
                price_str = f"${candle.close:,.0f}"
                self._console.info(f"Bitcoin is at {price_str}")
                logger.debug(
                    "Candle closed: %s close=%s volume=%s",
                    candle.timestamp,
                    candle.close,
                    candle.volume,
                )

        # Invoke callback outside the lock to avoid deadlocks
        if kline["x"] and self.on_candle_close is not None:
            try:
                self.on_candle_close(candle)
            except Exception:
                logger.exception("Error in on_candle_close callback")
