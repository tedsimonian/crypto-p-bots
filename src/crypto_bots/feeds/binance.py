"""Binance WebSocket feed for real-time BTC/USDT candle data."""

import logging
import threading
import time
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

        # Cache for macro trend data: {window: (timestamp, change_pct)}
        self._macro_cache: dict[str, tuple[float, float]] = {}
        self._cache_ttl = 600  # 10 minutes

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

    def get_price_change_pct(self, window: str) -> float:
        """Get the % price change over a given lookback window.

        Supported windows: '24h', '1w', '2w', '1m'.
        Results are cached for 10 minutes to avoid redundant REST calls.
        """
        now = time.time()
        with self._lock:
            if window in self._macro_cache:
                ts, val = self._macro_cache[window]
                if now - ts < self._cache_ttl:
                    return val

        try:
            client = Client()
            if window == "24h":
                ticker = client.get_ticker(symbol=self.symbol)
                change = float(ticker.get("priceChangePercent", 0.0))
            else:
                # Map window to days
                days_map = {"1w": 7, "2w": 14, "1m": 30}
                days = days_map.get(window, 1)
                
                # Fetch daily candles. We need `days + 1` to get the change over `days`
                # (from open of oldest to close of newest).
                klines = client.get_klines(
                    symbol=self.symbol,
                    interval=Client.KLINE_INTERVAL_1DAY,
                    limit=days + 1
                )
                if not klines or len(klines) < 2:
                    return 0.0
                
                # The last kline is the partial current day.
                # We want the change from the open of klines[0] to the close of klines[-1].
                start_price = float(klines[0][1])  # Open
                end_price = float(klines[-1][4])    # Close
                
                if start_price > 0:
                    change = ((end_price - start_price) / start_price) * 100.0
                else:
                    change = 0.0

            with self._lock:
                self._macro_cache[window] = (now, change)
            return change

        except Exception as exc:
            logger.warning("Failed to fetch macro trend (%s): %s", window, exc)
            return 0.0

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
                logger.exception("Error in on_candle_close callback")
