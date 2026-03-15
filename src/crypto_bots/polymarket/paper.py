"""Paper trading engine for simulated Polymarket trading."""

from __future__ import annotations

import logging
import math
import random
import time
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, List, Optional

from crypto_bots.core.console import BotConsole, format_usd
from crypto_bots.core.models import (
    BalanceInfo,
    MarketInfo,
    OrderResponse,
    Position,
    Trade,
)

if TYPE_CHECKING:
    from crypto_bots.analysis.trade_logger import TradeLogger

_MIN_SLIPPAGE_PCT = 0.001
_FALLBACK_SLIPPAGE_PCT = 0.005
_DEPTH_IMPACT_FACTOR = 0.005
_IMBALANCE_PENALTY_FACTOR = 0.02


class PaperTradingEngine:
    """Simulates Polymarket trading with a virtual USDC wallet.

    Provides the same interface as OrderManager so bot code can switch
    between paper and live mode without changes.
    """

    def __init__(
        self,
        initial_balance: float = 1000.0,
        console: Optional[BotConsole] = None,
        failure_rate: float = 0.0,
        latency_range_ms: tuple[int, int] = (0, 0),
        fee_pct: float = 0.0,
        trade_logger: TradeLogger | None = None,
    ) -> None:
        self._balance: float = initial_balance
        self._initial_balance: float = initial_balance
        self._console: Optional[BotConsole] = console
        self._failure_rate: float = failure_rate
        self._latency_range_ms: tuple[int, int] = latency_range_ms
        self._fee_pct: float = fee_pct
        self._trade_logger = trade_logger

        self._positions: dict[tuple[str, str], Position] = {}
        self._trades: list[Trade] = []
        self._resolved_pnls: list[float] = []
        self._closed_positions: list[Position] = []

        self._orderbook_context: dict[str, float] = {}

    # ------------------------------------------------------------------
    # Orderbook context (set each tick from bot loop)
    # ------------------------------------------------------------------

    def update_orderbook_context(self, metrics: dict[str, Any]) -> None:
        """Store latest orderbook metrics for dynamic slippage calculation.

        Expected keys: spread, bid_depth, ask_depth, imbalance, midpoint.
        """
        self._orderbook_context = dict(metrics)

    # ------------------------------------------------------------------
    # Trading interface (matches OrderManager)
    # ------------------------------------------------------------------

    def buy_up(
        self,
        market: MarketInfo,
        amount: float,
        current_price: float,
    ) -> OrderResponse:
        return self._execute_buy(market, amount, current_price, side="YES")

    def buy_down(
        self,
        market: MarketInfo,
        amount: float,
        current_price: float,
    ) -> OrderResponse:
        return self._execute_buy(market, amount, current_price, side="NO")

    def sell_position(
        self,
        market: MarketInfo,
        position: Position,
        current_price: float,
    ) -> OrderResponse:
        now = datetime.now()
        order_id = f"paper-sell-{uuid.uuid4().hex[:12]}"
        decision_price = current_price
        start_time = time.monotonic()

        slippage_pct = self._compute_slippage("SELL", position.size, current_price)
        actual_price = current_price * (1 - slippage_pct)
        actual_price = max(actual_price, 0.01)

        latency_ms = self._simulate_latency()

        proceeds = position.size * actual_price
        cost = position.size * position.entry_price
        pnl = proceeds - cost

        self._balance += proceeds
        self._resolved_pnls.append(pnl)

        self._closed_positions.append(
            Position(
                token_id=position.token_id,
                market_slug=position.market_slug,
                side=position.side,
                size=position.size,
                entry_price=position.entry_price,
                current_price=actual_price,
                unrealized_pnl=pnl,
                direction=position.direction,
            )
        )

        side = "YES" if position.direction == "UP" else "NO"
        pos_key = (market.slug, side)
        self._positions.pop(pos_key, None)

        self._trades.append(
            Trade(
                order_id=order_id,
                market_slug=market.slug,
                side="SELL",
                direction=position.direction,
                size=position.size,
                price=actual_price,
                total_cost=proceeds,
                fee=0.0,
                timestamp=now,
                is_paper=True,
            )
        )

        self._log_execution(
            decision_price=decision_price,
            fill_price=actual_price,
            latency_ms=latency_ms,
            status="FILLED",
            attempt_number=1,
            error_message=None,
        )

        if self._console:
            verb = "profit" if pnl >= 0 else "loss"
            self._console.trade_sell(
                f"[PAPER] Sold {position.size:.0f} {position.direction} shares at "
                f"{format_usd(actual_price)} ({verb}: {format_usd(pnl)})"
            )

        return OrderResponse(order_id=order_id, status="FILLED", timestamp=now)

    def sell_partial(
        self,
        market: MarketInfo,
        position: Position,
        shares_to_sell: float,
        current_price: float,
    ) -> OrderResponse:
        if shares_to_sell >= position.size:
            return self.sell_position(market, position, current_price)

        now = datetime.now()
        order_id = f"paper-sell-{uuid.uuid4().hex[:12]}"
        decision_price = current_price

        slippage_pct = self._compute_slippage("SELL", shares_to_sell, current_price)
        actual_price = current_price * (1 - slippage_pct)
        actual_price = max(actual_price, 0.01)

        latency_ms = self._simulate_latency()

        proceeds = shares_to_sell * actual_price
        cost = shares_to_sell * position.entry_price
        pnl = proceeds - cost

        self._balance += proceeds
        self._resolved_pnls.append(pnl)

        remaining = position.size - shares_to_sell
        side = "YES" if position.direction == "UP" else "NO"
        pos_key = (market.slug, side)
        token_id = market.token_id_yes if side == "YES" else market.token_id_no
        self._positions[pos_key] = Position(
            token_id=token_id,
            market_slug=market.slug,
            side="BUY",
            size=remaining,
            entry_price=position.entry_price,
            current_price=current_price,
            unrealized_pnl=(current_price - position.entry_price) * remaining,
            direction=position.direction,
        )

        self._trades.append(
            Trade(
                order_id=order_id,
                market_slug=market.slug,
                side="SELL",
                direction=position.direction,
                size=shares_to_sell,
                price=actual_price,
                total_cost=proceeds,
                fee=0.0,
                timestamp=now,
                is_paper=True,
            )
        )

        self._log_execution(
            decision_price=decision_price,
            fill_price=actual_price,
            latency_ms=latency_ms,
            status="FILLED",
            attempt_number=1,
            error_message=None,
        )

        if self._console:
            verb = "profit" if pnl >= 0 else "loss"
            self._console.trade_sell(
                f"[PAPER] Sold {shares_to_sell:.0f}/{position.size + shares_to_sell:.0f} "
                f"{position.direction} shares at {format_usd(actual_price)} "
                f"({verb}: {format_usd(pnl)})"
            )

        return OrderResponse(order_id=order_id, status="FILLED", timestamp=now)

    def resolve_market(self, market: MarketInfo, outcome: str) -> float:
        total_pnl = 0.0
        resolved_keys: list[tuple[str, str]] = []

        winning_side = "YES" if outcome == "Up" else "NO"

        for key, position in self._positions.items():
            slug, _side = key
            if slug != market.slug:
                continue

            amount_spent = position.size * position.entry_price

            if _side == winning_side:
                payout = position.size * 1.0
                pnl = payout - amount_spent
                self._balance += payout
                if self._console:
                    self._console.profit(f"[PAPER] Made {format_usd(pnl)} profit!")
            else:
                pnl = -amount_spent
                if self._console:
                    self._console.loss(
                        f"[PAPER] Lost {format_usd(abs(pnl))} on this trade"
                    )

            settle_price = 1.0 if _side == winning_side else 0.0
            self._closed_positions.append(
                Position(
                    token_id=position.token_id,
                    market_slug=position.market_slug,
                    side=position.side,
                    size=position.size,
                    entry_price=position.entry_price,
                    current_price=settle_price,
                    unrealized_pnl=pnl,
                    direction=position.direction,
                )
            )

            self._resolved_pnls.append(pnl)
            total_pnl += pnl
            resolved_keys.append(key)

        for key in resolved_keys:
            del self._positions[key]
        return total_pnl

    # ------------------------------------------------------------------
    # Query interface (matches OrderManager)
    # ------------------------------------------------------------------

    def get_balance(self) -> BalanceInfo:
        return BalanceInfo(
            usdc_balance=self._balance,
            usdc_allowance=self._balance,
        )

    def get_positions(self) -> List[Position]:
        return list(self._positions.values())

    def get_closed_positions(self) -> List[Position]:
        return list(self._closed_positions)

    def clear_closed_positions(self) -> None:
        self._closed_positions.clear()

    def get_trade_history(self) -> List[Trade]:
        return list(self._trades)

    def get_total_pnl(self) -> float:
        return sum(self._resolved_pnls)

    def get_win_rate(self) -> float:
        if not self._resolved_pnls:
            return 0.0
        wins = sum(1 for pnl in self._resolved_pnls if pnl > 0)
        return wins / len(self._resolved_pnls)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _execute_buy(
        self,
        market: MarketInfo,
        amount: float,
        current_price: float,
        side: str,
    ) -> OrderResponse:
        now = datetime.now()
        order_id = f"paper-{uuid.uuid4().hex[:12]}"
        decision_price = current_price

        if amount > self._balance:
            if self._console:
                self._console.error(
                    f"[PAPER] Not enough balance: need {format_usd(amount)}, "
                    f"have {format_usd(self._balance)}"
                )
            return OrderResponse(
                order_id=order_id,
                status="REJECTED",
                error_msg="Insufficient paper balance",
                timestamp=now,
            )

        latency_ms = self._simulate_latency()

        # Simulate price drift during latency (price moves while order in flight)
        current_price = self._apply_latency_drift(current_price, latency_ms)

        if self._failure_rate > 0 and random.random() < self._failure_rate:
            if self._console:
                self._console.warning("[PAPER] Order rejected (simulated failure)")
            self._log_execution(
                decision_price=decision_price,
                fill_price=0.0,
                latency_ms=latency_ms,
                status="REJECTED",
                attempt_number=1,
                error_message="Simulated order failure",
            )
            return OrderResponse(
                order_id=order_id,
                status="REJECTED",
                error_msg="Simulated order failure",
                timestamp=datetime.now(),
            )

        slippage_pct = self._compute_slippage("BUY", amount, current_price)
        actual_price = current_price * (1 + slippage_pct)

        if self._fee_pct > 0:
            actual_price = actual_price * (1 + self._fee_pct / 100.0)

        actual_price = min(actual_price, 1.0)

        size = amount / actual_price

        self._balance -= amount

        token_id = market.token_id_yes if side == "YES" else market.token_id_no
        direction = "UP" if side == "YES" else "DOWN"

        pos_key = (market.slug, side)
        if pos_key in self._positions:
            existing = self._positions[pos_key]
            total_cost = (existing.size * existing.entry_price) + amount
            new_size = existing.size + size
            avg_price = total_cost / new_size
            self._positions[pos_key] = Position(
                token_id=token_id,
                market_slug=market.slug,
                side="BUY",
                size=new_size,
                entry_price=avg_price,
                current_price=actual_price,
                unrealized_pnl=0.0,
                direction=direction,
            )
        else:
            self._positions[pos_key] = Position(
                token_id=token_id,
                market_slug=market.slug,
                side="BUY",
                size=size,
                entry_price=actual_price,
                current_price=actual_price,
                unrealized_pnl=0.0,
                direction=direction,
            )

        self._trades.append(
            Trade(
                order_id=order_id,
                market_slug=market.slug,
                side="BUY",
                direction=direction,
                size=size,
                price=actual_price,
                total_cost=amount,
                fee=amount * (self._fee_pct / 100.0) if self._fee_pct > 0 else 0.0,
                timestamp=now,
                is_paper=True,
            )
        )

        self._log_execution(
            decision_price=decision_price,
            fill_price=actual_price,
            latency_ms=latency_ms,
            status="FILLED",
            attempt_number=1,
            error_message=None,
        )

        if self._console:
            self._console.trade_buy(
                f"[PAPER] Bought {size:.0f} shares betting Bitcoin goes "
                f"{direction} at {format_usd(actual_price)}"
            )

        return OrderResponse(
            order_id=order_id,
            status="FILLED",
            timestamp=now,
        )

    def _compute_slippage(
        self, side: str, amount: float, current_price: float
    ) -> float:
        """Dynamic slippage based on orderbook conditions.

        1. Half-spread crossing cost
        2. Size impact proportional to depth consumed
        3. Imbalance penalty when trading against flow
        """
        if not self._orderbook_context or current_price <= 0:
            return _FALLBACK_SLIPPAGE_PCT

        spread = self._orderbook_context.get("spread", 0.0)
        bid_depth = self._orderbook_context.get("bid_depth", 0.0)
        ask_depth = self._orderbook_context.get("ask_depth", 0.0)
        imbalance = self._orderbook_context.get("imbalance", 0.5)

        half_spread = (spread / 2) / current_price if current_price > 0 else 0

        if side == "BUY":
            available_depth = ask_depth
        else:
            available_depth = bid_depth

        if available_depth > 0:
            depth_ratio = amount / available_depth
            size_impact = _DEPTH_IMPACT_FACTOR * depth_ratio
        else:
            size_impact = 0.01

        imbalance_penalty = 0.0
        if side == "BUY" and imbalance < 0.4:
            imbalance_penalty = (0.5 - imbalance) * _IMBALANCE_PENALTY_FACTOR
        elif side == "SELL" and imbalance > 0.6:
            imbalance_penalty = (imbalance - 0.5) * _IMBALANCE_PENALTY_FACTOR

        total = half_spread + size_impact + imbalance_penalty
        return max(total, _MIN_SLIPPAGE_PCT)

    def _simulate_latency(self) -> int:
        """Simulate network latency. Returns delay in milliseconds."""
        if self._latency_range_ms[1] <= 0:
            return 0
        delay_ms = random.uniform(self._latency_range_ms[0], self._latency_range_ms[1])
        time.sleep(delay_ms / 1000.0)
        return int(delay_ms)

    def _apply_latency_drift(self, price: float, latency_ms: int) -> float:
        """Simulate price movement during order latency.

        Uses the orderbook spread as a volatility proxy — during latency
        the price can drift by up to half the spread in either direction.
        """
        if latency_ms <= 0:
            return price

        spread = self._orderbook_context.get("spread", 0.02)
        drift_std = spread / 2
        drift_scale = math.sqrt(latency_ms / 500.0)
        drift = random.gauss(0, drift_std * drift_scale)
        return max(0.01, min(0.99, price + drift))

    def _log_execution(
        self,
        *,
        decision_price: float | None,
        fill_price: float | None,
        latency_ms: int,
        status: str,
        attempt_number: int,
        error_message: str | None,
    ) -> None:
        if self._trade_logger is None:
            return
        try:
            self._trade_logger.log_execution_event(
                trade_id=len(self._trades),
                decision_price=decision_price,
                fill_price=fill_price if fill_price is not None else 0.0,
                latency_ms=latency_ms,
                status=status,
                attempt_number=attempt_number,
                error_message=error_message,
            )
        except Exception:
            logging.getLogger(__name__).debug(
                "Trade logger failed for execution event", exc_info=True
            )

    def update_position_prices(
        self, market_slug: str, up_price: float, dn_price: float
    ) -> None:
        for (slug, side), pos in self._positions.items():
            if slug != market_slug:
                continue
            price = up_price if side == "YES" else dn_price
            if price <= 0:
                continue
            self._positions[(slug, side)] = Position(
                token_id=pos.token_id,
                market_slug=pos.market_slug,
                side=pos.side,
                size=pos.size,
                entry_price=pos.entry_price,
                current_price=price,
                unrealized_pnl=(price - pos.entry_price) * pos.size,
                direction=pos.direction,
            )
