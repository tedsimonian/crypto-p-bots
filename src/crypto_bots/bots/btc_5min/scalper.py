from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from crypto_bots.core.models import Signal, StrategyDecision

if TYPE_CHECKING:
    from crypto_bots.core.models import Position, VolatilityContext


@dataclass
class ScalpAction:
    direction: str  # "UP" or "DOWN"
    action: str  # "SELL"
    reason: str
    pnl_pct: float


class ScalperStrategy:
    """Momentum-following pyramid scalper for 5-minute binary markets.

    Detects which direction has strong orderbook + price momentum,
    pyramids into that direction, and takes profit on individual lots.
    On momentum reversal, closes everything and flips.
    """

    _DEFAULT_TP_PCT: float = 3.0
    _CONVICTION_SECONDS: int = 60
    _HARD_EXIT_SECONDS: int = 60
    _MOMENTUM_THRESHOLD: float = 0.20
    _POSITION_STOP_PCT: float = 0.08
    _PRICE_HISTORY_LEN: int = 20
    _TREND_LOOKBACK: int = 5

    _MIN_VIABLE_PRICE: float = 0.20
    _MAX_VIABLE_PRICE: float = 0.80
    _MAX_EXPOSURE_PER_DIR: float = 100.0
    _REVERSAL_COOLDOWN_TICKS: int = 2

    def __init__(self, tp_pct: float | None = None) -> None:
        self.tp_pct: float = tp_pct if tp_pct is not None else self._DEFAULT_TP_PCT
        self._tp_frac: float = self.tp_pct / 100.0
        self._price_history: list[float] = []
        self._current_bias: str | None = None
        self._momentum_score: float = 0.0
        self._exposure: dict[str, float] = {"UP": 0.0, "DOWN": 0.0}
        self._cooldown_ticks: int = 0

    def reset_market(self) -> None:
        self._price_history.clear()
        self._current_bias = None
        self._momentum_score = 0.0
        self._exposure = {"UP": 0.0, "DOWN": 0.0}
        self._cooldown_ticks = 0

    def record_buy(self, direction: str, cost: float) -> None:
        self._exposure[direction] = self._exposure.get(direction, 0.0) + cost

    def record_sell(self, direction: str, cost: float) -> None:
        self._exposure[direction] = max(0.0, self._exposure.get(direction, 0.0) - cost)

    # ------------------------------------------------------------------
    # evaluate: decide whether to BUY (and which direction)
    # ------------------------------------------------------------------

    def evaluate(
        self,
        indicators: dict[str, float],
        orderbook_metrics: dict[str, float],
        market_odds: dict[str, float],
        time_remaining_seconds: int = 300,
        vol_context: VolatilityContext | None = None,
    ) -> StrategyDecision:
        up_price = _get_up_price(market_odds)
        self._track_price(up_price)

        if self._cooldown_ticks > 0:
            self._cooldown_ticks -= 1
            return _hold("reversal cooldown")

        ob_imbalance = orderbook_metrics.get("imbalance", 0.5)
        self._momentum_score = self._compute_momentum(up_price, ob_imbalance)
        direction = "UP" if self._momentum_score > 0 else "DOWN"
        strength = abs(self._momentum_score)
        token_price = up_price if direction == "UP" else (1.0 - up_price)

        if time_remaining_seconds < self._HARD_EXIT_SECONDS:
            return _hold("hard exit zone")

        if not self._price_is_viable(token_price):
            return _hold(f"price {token_price:.2f} outside viable range")

        if self._exposure.get(direction, 0.0) >= self._MAX_EXPOSURE_PER_DIR:
            return _hold(f"max exposure ${self._MAX_EXPOSURE_PER_DIR:.0f} reached")

        if time_remaining_seconds < self._CONVICTION_SECONDS:
            if self._current_bias is not None and strength > self._MOMENTUM_THRESHOLD:
                return _buy(self._current_bias, up_price, "conviction: riding winner")
            return _hold("conviction zone: holding")

        if strength < self._MOMENTUM_THRESHOLD:
            return _hold(f"weak momentum ({self._momentum_score:+.2f})")

        self._current_bias = direction
        return _buy(
            direction, up_price, f"momentum {direction} ({self._momentum_score:+.2f})"
        )

    # ------------------------------------------------------------------
    # manage_positions: per-lot TP + reversal close + time exits
    # ------------------------------------------------------------------

    def manage_positions(
        self,
        positions: list[Position],
        market_odds: dict[str, float],
        time_remaining_seconds: int,
    ) -> list[ScalpAction]:
        up_price = _get_up_price(market_odds)
        dn_price = 1.0 - up_price
        actions: list[ScalpAction] = []

        hard_exit = time_remaining_seconds < self._HARD_EXIT_SECONDS

        for pos in positions:
            cur = up_price if pos.direction == "UP" else dn_price
            if pos.entry_price <= 0:
                continue

            pnl_pct = (cur - pos.entry_price) / pos.entry_price

            if hard_exit:
                actions.append(ScalpAction(pos.direction, "SELL", "hard_exit", pnl_pct))
                continue

            if pnl_pct >= self._tp_frac:
                actions.append(ScalpAction(pos.direction, "SELL", "scalp_tp", pnl_pct))
                continue

            if pnl_pct <= -self._POSITION_STOP_PCT:
                actions.append(
                    ScalpAction(pos.direction, "SELL", "position_stop", pnl_pct)
                )
                continue

            if self._is_reversal(pos.direction):
                self._cooldown_ticks = self._REVERSAL_COOLDOWN_TICKS
                actions.append(
                    ScalpAction(pos.direction, "SELL", "momentum_reversal", pnl_pct)
                )
                continue

        return actions

    # ------------------------------------------------------------------
    # Momentum engine
    # ------------------------------------------------------------------

    def _compute_momentum(self, up_price: float, ob_imbalance: float) -> float:
        """Combine price trend + orderbook imbalance into a momentum score.

        Returns positive for UP momentum, negative for DOWN.
        Range roughly -1.0 to +1.0.
        """
        price_trend = self._price_trend()
        ob_signal = (ob_imbalance - 0.5) * 2.0
        return 0.6 * price_trend + 0.4 * ob_signal

    def _price_trend(self) -> float:
        """Price direction over recent ticks. +1 = strongly trending UP, -1 = DOWN."""
        n = self._TREND_LOOKBACK
        if len(self._price_history) < n + 1:
            return 0.0
        recent = self._price_history[-(n + 1) :]
        moves = [recent[i + 1] - recent[i] for i in range(n)]
        avg_move = sum(moves) / n
        return max(-1.0, min(1.0, avg_move / 0.05))

    def _price_is_viable(self, token_price: float) -> bool:
        return self._MIN_VIABLE_PRICE <= token_price <= self._MAX_VIABLE_PRICE

    def _is_reversal(self, held_direction: str) -> bool:
        if self._current_bias is None:
            return False
        if held_direction == self._current_bias:
            return False
        return abs(self._momentum_score) > self._MOMENTUM_THRESHOLD

    def _track_price(self, up_price: float) -> None:
        self._price_history.append(up_price)
        if len(self._price_history) > self._PRICE_HISTORY_LEN:
            self._price_history = self._price_history[-self._PRICE_HISTORY_LEN :]


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def _get_up_price(market_odds: dict[str, float]) -> float:
    raw = float(
        market_odds.get(
            "up_probability",
            market_odds.get("yes_price", market_odds.get("up_price", 0.5)),
        )
    )
    return max(0.0, min(1.0, raw))


def _hold(reason: str) -> StrategyDecision:
    return StrategyDecision(action="HOLD", edge=0.0, signals=[], reason=reason)


def _buy(direction: str, up_price: float, reason: str) -> StrategyDecision:
    action = "BUY_UP" if direction == "UP" else "BUY_DOWN"
    price = up_price if direction == "UP" else (1.0 - up_price)
    return StrategyDecision(
        action=action,
        edge=round(abs(0.50 - price), 4),
        signals=[Signal("scalper_momentum", price, 1.0, datetime.now())],
        reason=reason,
    )
