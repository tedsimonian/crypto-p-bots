"""Order book analysis module for computing market microstructure metrics."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from crypto_bots.core.console import BotConsole
from crypto_bots.core.models import OrderBookSnapshot, PriceLevel


@dataclass
class OrderBookAnalyzer:
    """Analyzes order book snapshots to compute market microstructure metrics."""

    console: BotConsole

    def analyze(self, book: OrderBookSnapshot) -> dict[str, Any]:
        """Compute order book metrics from a snapshot.

        Args:
            book: OrderBookSnapshot with bids and asks

        Returns:
            Dictionary with keys: imbalance, spread, midpoint, bid_depth, ask_depth, pressure_ratio, levels
        """
        # Handle empty order book
        if not book.bids or not book.asks:
            return {
                "imbalance": 0.5,
                "spread": 0.0,
                "midpoint": 0.0,
                "bid_depth": 0.0,
                "ask_depth": 0.0,
                "pressure_ratio": 1.0,
            }

        # Calculate imbalance from top 5 levels
        top_5_bids = book.bids[:5]
        top_5_asks = book.asks[:5]

        bid_volume_top5 = sum(level.size for level in top_5_bids)
        ask_volume_top5 = sum(level.size for level in top_5_asks)

        total_volume_top5 = bid_volume_top5 + ask_volume_top5
        if total_volume_top5 > 0:
            imbalance = bid_volume_top5 / total_volume_top5
        else:
            imbalance = 0.5

        # Calculate spread
        spread = book.asks[0].price - book.bids[0].price

        # Calculate midpoint
        midpoint = (book.bids[0].price + book.asks[0].price) / 2

        # Calculate bid depth (top 10 levels)
        top_10_bids = book.bids[:10]
        bid_depth = sum(level.size for level in top_10_bids)

        # Calculate ask depth (top 10 levels)
        top_10_asks = book.asks[:10]
        ask_depth = sum(level.size for level in top_10_asks)

        # Calculate pressure ratio
        if ask_depth > 0:
            pressure_ratio = bid_depth / ask_depth
        else:
            pressure_ratio = 1.0

        metrics: dict[str, Any] = {
            "imbalance": imbalance,
            "spread": spread,
            "midpoint": midpoint,
            "bid_depth": bid_depth,
            "ask_depth": ask_depth,
            "pressure_ratio": pressure_ratio,
        }

        # Log verbose message if imbalance is significant
        if imbalance > 0.6:
            self.console.info(
                f"Order book leans toward UP ({int(imbalance * 100)}% buying pressure)"
            )
        elif imbalance < 0.4:
            self.console.info(
                f"Order book leans toward DOWN ({int((1 - imbalance) * 100)}% selling pressure)"
            )

        # Build raw levels for persistence / logging (top 10)
        levels: list[dict[str, Any]] = []
        for i in range(min(10, max(len(book.bids), len(book.asks)))):
            levels.append({
                "level": i + 1,
                "bid_price": book.bids[i].price if i < len(book.bids) else 0.0,
                "bid_size": book.bids[i].size if i < len(book.bids) else 0.0,
                "ask_price": book.asks[i].price if i < len(book.asks) else 0.0,
                "ask_size": book.asks[i].size if i < len(book.asks) else 0.0,
            })
        metrics["levels"] = levels

        return metrics


def snapshot_from_clob(raw_book: Any) -> OrderBookSnapshot:
    """Convert py-clob-client OrderBookSummary to OrderBookSnapshot.

    Args:
        raw_book: OrderBookSummary from py-clob-client with bids and asks lists

    Returns:
        OrderBookSnapshot with PriceLevel objects
    """
    # Convert raw bids (list of OrderSummary with price, size as strings)
    bids = []
    if hasattr(raw_book, "bids") and raw_book.bids:
        for bid in raw_book.bids:
            price = float(bid.price) if isinstance(bid.price, str) else bid.price
            size = float(bid.size) if isinstance(bid.size, str) else bid.size
            bids.append(PriceLevel(price=price, size=size))

    # Convert raw asks
    asks = []
    if hasattr(raw_book, "asks") and raw_book.asks:
        for ask in raw_book.asks:
            price = float(ask.price) if isinstance(ask.price, str) else ask.price
            size = float(ask.size) if isinstance(ask.size, str) else ask.size
            asks.append(PriceLevel(price=price, size=size))

    # Calculate spread and midpoint
    spread = 0.0
    midpoint = 0.0
    if bids and asks:
        spread = asks[0].price - bids[0].price
        midpoint = (bids[0].price + asks[0].price) / 2

    # Calculate imbalance from top 5 levels
    top_5_bids = bids[:5]
    top_5_asks = asks[:5]
    bid_volume_top5 = sum(level.size for level in top_5_bids)
    ask_volume_top5 = sum(level.size for level in top_5_asks)
    total_volume_top5 = bid_volume_top5 + ask_volume_top5
    imbalance = bid_volume_top5 / total_volume_top5 if total_volume_top5 > 0 else 0.5

    return OrderBookSnapshot(
        bids=bids,
        asks=asks,
        spread=spread,
        midpoint=midpoint,
        imbalance=imbalance,
        timestamp=datetime.now(),
    )


def snapshot_from_ws_book(raw: dict[str, Any]) -> OrderBookSnapshot:
    """Convert PolymarketFeed.get_orderbook() dict to OrderBookSnapshot.

    The dict has the shape::

        {"bids": [{"price": "0.45", "size": "120"}, ...],
         "asks": [{"price": "0.55", "size": "95"}, ...],
         "timestamp": "2025-..."}

    Args:
        raw: Return value of ``PolymarketFeed.get_orderbook()``.

    Returns:
        OrderBookSnapshot with full depth from the live WS book.
    """
    bids = [
        PriceLevel(price=float(b["price"]), size=float(b["size"]))
        for b in raw.get("bids", [])
    ]
    asks = [
        PriceLevel(price=float(a["price"]), size=float(a["size"]))
        for a in raw.get("asks", [])
    ]

    spread = (asks[0].price - bids[0].price) if bids and asks else 0.0
    midpoint = ((bids[0].price + asks[0].price) / 2) if bids and asks else 0.0

    # Imbalance from top 5 levels (matches snapshot_from_clob convention)
    bid_vol = sum(level.size for level in bids[:5])
    ask_vol = sum(level.size for level in asks[:5])
    total = bid_vol + ask_vol
    imbalance = bid_vol / total if total > 0 else 0.5

    return OrderBookSnapshot(
        bids=bids,
        asks=asks,
        spread=spread,
        midpoint=midpoint,
        imbalance=imbalance,
        timestamp=datetime.now(),
    )
