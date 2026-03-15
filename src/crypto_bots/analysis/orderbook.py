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
            levels.append(
                {
                    "level": i + 1,
                    "bid_price": book.bids[i].price if i < len(book.bids) else 0.0,
                    "bid_size": book.bids[i].size if i < len(book.bids) else 0.0,
                    "ask_price": book.asks[i].price if i < len(book.asks) else 0.0,
                    "ask_size": book.asks[i].size if i < len(book.asks) else 0.0,
                }
            )
        metrics["levels"] = levels

        return metrics


def _parse_clob_levels(raw_levels: Any) -> list[PriceLevel]:
    if not raw_levels:
        return []
    return [
        PriceLevel(
            price=float(lvl.price) if isinstance(lvl.price, str) else lvl.price,
            size=float(lvl.size) if isinstance(lvl.size, str) else lvl.size,
        )
        for lvl in raw_levels
    ]


def _spread_midpoint_imbalance(
    bids: list[PriceLevel], asks: list[PriceLevel]
) -> tuple[float, float, float]:
    spread = (asks[0].price - bids[0].price) if bids and asks else 0.0
    midpoint = ((bids[0].price + asks[0].price) / 2) if bids and asks else 0.0
    bid_vol = sum(lvl.size for lvl in bids[:5])
    ask_vol = sum(lvl.size for lvl in asks[:5])
    total = bid_vol + ask_vol
    imbalance = bid_vol / total if total > 0 else 0.5
    return spread, midpoint, imbalance


def snapshot_from_clob(raw_book: Any) -> OrderBookSnapshot:
    bids = _parse_clob_levels(getattr(raw_book, "bids", None))
    asks = _parse_clob_levels(getattr(raw_book, "asks", None))
    spread, midpoint, imbalance = _spread_midpoint_imbalance(bids, asks)

    return OrderBookSnapshot(
        bids=bids,
        asks=asks,
        spread=spread,
        midpoint=midpoint,
        imbalance=imbalance,
        timestamp=datetime.now(),
    )


def snapshot_from_ws_book(raw: dict[str, Any]) -> OrderBookSnapshot:
    bids = sorted(
        [
            PriceLevel(price=float(b["price"]), size=float(b["size"]))
            for b in raw.get("bids", [])
        ],
        key=lambda lvl: lvl.price,
        reverse=True,
    )
    asks = sorted(
        [
            PriceLevel(price=float(a["price"]), size=float(a["size"]))
            for a in raw.get("asks", [])
        ],
        key=lambda lvl: lvl.price,
    )
    spread, midpoint, imbalance = _spread_midpoint_imbalance(bids, asks)

    return OrderBookSnapshot(
        bids=bids,
        asks=asks,
        spread=spread,
        midpoint=midpoint,
        imbalance=imbalance,
        timestamp=datetime.now(),
    )
