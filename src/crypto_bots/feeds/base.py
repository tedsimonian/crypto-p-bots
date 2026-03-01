"""Abstract base class for price feed implementations."""

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Callable, Optional

if TYPE_CHECKING:
    from crypto_bots.core.models import CandleData


class BaseFeed(ABC):
    """Abstract base class for price feed implementations.

    Defines the interface for receiving and querying candlestick data
    from various sources (exchanges, APIs, etc).
    """

    def __init__(self) -> None:
        """Initialize the feed."""
        self.on_candle_close: Optional[Callable[["CandleData"], None]] = None

    @abstractmethod
    def start(self) -> None:
        """Start receiving data from the feed.

        Subclasses must implement this to begin data collection
        (e.g., connect to WebSocket, start polling, etc).
        """
        pass

    @abstractmethod
    def stop(self) -> None:
        """Stop receiving data from the feed.

        Subclasses must implement this to cleanly disconnect
        and release resources.
        """
        pass

    @abstractmethod
    def get_latest(self) -> Optional["CandleData"]:
        """Get the most recent candlestick.

        Returns:
            Most recent CandleData, or None if no data available
        """
        pass

    @abstractmethod
    def get_history(self, count: int) -> list["CandleData"]:
        """Get the last N candlesticks.

        Args:
            count: Number of candles to retrieve

        Returns:
            List of CandleData, ordered from oldest to newest
        """
        pass
