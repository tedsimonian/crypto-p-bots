from __future__ import annotations

from datetime import datetime

from ..core.console import BotConsole
from ..core.models import Signal, StrategyDecision, VolatilityContext, VolatilityRegime


class SignalEngine:
    """Flow-following signal engine for 5-minute binary prediction markets.

    Primary strategy: follow orderbook flow and momentum rather than
    contrarian value betting.  Value signal provides position sizing
    guidance but minimal directional influence.

    Weight allocation:
      - Orderbook     (35%): follow market microstructure flow
      - Momentum      (30%): follow BTC direction
      - Odds edge     (20%): our model probability vs market price
      - Value signal  (15%): cheap-token bias for sizing, not direction
    """

    VALUE_WEIGHT: float = 0.15
    ORDERBOOK_WEIGHT: float = 0.35
    MOMENTUM_WEIGHT: float = 0.30
    ODDS_WEIGHT: float = 0.20
    DECISION_THRESHOLD: float = 0.20

    def __init__(self, console: BotConsole, min_edge: float = 0.10):
        self.console: BotConsole = console
        self.min_edge: float = min_edge

    def evaluate(
        self,
        indicators: dict[str, float],
        orderbook_metrics: dict[str, float],
        market_odds: dict[str, float],
        time_remaining_seconds: int = 300,
        *,
        vol_context: VolatilityContext | None = None,
    ) -> StrategyDecision:
        timestamp = datetime.now()

        value_signal, value_note = self._value_signal(
            market_odds, time_remaining_seconds
        )
        orderbook_signal, orderbook_note = self._orderbook_signal(orderbook_metrics)
        momentum_signal, momentum_note = self._momentum_confirmation(
            indicators, market_odds, vol_context
        )

        # Independent probability estimate from BTC position (RSI-based).
        # Previous version derived probability from the value signal itself,
        # causing circular amplification: value→bias→odds→combined.
        rsi = float(indicators.get("rsi_14", 50.0))
        technical_up_probability = self._clamp(
            0.10 + 0.80 * (rsi / 100.0), minimum=0.05, maximum=0.95
        )
        market_signal, edge_up, edge_down, market_note = self._market_odds_signal(
            technical_up_probability, market_odds
        )

        phase, phase_note = self._entry_phase(market_odds, time_remaining_seconds)

        combined_score = self._compute_weighted_score(
            value_signal, orderbook_signal, momentum_signal, market_signal, vol_context
        )
        up_price = self._get_up_price(market_odds)
        effective_threshold = self._compute_effective_threshold(
            combined_score, up_price
        )
        momentum_blocked = self._is_momentum_blocked(indicators, combined_score)

        action, edge = self._decide_action(
            phase,
            up_price,
            momentum_blocked,
            combined_score,
            effective_threshold,
            edge_up,
            edge_down,
        )

        return self._build_decision(
            timestamp,
            value_signal,
            orderbook_signal,
            momentum_signal,
            market_signal,
            value_note,
            orderbook_note,
            momentum_note,
            market_note,
            phase_note,
            momentum_blocked,
            combined_score,
            effective_threshold,
            action,
            edge,
        )

    # ------------------------------------------------------------------
    # evaluate() sub-steps
    # ------------------------------------------------------------------

    def _compute_weighted_score(
        self,
        value_signal: float,
        orderbook_signal: float,
        momentum_signal: float,
        market_signal: float,
        vol_context: VolatilityContext | None,
    ) -> float:
        if vol_context and vol_context.regime == VolatilityRegime.HIGH:
            score = (
                0.10 * value_signal
                + 0.40 * orderbook_signal
                + self.MOMENTUM_WEIGHT * momentum_signal
                + self.ODDS_WEIGHT * market_signal
            )
        else:
            score = (
                self.VALUE_WEIGHT * value_signal
                + self.ORDERBOOK_WEIGHT * orderbook_signal
                + self.MOMENTUM_WEIGHT * momentum_signal
                + self.ODDS_WEIGHT * market_signal
            )
        score = self._dampen_extreme_confidence(score)
        return self._clamp(score)

    @staticmethod
    def _dampen_extreme_confidence(score: float) -> float:
        """Compress scores beyond +/-0.25 — overly confident entries lose.

        In efficient 5-min binary markets, when all signals align strongly
        the price has already moved; the bot buys confirmation, not value.
        Data: "strong" bucket (>=0.30) had 0% win rate over 164 trades.
        """
        _KNEE = 0.25
        _DECAY = 0.30
        if abs(score) <= _KNEE:
            return score
        sign = 1.0 if score > 0 else -1.0
        excess = abs(score) - _KNEE
        return sign * (_KNEE + excess * _DECAY)

    def _compute_effective_threshold(
        self, combined_score: float, up_price: float
    ) -> float:
        if combined_score > 0:
            buy_price = up_price
        elif combined_score < 0:
            buy_price = 1.0 - up_price
        else:
            buy_price = 0.50

        if buy_price < 0.30:
            return 0.10
        if buy_price < 0.40:
            return 0.15
        if buy_price < 0.50:
            return self.DECISION_THRESHOLD
        return 0.40

    def _is_momentum_blocked(
        self, indicators: dict[str, float], combined_score: float
    ) -> bool:
        # Hard gate: block entries when BTC moves strongly AGAINST the
        # value direction.  Fighting a >0.10%/min trend is a knife-catch.
        roc = float(indicators.get("roc_5", 0.0))
        if combined_score > 0 and roc < -0.10:
            return True
        if combined_score < 0 and roc > 0.10:
            return True
        return False

    def _decide_action(
        self,
        phase: str,
        up_price: float,
        momentum_blocked: bool,
        combined_score: float,
        effective_threshold: float,
        edge_up: float,
        edge_down: float,
    ) -> tuple[str, float]:
        cheap_price = min(up_price, 1.0 - up_price)
        hold_edge = max(0.0, edge_up, edge_down)

        if phase == "EXIT":
            return "HOLD", hold_edge
        if phase == "WATCH":
            return "HOLD", hold_edge
        if phase == "SCOUT" and cheap_price >= 0.34:
            return "HOLD", hold_edge
        if phase == "ACTIVE" and cheap_price >= 0.36:
            return "HOLD", hold_edge
        if momentum_blocked:
            return "HOLD", hold_edge
        if combined_score > effective_threshold:
            return "BUY_UP", max(0.0, edge_up)
        if combined_score < -effective_threshold:
            return "BUY_DOWN", max(0.0, edge_down)
        return "HOLD", hold_edge

    def _build_decision(
        self,
        timestamp: datetime,
        value_signal: float,
        orderbook_signal: float,
        momentum_signal: float,
        market_signal: float,
        value_note: str,
        orderbook_note: str,
        momentum_note: str,
        market_note: str,
        phase_note: str,
        momentum_blocked: bool,
        combined_score: float,
        effective_threshold: float,
        action: str,
        edge: float,
    ) -> StrategyDecision:
        signals = [
            Signal(
                name="token_value",
                value=value_signal,
                confidence=abs(value_signal),
                timestamp=timestamp,
            ),
            Signal(
                name="orderbook_imbalance",
                value=orderbook_signal,
                confidence=abs(orderbook_signal),
                timestamp=timestamp,
            ),
            Signal(
                name="momentum_confirm",
                value=momentum_signal,
                confidence=abs(momentum_signal),
                timestamp=timestamp,
            ),
            Signal(
                name="market_odds_edge",
                value=market_signal,
                confidence=abs(market_signal),
                timestamp=timestamp,
            ),
        ]

        gate_tag = " [MOMENTUM BLOCKED]" if momentum_blocked else ""
        reason = (
            f"{value_note}. {orderbook_note}. {momentum_note}. "
            f"{market_note}. {phase_note}.{gate_tag} "
            f"Score {combined_score:+.2f} vs threshold {effective_threshold:.2f}, "
            f"action is {action}."
        )

        return StrategyDecision(
            action=action, edge=edge, signals=signals, reason=reason
        )

    # ------------------------------------------------------------------
    # Value signal (PRIMARY — 40% weight)
    # ------------------------------------------------------------------

    def _value_signal(
        self,
        market_odds: dict[str, float],
        time_remaining_seconds: int,
    ) -> tuple[float, str]:
        """Value-based signal: buy cheap tokens, avoid expensive ones.

        Core insight for binary markets: token price IS risk/reward.
        At $0.30 you get 3.3:1 payout (only need 30% accuracy).
        At $0.70 you get 1.4:1 payout (need 70% accuracy).

        Positive score = buy UP tokens (they're cheap).
        Negative score = buy DOWN tokens (they're cheap).
        Zero = neither side offers value.
        """
        up_price = self._get_up_price(market_odds)
        down_price = 1.0 - up_price

        # Which side is cheaper?
        if up_price < down_price:
            cheap_side = "UP"
            cheap_price = up_price
        else:
            cheap_side = "DOWN"
            cheap_price = down_price

        # Value score: stronger as tokens get cheaper.
        # At 0.50 -> magnitude = 0 (no value edge, fair coin flip)
        # At 0.35 -> magnitude = 0.50 (moderate value)
        # At 0.25 -> magnitude = 0.83 (strong value)
        # At 0.20 -> magnitude = 1.00 (max value)
        value_magnitude = max(0.0, (0.50 - cheap_price) / 0.30)
        value_magnitude = min(1.0, value_magnitude)

        # Direction: positive = buy UP, negative = buy DOWN
        if cheap_side == "DOWN":
            score = -value_magnitude
        else:
            score = value_magnitude

        # Time decay: value signal is stronger early (more time for
        # reversion) and weaker late (less time for recovery).
        if time_remaining_seconds > 200:
            time_factor = 1.0  # full conviction early
        elif time_remaining_seconds > 120:
            time_factor = 0.7  # moderate
        elif time_remaining_seconds > 90:
            time_factor = 0.4  # winding down
        else:
            time_factor = 0.0  # exit window, no new value buys

        score *= time_factor

        # Hard block: if neither side is cheap, zero signal
        if cheap_price >= 0.50:
            score = 0.0
            note = (
                f"Value: no cheap tokens (UP=${up_price:.2f}, DOWN=${down_price:.2f})"
            )
        else:
            payout = 1.0 / cheap_price if cheap_price > 0 else 0.0
            note = (
                f"Value: {cheap_side} at ${cheap_price:.2f} "
                f"({payout:.1f}:1 payout, score {score:+.2f})"
            )

        return self._clamp(score), note

    # ------------------------------------------------------------------
    # Momentum confirmation (GATE — 20% weight)
    # ------------------------------------------------------------------

    def _momentum_confirmation(
        self,
        indicators: dict[str, float],
        market_odds: dict[str, float],
        vol_context: VolatilityContext | None = None,
    ) -> tuple[float, str]:
        """Momentum as a confirmation gate, not a primary driver.

        Checks if momentum is ALIGNED with the value direction:
        - If value says buy UP (UP is cheap), good momentum = BTC
          recovering toward beat or downward momentum stalling.
        - If value says buy DOWN, good momentum = BTC pulling back
          from beat or upward momentum stalling.

        Positive = momentum aligns with value (safe to enter).
        Zero = momentum neutral (still OK to enter).
        Negative = momentum opposes value (reduce size / wait).
        """
        roc = float(indicators.get("roc_5", 0.0))
        rsi = float(indicators.get("rsi_14", 50.0))

        up_price = self._get_up_price(market_odds)
        value_is_up = up_price < 0.50  # value direction

        # Graduated momentum gate (scales with volatility)
        gate_scale = vol_context.momentum_gate_scale if vol_context else 1.0
        gate_threshold = 0.10 * gate_scale
        strong_trend = abs(roc) > gate_threshold

        if value_is_up:
            # We want to buy UP. BTC recovering (roc > 0) confirms value.
            if roc > 0.02:
                score = 0.5
                note = "Momentum: BTC recovering toward beat (confirming UP value)"
            elif abs(roc) <= 0.02:
                score = 0.2
                note = "Momentum: stalled, possible reversal toward beat"
            elif strong_trend:
                score = -0.6
                note = (
                    f"Momentum: strong move away from beat "
                    f"(ROC {roc:+.2f}%) — knife-catch risk"
                )
            else:
                score = -0.3
                note = "Momentum: drifting against value direction"
        else:
            # We want to buy DOWN. BTC pulling back (roc < 0) confirms value.
            if roc < -0.02:
                score = -0.5
                note = "Momentum: BTC pulling back from beat (confirming DOWN value)"
            elif abs(roc) <= 0.02:
                score = -0.2
                note = "Momentum: stalled, possible reversal from beat"
            elif strong_trend:
                score = 0.6
                note = (
                    f"Momentum: strong move above beat "
                    f"(ROC {roc:+.2f}%) — knife-catch risk"
                )
            else:
                score = 0.3
                note = "Momentum: drifting against value direction"

        note += f" (pos {rsi:.0f}, roc {roc:+.2f}%)"
        return self._clamp(score), note

    # ------------------------------------------------------------------
    # Orderbook signal (SECONDARY — 25% weight, unchanged logic)
    # ------------------------------------------------------------------

    def _orderbook_signal(
        self, orderbook_metrics: dict[str, float]
    ) -> tuple[float, str]:
        imbalance = float(orderbook_metrics.get("imbalance", 0.5))

        if imbalance >= 0.65:
            orderbook_score = 1.0
        elif imbalance <= 0.35:
            orderbook_score = -1.0
        else:
            orderbook_score = (imbalance - 0.5) / 0.15

        orderbook_score = self._clamp(orderbook_score)
        note = (
            "Order book shows heavier buying"
            if orderbook_score > 0.1
            else "Order book shows heavier selling"
            if orderbook_score < -0.1
            else "Order book is balanced"
        )
        return orderbook_score, f"{note} (imbalance {imbalance:.2f})"

    # ------------------------------------------------------------------
    # Market odds signal (TERTIARY — 15% weight)
    # ------------------------------------------------------------------

    def _market_odds_signal(
        self,
        technical_up_probability: float,
        market_odds: dict[str, float],
    ) -> tuple[float, float, float, str]:
        market_up_probability = self._get_up_price(market_odds)
        market_down_probability = 1.0 - market_up_probability

        technical_down_probability = 1.0 - technical_up_probability
        edge_up = technical_up_probability - market_up_probability
        edge_down = technical_down_probability - market_down_probability

        if edge_up > self.min_edge:
            odds_score = self._clamp(edge_up / self.min_edge)
            note = (
                f"Our model sees better UP value "
                f"({technical_up_probability:.0%} vs market "
                f"{market_up_probability:.0%})"
            )
        elif edge_down > self.min_edge:
            odds_score = -self._clamp(edge_down / self.min_edge)
            note = (
                f"Our model sees better DOWN value "
                f"({technical_down_probability:.0%} vs market "
                f"{market_down_probability:.0%})"
            )
        else:
            odds_score = 0.0
            note = (
                f"Market odds are close to our view "
                f"({technical_up_probability:.0%} vs market "
                f"{market_up_probability:.0%})"
            )

        return odds_score, edge_up, edge_down, note

    # ------------------------------------------------------------------
    # Entry phase gating
    # ------------------------------------------------------------------

    def _entry_phase(
        self,
        market_odds: dict[str, float],
        time_remaining_seconds: int,
    ) -> tuple[str, str]:
        """Determine the current entry phase based on time remaining.

        Returns (phase_name, description) where phase_name is one of:
          WATCH  (300-240s): Observe only. No entries — market not settled.
          SCOUT  (240-180s): Buy if tokens < $0.34 with confirmation.
          ACTIVE (180-90s):  Normal value-based trading (< $0.36).
          EXIT   (90-0s):    No new entries. Sell all positions.
        """
        if time_remaining_seconds >= 260:
            return "WATCH", "Phase: WATCH (observing, no entries)"
        elif time_remaining_seconds >= 200:
            return "SCOUT", "Phase: SCOUT (value buys with confirmation)"
        elif time_remaining_seconds >= 90:
            return "ACTIVE", "Phase: ACTIVE (normal value trading)"
        else:
            return "EXIT", "Phase: EXIT (no new entries)"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _get_up_price(market_odds: dict[str, float]) -> float:
        """Extract and clamp the UP token price from market odds."""
        raw = float(
            market_odds.get(
                "up_probability",
                market_odds.get("yes_price", market_odds.get("up_price", 0.5)),
            )
        )
        return max(0.0, min(1.0, raw))

    @staticmethod
    def _clamp(value: float, minimum: float = -1.0, maximum: float = 1.0) -> float:
        return max(minimum, min(maximum, value))
