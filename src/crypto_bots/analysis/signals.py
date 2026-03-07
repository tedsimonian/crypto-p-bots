from __future__ import annotations

from datetime import datetime

from ..core.console import BotConsole
from ..core.models import Signal, StrategyDecision, VolatilityContext, VolatilityRegime


class SignalEngine:
    """Value-first signal engine for 5-minute binary prediction markets.

    Primary strategy: buy cheap tokens (favorable risk/reward) rather than
    chasing momentum.  Momentum serves as a confirmation gate, not a driver.

    Weight allocation:
      - Value signal  (40%): buy whichever token is cheap
      - Orderbook     (25%): market microstructure confirmation
      - Momentum      (20%): confirmation / gate — don't fight strong trends
      - Odds edge     (15%): our model probability vs market price
    """

    VALUE_WEIGHT: float = 0.40
    ORDERBOOK_WEIGHT: float = 0.25
    MOMENTUM_WEIGHT: float = 0.20
    ODDS_WEIGHT: float = 0.15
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
        macro_trend_change_pct: float = 0.0,
        macro_trend_weight: float = 0.0,
    ) -> StrategyDecision:
        timestamp = datetime.now()

        # Primary signal: token value (buy cheap side)
        value_signal, value_note = self._value_signal(
            market_odds, time_remaining_seconds
        )

        # Secondary: orderbook microstructure
        orderbook_signal, orderbook_note = self._orderbook_signal(orderbook_metrics)

        # Confirmation gate: momentum (retooled — confirms value direction)
        momentum_signal, momentum_note = self._momentum_confirmation(
            indicators, market_odds, vol_context
        )

        # Independent probability estimate from BTC position (RSI-like
        # window score).  Previous version derived probability from the
        # value signal itself, causing circular amplification: value→bias→
        # odds→combined all reinforced the same direction.
        rsi = float(indicators.get("rsi_14", 50.0))
        technical_up_probability = self._clamp(
            0.10 + 0.80 * (rsi / 100.0), minimum=0.05, maximum=0.95
        )
        market_signal, edge_up, edge_down, market_note = self._market_odds_signal(
            technical_up_probability, market_odds
        )

        # Phase-based entry gating
        phase, phase_note = self._entry_phase(market_odds, time_remaining_seconds)

        # Weighted combination (adjust by volatility regime)
        if vol_context and vol_context.regime == VolatilityRegime.HIGH:
            # HIGH volatility: reduce value, increase orderbook weight
            combined_score = (
                0.30 * value_signal
                + 0.35 * orderbook_signal
                + self.MOMENTUM_WEIGHT * momentum_signal
                + self.ODDS_WEIGHT * market_signal
            )
        else:
            # NORMAL/LOW volatility: standard weights
            combined_score = (
                self.VALUE_WEIGHT * value_signal
                + self.ORDERBOOK_WEIGHT * orderbook_signal
                + self.MOMENTUM_WEIGHT * momentum_signal
                + self.ODDS_WEIGHT * market_signal
            )
        combined_score = self._clamp(combined_score)

        # Macro trend adjustment: configurable up to ±0.1
        macro_score = self._calculate_macro_score(macro_trend_change_pct)
        macro_adjustment = macro_score * macro_trend_weight * 0.1
        combined_score = self._clamp(combined_score + macro_adjustment)

        # Position-based dampening: when BTC is far from beat, token
        # pricing reflects fundamental probability.  Contrarian value
        # buys become progressively riskier because the cheap token is
        # cheap for a REASON (BTC is strongly directional).
        # Scale thresholds by volatility: wider ranges in high vol.
        dampening_scale = vol_context.dampening_scale if vol_context else 1.0
        rsi_distance = abs(rsi - 50.0)
        threshold_start = 20.0 * dampening_scale
        threshold_moderate = 30.0 * dampening_scale
        threshold_strong = 40.0 * dampening_scale
        
        if rsi_distance <= threshold_start:
            position_factor = 1.0
        elif rsi_distance <= threshold_moderate:
            position_factor = 0.5
        elif rsi_distance <= threshold_strong:
            position_factor = 0.15
        else:
            position_factor = 0.0

        # Direction-dependent threshold: the token we'd BUY determines
        # the conviction bar, not the cheapest token on either side.
        up_price = self._get_up_price(market_odds)
        if combined_score > 0:
            buy_price = up_price              # buying UP
        elif combined_score < 0:
            buy_price = 1.0 - up_price        # buying DOWN
        else:
            buy_price = 0.50
        if buy_price < 0.30:
            effective_threshold = 0.10         # deep value — low bar
        elif buy_price < 0.40:
            effective_threshold = 0.15         # value zone
        elif buy_price < 0.50:
            effective_threshold = self.DECISION_THRESHOLD  # fair value
        else:
            effective_threshold = 0.40         # expensive — very high bar

        # Hard momentum gate: block entries when BTC is moving strongly
        # AGAINST the value direction.  In 5-minute binary markets,
        # fighting a >0.10% per-minute trend is a knife-catch —
        # the cheap token is cheap because BTC is running away from beat.
        # Soft 20% weight was insufficient; this hard gate prevents entry.
        roc = float(indicators.get("roc_5", 0.0))
        momentum_blocked = False
        if combined_score > 0 and roc < -0.10:
            # Want to buy UP but BTC dropping hard
            momentum_blocked = True
        elif combined_score < 0 and roc > 0.10:
            # Want to buy DOWN but BTC surging hard
            momentum_blocked = True

        # Phase gating: Watch/Scout restrict entries; Exit blocks all.
        # WATCH: deep value only — token must be < $0.30 (3.3:1+ payout).
        # SCOUT: moderate value — token must be < $0.40.
        # Previous gate used 0.45 which let nearly everything through,
        # causing 100% of trades to fire in WATCH phase (first 10 seconds).
        cheap_price = min(up_price, 1.0 - up_price)
        if phase == "EXIT":
            action = "HOLD"
            edge = max(0.0, edge_up, edge_down)
        elif phase == "WATCH" and cheap_price >= 0.30:
            action = "HOLD"
            edge = max(0.0, edge_up, edge_down)
        elif phase == "SCOUT" and cheap_price >= 0.40:
            action = "HOLD"
            edge = max(0.0, edge_up, edge_down)
        elif momentum_blocked:
            action = "HOLD"
            edge = max(0.0, edge_up, edge_down)
        elif combined_score > effective_threshold:
            action = "BUY_UP"
            edge = max(0.0, edge_up)
        elif combined_score < -effective_threshold:
            action = "BUY_DOWN"
            edge = max(0.0, edge_down)
        else:
            action = "HOLD"
            edge = max(0.0, edge_up, edge_down)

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

        momentum_gate_note = " [MOMENTUM BLOCKED]" if momentum_blocked else ""
        macro_note = (
            f" [Macro: {macro_trend_change_pct:+.2f}% -> {macro_adjustment:+.2f}]"
            if macro_trend_weight > 0
            else ""
        )
        reason = (
            f"{value_note}. {orderbook_note}. {momentum_note}. "
            f"{market_note}. {phase_note}.{momentum_gate_note}{macro_note} "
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
          WATCH  (300-240s): Observe only. Buy only deep value (< $0.30).
          SCOUT  (240-180s): Buy if tokens < $0.40 and momentum stalling.
          ACTIVE (180-90s):  Normal value-based trading.
          EXIT   (90-0s):    No new entries. Manage existing positions.
        """
        if time_remaining_seconds >= 260:
            return "WATCH", "Phase: WATCH (observing, deep-value only)"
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

    def _calculate_macro_score(self, pct_change: float) -> float:
        """Calculate a -1 to 1 score from a macro price change percentage.

        Normalization: ±2% change maps to ±1.0, clamped at ±1.0.
        """
        return self._clamp(pct_change / 2.0)
