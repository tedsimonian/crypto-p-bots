"""Binance WebSocket feed for real-time BTC/USDT candle data."""

import logging
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from binance import Client, ThreadedWebsocketManager

from crypto_bots.core.console import BotConsole
from crypto_bots.core.models import CandleData
from crypto_bots.feeds.base import BaseFeed

logger = logging.getLogger(__name__)


class BinanceFeed(BaseFeed):
    """Real-time Binance kline feed using ThreadedWebsocketManager.

    Streams BTC/USDT 1-minute candle data and maintains a rolling buffer
    of closed candles for indicator calculation. Pre-loads historical
    candles via REST API on startup so indicators work immediately.
    """

    def __init__(self, symbol: str = "BTCUSDT", interval: str = "1m") -> None:
        super().__init__()
        self.symbol = symbol
        self.interval = interval
        self.on_candle_close: Optional[Callable[[CandleData], None]] = None

        self._candles: deque[CandleData] = deque(maxlen=100)
        self._current_candle: Optional[CandleData] = None
        self._lock = threading.Lock()
        self._twm: Optional[ThreadedWebsocketManager] = None
        self._console = BotConsole()
        self._callback_errors: int = 0

    def start(self) -> None:
        """Pre-load historical candles then start WebSocket stream."""
        self._preload_history()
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
        """Get the most recent closed candle."""
        with self._lock:
            if not self._candles:
                return None
            return self._candles[-1]

    def get_current_price(self) -> float:
        """Get the real-time BTC price from the live (incomplete) candle.

        Falls back to the last closed candle if no live data yet.
        Returns 0.0 if no data is available at all.
        """
        with self._lock:
            if self._current_candle is not None:
                return self._current_candle.close
            if self._candles:
                return self._candles[-1].close
            return 0.0

    def get_history(self, count: int = 100) -> list[CandleData]:
        """Get the last N closed candles from the rolling buffer."""
        with self._lock:
            candles = list(self._candles)
            return candles[-count:]

    def _preload_history(self) -> None:
        """Load historical candles via Binance REST API.

        Fetches the last 100 closed 1-minute candles so indicators
        (RSI, EMA, etc.) can produce values immediately on startup.
        No API key needed — kline data is public.
        """
        self._console.info("Loading historical Bitcoin price data...")
        try:
            client = Client()
            klines = client.get_klines(
                symbol=self.symbol, interval=self.interval, limit=100
            )
            # klines: list of lists [open_time, open, high, low, close, volume, close_time, ...]
            # Skip the last entry — it's the currently open (incomplete) candle
            closed_klines = klines[:-1] if klines else []
            with self._lock:
                for kline in closed_klines:
                    candle = CandleData(
                        open=float(kline[1]),
                        high=float(kline[2]),
                        low=float(kline[3]),
                        close=float(kline[4]),
                        volume=float(kline[5]),
                        timestamp=datetime.fromtimestamp(
                            kline[0] / 1000, tz=timezone.utc
                        ),
                        is_closed=True,
                    )
                    self._candles.append(candle)
            loaded_count = len(self._candles)
            if loaded_count > 0:
                latest_price = self._candles[-1].close
                self._console.success(
                    f"Loaded {loaded_count} candles — Bitcoin is at ${latest_price:,.0f}"
                )
            else:
                self._console.warning("Could not load historical candle data")
        except Exception as exc:
            logger.warning("Failed to preload candle history: %s", exc)
            self._console.warning(
                "Could not load historical prices — indicators will need a few minutes to warm up"
            )

    def _handle_kline(self, msg: dict[str, Any]) -> None:
        """Handle incoming kline WebSocket message."""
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
                self._callback_errors += 1
                logger.exception(
                    "Error in on_candle_close callback (total errors: %d)",
                    self._callback_errors,
                )
