"""Paper trading engine for simulated Polymarket trading."""

import random
import uuid
from datetime import datetime
from typing import List, Optional

from crypto_bots.core.console import BotConsole, format_usd
from crypto_bots.core.models import (
    BalanceInfo,
    MarketInfo,
    OrderResponse,
    Position,
    Trade,
)

# Simulated fill-failure probability (midpoint of 5-10% target range).
_REJECTION_RATE = 0.075


def _random_slippage() -> float:
    """Random slippage between 0.5 % and 2.0 % per trade.

    Real-world slippage depends on order size vs book depth, market
    impact, and price movement between signal and execution.  A flat
    constant underestimates friction on most trades.
    """
    return random.uniform(0.005, 0.020)


class PaperTradingEngine:
    """Simulates Polymarket trading with a virtual USDC wallet.

    Provides the same interface as OrderManager so bot code can switch
    between paper and live mode without changes.
    """

    def __init__(
        self,
        initial_balance: float = 1000.0,
        console: Optional[BotConsole] = None,
    ) -> None:
        """Initialize paper trading engine with virtual USDC balance.

        Args:
            initial_balance: Starting USDC balance for the virtual wallet.
            console: BotConsole for output. If None, messages are silenced.
        """
        self._balance: float = initial_balance
        self._initial_balance: float = initial_balance
        self._console: Optional[BotConsole] = console

        # Open positions keyed by (market_slug, side)
        self._positions: dict[tuple[str, str], Position] = {}

        # All executed trades
        self._trades: list[Trade] = []

        # Resolved trade PnLs
        self._resolved_pnls: list[float] = []

        # Closed/resolved positions for current market (cleared on rotation)
        self._closed_positions: list[Position] = []

        # --- Realism simulation state ---
        # Fill-failure tracking
        self._total_order_attempts: int = 0
        self._rejection_count: int = 0

        # Latency simulation: price history buffer (last N ticks)
        self._price_buffer: dict[str, list[float]] = {"up": [], "down": []}

    # ------------------------------------------------------------------
    # Trading interface (matches OrderManager)
    # ------------------------------------------------------------------

    def buy_up(
        self,
        market: MarketInfo,
        amount: float,
        current_price: float,
    ) -> OrderResponse:
        """Simulate buying UP (YES) shares on a market.

        Args:
            market: The market to trade on.
            amount: USDC amount to spend.
            current_price: Current YES token price (0-1).

        Returns:
            OrderResponse with simulated order details.
        """
        return self._execute_buy(market, amount, current_price, side="YES")

    def buy_down(
        self,
        market: MarketInfo,
        amount: float,
        current_price: float,
    ) -> OrderResponse:
        """Simulate buying DOWN (NO) shares on a market.

        Args:
            market: The market to trade on.
            amount: USDC amount to spend.
            current_price: Current NO token price (0-1).

        Returns:
            OrderResponse with simulated order details.
        """
        return self._execute_buy(market, amount, current_price, side="NO")

    def sell_position(
        self,
        market: MarketInfo,
        position: Position,
        current_price: float,
    ) -> OrderResponse:
        """Simulate selling a position back to the orderbook mid-market.

        Used by trailing stops to exit before market close.

        Args:
            market: The market the position belongs to.
            position: The position to sell.
            current_price: Current token price before slippage (0-1).

        Returns:
            OrderResponse with simulated sell details.
        """
        now = datetime.now()
        order_id = f"paper-sell-{uuid.uuid4().hex[:12]}"

        # --- Simulated FOK rejection ---
        self._total_order_attempts += 1
        if random.random() < _REJECTION_RATE:
            self._rejection_count += 1
            if self._console:
                self._console.warning(
                    "[PAPER] Simulated FOK rejection on SELL (orderbook too thin)"
                )
            return OrderResponse(
                order_id=order_id, status="REJECTED",
                error_msg="Simulated FOK rejection", timestamp=now,
            )

        # Use latency-delayed price instead of instantaneous price
        current_price = self._latent_price(current_price, "YES" if position.direction == "UP" else "NO")

        # Apply variable slippage (unfavourable for seller)
        actual_price = current_price * (1 - _random_slippage())
        actual_price = max(actual_price, 0.01)

        # Proceeds = shares * sell price
        proceeds = position.size * actual_price
        cost = position.size * position.entry_price
        pnl = proceeds - cost

        # Credit balance
        self._balance += proceeds
        self._resolved_pnls.append(pnl)

        # Track closed position before removing
        self._closed_positions.append(Position(
            token_id=position.token_id,
            market_slug=position.market_slug,
            side=position.side,
            size=position.size,
            entry_price=position.entry_price,
            current_price=actual_price,
            unrealized_pnl=pnl,
            direction=position.direction,
        ))

        # Remove position
        side = "YES" if position.direction == "UP" else "NO"
        pos_key = (market.slug, side)
        self._positions.pop(pos_key, None)

        # Record trade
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
        """Sell *shares_to_sell* shares of a position (partial exit).

        If *shares_to_sell* >= position.size, delegates to sell_position().
        Otherwise reduces the position and credits proceeds.
        """
        if shares_to_sell >= position.size:
            return self.sell_position(market, position, current_price)

        now = datetime.now()
        order_id = f"paper-sell-{uuid.uuid4().hex[:12]}"

        # --- Simulated FOK rejection ---
        self._total_order_attempts += 1
        if random.random() < _REJECTION_RATE:
            self._rejection_count += 1
            if self._console:
                self._console.warning(
                    "[PAPER] Simulated FOK rejection on partial SELL (orderbook too thin)"
                )
            return OrderResponse(
                order_id=order_id, status="REJECTED",
                error_msg="Simulated FOK rejection", timestamp=now,
            )

        # Use latency-delayed price
        current_price = self._latent_price(current_price, "YES" if position.direction == "UP" else "NO")

        actual_price = current_price * (1 - _random_slippage())
        actual_price = max(actual_price, 0.01)

        proceeds = shares_to_sell * actual_price
        cost = shares_to_sell * position.entry_price
        pnl = proceeds - cost

        self._balance += proceeds
        self._resolved_pnls.append(pnl)

        # Reduce position in-place.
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
        if self._console:
            verb = "profit" if pnl >= 0 else "loss"
            self._console.trade_sell(
                f"[PAPER] Sold {shares_to_sell:.0f}/{position.size + shares_to_sell:.0f} "
                f"{position.direction} shares at {format_usd(actual_price)} "
                f"({verb}: {format_usd(pnl)})"
            )

        return OrderResponse(order_id=order_id, status="FILLED", timestamp=now)


    def resolve_market(self, market: MarketInfo, outcome: str) -> float:
        """Resolve paper positions for a market and return PnL.

        If the outcome matches the position side, each share is worth $1.
        Otherwise, shares are worth $0.

        Args:
            market: The market being resolved.
            outcome: Resolution outcome — "Up" or "Down".

        Returns:
            Total PnL for this market resolution.
        """
        total_pnl = 0.0
        resolved_keys: list[tuple[str, str]] = []

        # Map outcome to token side: "Up" -> YES wins, "Down" -> NO wins
        winning_side = "YES" if outcome == "Up" else "NO"

        for key, position in self._positions.items():
            slug, _side = key
            if slug != market.slug:
                continue

            amount_spent = position.size * position.entry_price

            if _side == winning_side:
                # Winner: each share worth $1
                payout = position.size * 1.0
                pnl = payout - amount_spent
                self._balance += payout
                if self._console:
                    self._console.profit(f"[PAPER] Made {format_usd(pnl)} profit!")
            else:
                # Loser: shares worth $0
                pnl = -amount_spent
                if self._console:
                    self._console.loss(
                        f"[PAPER] Lost {format_usd(abs(pnl))} on this trade"
                    )

            # Track closed position for dashboard
            settle_price = 1.0 if _side == winning_side else 0.0
            self._closed_positions.append(Position(
                token_id=position.token_id,
                market_slug=position.market_slug,
                side=position.side,
                size=position.size,
                entry_price=position.entry_price,
                current_price=settle_price,
                unrealized_pnl=pnl,
                direction=position.direction,
            ))

            self._resolved_pnls.append(pnl)
            total_pnl += pnl
            resolved_keys.append(key)

        # Remove resolved positions
        for key in resolved_keys:
            del self._positions[key]
        return total_pnl

    # ------------------------------------------------------------------
    # Query interface (matches OrderManager)
    # ------------------------------------------------------------------

    def get_balance(self) -> BalanceInfo:
        """Return current virtual USDC balance.

        Returns:
            BalanceInfo with current balance and full allowance.
        """
        return BalanceInfo(
            usdc_balance=self._balance,
            usdc_allowance=self._balance,
        )

    def get_positions(self) -> List[Position]:
        """Return all open paper positions.

        Returns:
            List of currently held Position objects.
        """
        return list(self._positions.values())

    def get_closed_positions(self) -> List[Position]:
        """Return positions closed during the current market."""
        return list(self._closed_positions)

    def clear_closed_positions(self) -> None:
        """Clear closed positions list (called on market rotation)."""
        self._closed_positions.clear()


    def get_trade_history(self) -> List[Trade]:
        """Return all paper trades executed so far.

        Returns:
            List of Trade objects in chronological order.
        """
        return list(self._trades)

    def get_total_pnl(self) -> float:
        """Return total profit/loss across all resolved trades.

        Returns:
            Sum of all resolved trade PnLs.
        """
        return sum(self._resolved_pnls)

    def get_win_rate(self) -> float:
        """Return win rate as fraction of winning resolved trades.

        Returns:
            Wins / total resolved trades, or 0.0 if no trades resolved.
        """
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
        """Execute a simulated buy order.

        Applies slippage, deducts from balance, creates position and trade.

        Args:
            market: The market to trade on.
            amount: USDC amount to spend.
            current_price: Current token price before slippage.
            side: "YES" for UP, "NO" for DOWN.

        Returns:
            OrderResponse indicating success or rejection.
        """
        now = datetime.now()
        order_id = f"paper-{uuid.uuid4().hex[:12]}"

        # --- Simulated FOK rejection ---
        self._total_order_attempts += 1
        if random.random() < _REJECTION_RATE:
            self._rejection_count += 1
            if self._console:
                self._console.warning(
                    "[PAPER] Simulated FOK rejection on BUY (orderbook too thin)"
                )
            return OrderResponse(
                order_id=order_id, status="REJECTED",
                error_msg="Simulated FOK rejection", timestamp=now,
            )

        # Check balance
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

        # Use latency-delayed price instead of instantaneous price
        current_price = self._latent_price(current_price, side)

        # Apply variable slippage
        actual_price = current_price * (1 + _random_slippage())
        # Cap at $1.00 (max price for binary market)
        actual_price = min(actual_price, 1.0)

        # Calculate shares
        size = amount / actual_price

        # Deduct from balance
        self._balance -= amount

        # Determine token_id based on side
        token_id = market.token_id_yes if side == "YES" else market.token_id_no

        # Create position (or add to existing)
        pos_key = (market.slug, side)
        if pos_key in self._positions:
            existing = self._positions[pos_key]
            # Average in: weighted average entry price
            total_cost = (existing.size * existing.entry_price) + amount
            new_size = existing.size + size
            avg_price = total_cost / new_size
            direction = "UP" if side == "YES" else "DOWN"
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
            direction = "UP" if side == "YES" else "DOWN"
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

        # Record trade
        self._trades.append(
            Trade(
                order_id=order_id,
                market_slug=market.slug,
                side="BUY",
                direction=direction,
                size=size,
                price=actual_price,
                total_cost=amount,
                fee=0.0,
                timestamp=now,
                is_paper=True,
            )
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

    # ------------------------------------------------------------------
    # Realism helpers
    # ------------------------------------------------------------------

    def record_price(self, up_price: float, down_price: float) -> None:
        """Record tick prices for latency simulation.

        Called each tick by the bot loop so the engine can simulate
        execution on a stale price (1-4 ticks behind).
        """
        self._price_buffer["up"].append(up_price)
        self._price_buffer["down"].append(down_price)
        # Keep only last 10 prices to bound memory
        for key in self._price_buffer:
            if len(self._price_buffer[key]) > 10:
                self._price_buffer[key] = self._price_buffer[key][-10:]

    def _latent_price(self, current_price: float, side: str) -> float:
        """Return a price delayed by 1-4 ticks to simulate execution latency.

        In live trading, orders go through rate-limit waits, API calls,
        signing, and round-trips.  By the time the order lands the signal
        price can be stale.
        """
        delay = random.randint(1, 4)
        key = "up" if side == "YES" else "down"
        buf = self._price_buffer.get(key, [])
        if len(buf) >= delay:
            return buf[-delay]
        return current_price  # not enough history yet

    def get_rejection_stats(self) -> dict:
        """Return simulated rejection statistics."""
        rate = (
            (self._rejection_count / self._total_order_attempts * 100.0)
            if self._total_order_attempts > 0
            else 0.0
        )
        return {
            "attempts": self._total_order_attempts,
            "rejections": self._rejection_count,
            "rate": rate,
        }

    def update_position_prices(
        self, market_slug: str, up_price: float, dn_price: float
    ) -> None:
        """Update current_price and unrealized_pnl for open positions on a market.

        Called each tick from the bot loop so that paper positions reflect
        live market prices instead of stale entry-time values.

        Args:
            market_slug: The market slug to update positions for.
            up_price: Current YES (UP) token price.
            dn_price: Current NO (DOWN) token price.
        """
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
