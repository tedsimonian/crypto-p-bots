from enum import Enum

"""Core data models for the crypto trading bot framework."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List


@dataclass
class MarketInfo:
    """Market information from Polymarket."""

    condition_id: str
    token_id_yes: str
    token_id_no: str
    question: str
    slug: str
    start_time: datetime
    end_time: datetime
    tick_size: float
    neg_risk: bool
    is_active: bool
    reference_price: float = 0.0  # BTC beat price parsed from question text


@dataclass
class OrderRequest:
    """Request to place an order."""

    token_id: str
    price: float
    size: float
    side: str  # 'BUY' or 'SELL'
    order_type: str  # 'GTC', 'IOC', etc.
    expiration: Optional[int] = None

    def __post_init__(self):
        """Validate order request fields."""
        if self.price <= 0:
            raise ValueError(f"price must be > 0, got {self.price}")
        if self.size <= 0:
            raise ValueError(f"size must be > 0, got {self.size}")


@dataclass
class OrderResponse:
    """Response from order placement."""

    order_id: str
    status: str  # 'PENDING', 'FILLED', 'REJECTED', etc.
    error_msg: Optional[str] = None
    timestamp: Optional[datetime] = None


@dataclass
class Position:
    """Open position in a market."""

    token_id: str
    market_slug: str
    side: str  # 'BUY' or 'SELL'
    size: float
    entry_price: float
    current_price: float
    unrealized_pnl: float
    direction: str = ""  # 'UP' or 'DOWN' — which outcome this position bets on

    def __post_init__(self):
        """Validate position fields."""
        if self.size <= 0:
            raise ValueError(f"size must be > 0, got {self.size}")


@dataclass
class Trade:
    """Executed trade record."""

    order_id: str
    market_slug: str
    side: str  # 'BUY' or 'SELL'
    direction: str  # 'UP' or 'DOWN' — which outcome this trade bets on
    size: float
    price: float
    total_cost: float  # original USDC amount spent on this trade
    fee: float
    timestamp: datetime
    is_paper: bool
    decision_price: float = 0.0
    slippage: float = 0.0

    def __post_init__(self):
        """Validate trade fields."""
        if self.size <= 0:
            raise ValueError(f"size must be > 0, got {self.size}")
        if self.price < 0:
            raise ValueError(f"price must be >= 0, got {self.price}")
        if self.decision_price > 0 and self.price > 0:
            self.slippage = abs(self.price - self.decision_price) / self.decision_price


@dataclass
class BalanceInfo:
    """Account balance information."""

    usdc_balance: float
    usdc_allowance: float


@dataclass
class PriceLevel:
    """Single level in order book."""

    price: float
    size: float


@dataclass(frozen=True)
class OrderBookSnapshot:
    """Immutable snapshot of order book state."""

    bids: List[PriceLevel]
    asks: List[PriceLevel]
    spread: float
    midpoint: float
    imbalance: float
    timestamp: datetime


@dataclass(frozen=True)
class Signal:
    """Trading signal from an indicator."""

    name: str
    value: float
    confidence: float
    timestamp: datetime


@dataclass
class StrategyDecision:
    """Decision output from strategy."""

    action: str  # 'BUY', 'SELL', 'HOLD'
    edge: float
    signals: List[Signal]
    reason: str


@dataclass(frozen=True)
class CandleData:
    """Immutable candlestick data."""

    open: float
    high: float
    low: float
    close: float
    volume: float
    timestamp: datetime
    is_closed: bool


class VolatilityRegime(Enum):
    """Volatility regime classification."""

    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"


@dataclass(frozen=True)
class VolatilityContext:
    """Volatility context for strategy decisions."""

    regime: VolatilityRegime
    realized_vol_60s: float
    realized_vol_300s: float
    dampening_scale: float
    momentum_gate_scale: float
