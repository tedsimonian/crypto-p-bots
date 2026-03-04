from __future__ import annotations

from datetime import datetime

from ..core.console import BotConsole
from ..core.models import Signal, StrategyDecision


class SignalEngine:
    MOMENTUM_WEIGHT: float = 0.35
    ORDERBOOK_WEIGHT: float = 0.35
    ODDS_WEIGHT: float = 0.30
    DECISION_THRESHOLD: float = 0.20
    REVERSION_WEIGHT: float = 0.15
    ML_WEIGHT: float = 0.20

    def __init__(self, console: BotConsole, min_edge: float = 0.10):
        self.console: BotConsole = console
        self.min_edge: float = min_edge

    def evaluate(
        self,
        indicators: dict[str, float],
        orderbook_metrics: dict[str, float],
        market_odds: dict[str, float],
        time_remaining_seconds: int = 300,
        ml_signal: float = 0.0,
    ) -> StrategyDecision:
        timestamp = datetime.now()

        momentum_signal, momentum_note = self._momentum_signal(indicators)
        orderbook_signal, orderbook_note = self._orderbook_signal(orderbook_metrics)

        technical_bias = self._clamp((momentum_signal + orderbook_signal) / 2.0)
        technical_up_probability = self._clamp(
            0.5 + 0.5 * technical_bias, minimum=0.0, maximum=1.0
        )

        market_signal, edge_up, edge_down, market_note = self._market_odds_signal(
            technical_up_probability,
            market_odds,
        )

        reversion_signal, reversion_note = self._mean_reversion_signal(
            market_odds, indicators, time_remaining_seconds
        )

        combined_score = (
            self.MOMENTUM_WEIGHT * momentum_signal
            + self.ORDERBOOK_WEIGHT * orderbook_signal
            + self.ODDS_WEIGHT * market_signal
            + self.REVERSION_WEIGHT * reversion_signal
            + (self.ML_WEIGHT * ml_signal if ml_signal != 0.0 else 0.0)
        )
        combined_score = self._clamp(combined_score)

        if combined_score > self.DECISION_THRESHOLD:
            action = "BUY_UP"
            edge = max(0.0, edge_up)
        elif combined_score < -self.DECISION_THRESHOLD:
            action = "BUY_DOWN"
            edge = max(0.0, edge_down)
        else:
            action = "HOLD"
            edge = max(0.0, edge_up, edge_down)

        signals = [
            Signal(
                name="btc_momentum",
                value=momentum_signal,
                confidence=abs(momentum_signal),
                timestamp=timestamp,
            ),
            Signal(
                name="orderbook_imbalance",
                value=orderbook_signal,
                confidence=abs(orderbook_signal),
                timestamp=timestamp,
            ),
            Signal(
                name="market_odds_edge",
                value=market_signal,
                confidence=abs(market_signal),
                timestamp=timestamp,
            ),
            Signal(
                name="mean_reversion",
                value=reversion_signal,
                confidence=abs(reversion_signal),
                timestamp=timestamp,
            ),
            Signal(
                name="ml_prediction",
                value=ml_signal,
                confidence=abs(ml_signal),
                timestamp=timestamp,
            ),
        ]

        ml_note = f"ML signal: {ml_signal:+.2f}. " if ml_signal != 0.0 else ""
        reason = (
            f"{momentum_note}. {orderbook_note}. {market_note}. "
            f"{reversion_note}. {ml_note}"
            f"Overall score is {combined_score:+.2f}, so action is {action}."
        )

        return StrategyDecision(
            action=action, edge=edge, signals=signals, reason=reason
        )

    def _momentum_signal(self, indicators: dict[str, float]) -> tuple[float, str]:
        """Trend-following momentum signal for 5-min binary markets.

        Uses window-based data (BTC position relative to beat price, short/
        long averages, rate of change, BB bands, VWAP).
        Higher scores = bullish = BUY_UP.
        """
        rsi = float(indicators.get("rsi_14", 50.0))
        ema_short = float(indicators.get("ema_9", 0.0))
        ema_long = float(indicators.get("ema_21", 0.0))
        close_price = float(indicators.get("close", 0.0))
        roc = float(indicators.get("roc_5", 0.0))
        bb_upper = float(indicators.get("bb_upper", 0.0))
        bb_lower = float(indicators.get("bb_lower", 0.0))
        vwap = float(indicators.get("vwap", 0.0))

        # Position component: BTC above beat → bullish (trend-following).
        # rsi_14 is repurposed as a 0-100 window position score.
        position_component = 0.0
        if rsi >= 70.0:
            position_component = 1.0   # well above beat
        elif rsi >= 55.0:
            position_component = 0.4   # above beat
        elif rsi <= 30.0:
            position_component = -1.0  # well below beat
        elif rsi <= 45.0:
            position_component = -0.4  # below beat

        # Trend component: short avg > long avg = accelerating.
        trend_component = 0.0
        if close_price > 0 and ema_short > 0 and ema_long > 0:
            if close_price > ema_short > ema_long:
                trend_component = 0.5
            elif close_price < ema_short < ema_long:
                trend_component = -0.5
            elif ema_short > ema_long:
                trend_component = 0.2
            elif ema_short < ema_long:
                trend_component = -0.2

        # Rate of change component: strong recent moves.
        roc_component = 0.0
        if roc > 0.05:
            roc_component = min(0.5, roc * 5.0)   # +0.1% → 0.5
        elif roc < -0.05:
            roc_component = max(-0.5, roc * 5.0)  # -0.1% → -0.5

        # Bollinger Band %B component: price position within bands.
        bb_component = 0.0
        if bb_upper > bb_lower > 0 and close_price > 0:
            bb_pct_b = (close_price - bb_lower) / (bb_upper - bb_lower)
            if bb_pct_b > 0.8:
                bb_component = 0.3   # near upper band → bullish continuation
            elif bb_pct_b < 0.2:
                bb_component = -0.3  # near lower band → bearish continuation

        # VWAP distance: price above VWAP = institutional buying pressure.
        vwap_component = 0.0
        if vwap > 0 and close_price > 0:
            vwap_dist = (close_price - vwap) / vwap * 100.0
            vwap_component = max(-0.2, min(0.2, vwap_dist * 2.0))

        momentum_score = self._clamp(
            position_component + trend_component + roc_component
            + bb_component + vwap_component
        )

        direction = (
            "upward"
            if momentum_score > 0.1
            else "downward"
            if momentum_score < -0.1
            else "flat"
        )
        note = (
            f"Window momentum {direction} "
            f"(pos {rsi:.0f}, trend {trend_component:+.1f}, roc {roc:+.2f}%"
            f", bb {bb_component:+.1f}, vwap {vwap_component:+.1f})"
        )
        return momentum_score, note

    def _orderbook_signal(
        self, orderbook_metrics: dict[str, float]
    ) -> tuple[float, str]:
        imbalance = float(orderbook_metrics.get("imbalance", 0.5))
        pressure_ratio = float(orderbook_metrics.get("pressure_ratio", 1.0))
        spread = float(orderbook_metrics.get("spread", 0.0))

        if imbalance >= 0.65:
            orderbook_score = 1.0
        elif imbalance <= 0.35:
            orderbook_score = -1.0
        else:
            orderbook_score = (imbalance - 0.5) / 0.15

        # Pressure ratio confirmation (top-10 depth).
        # ratio > 1.2 = more bid depth → confirms UP; < 0.8 = confirms DOWN.
        pressure_bias = max(-0.3, min(0.3, (pressure_ratio - 1.0) * 0.5))
        orderbook_score = self._clamp(orderbook_score + pressure_bias)

        # Wide spread = thin book = lower conviction.
        if spread > 0.06:
            orderbook_score *= 0.5

        orderbook_score = self._clamp(orderbook_score)
        note = (
            "Order book shows heavier buying"
            if orderbook_score > 0.1
            else "Order book shows heavier selling"
            if orderbook_score < -0.1
            else "Order book is balanced"
        )
        return orderbook_score, f"{note} (imb {imbalance:.2f}, pr {pressure_ratio:.2f}, sprd {spread:.3f})"

    def _market_odds_signal(
        self,
        technical_up_probability: float,
        market_odds: dict[str, float],
    ) -> tuple[float, float, float, str]:
        market_up_probability = float(
            market_odds.get(
                "up_probability",
                market_odds.get("yes_price", market_odds.get("up_price", 0.5)),
            )
        )
        market_up_probability = self._clamp(
            market_up_probability, minimum=0.0, maximum=1.0
        )
        market_down_probability = 1.0 - market_up_probability

        technical_down_probability = 1.0 - technical_up_probability
        edge_up = technical_up_probability - market_up_probability
        edge_down = technical_down_probability - market_down_probability

        if edge_up > self.min_edge:
            odds_score = self._clamp(edge_up / self.min_edge)
            note = f"Our model sees better UP value ({technical_up_probability:.0%} vs market {market_up_probability:.0%})"
        elif edge_down > self.min_edge:
            odds_score = -self._clamp(edge_down / self.min_edge)
            note = f"Our model sees better DOWN value ({technical_down_probability:.0%} vs market {market_down_probability:.0%})"
        else:
            odds_score = 0.0
            note = f"Market odds are close to our view ({technical_up_probability:.0%} vs market {market_up_probability:.0%})"

        return odds_score, edge_up, edge_down, note

    def _mean_reversion_signal(
        self,
        market_odds: dict[str, float],
        indicators: dict[str, float],
        time_remaining_seconds: int,
    ) -> tuple[float, str]:
        """Contrarian signal at price extremes in early window.

        Fires when: market deviates > 0.20 from 0.50, we're in the first
        2 minutes (> 180s remaining), and momentum has stalled (|ROC| < 0.02).
        """
        market_up = float(
            market_odds.get(
                "up_probability",
                market_odds.get("yes_price", market_odds.get("up_price", 0.5)),
            )
        )
        market_up = self._clamp(market_up, minimum=0.0, maximum=1.0)
        deviation = market_up - 0.50
        roc = float(indicators.get("roc_5", 0.0))

        # Gate 1: must be in first 2 minutes of window
        if time_remaining_seconds < 180:
            return 0.0, "Reversion: outside early window"

        # Gate 2: market price must be extreme (> 0.20 from midpoint)
        if abs(deviation) < 0.20:
            return 0.0, f"Reversion: deviation {deviation:+.2f} not extreme"

        # Gate 3: momentum must be stalled
        if abs(roc) >= 0.02:
            return 0.0, f"Reversion: momentum still active (ROC {roc:+.3f}%)"

        # Contrarian score: positive deviation → sell UP (negative score)
        score = self._clamp(-deviation * 2.0)
        side = "DOWN" if deviation > 0 else "UP"
        note = (
            f"Reversion: extreme {deviation:+.2f}, stalled momentum → "
            f"contrarian {side} (score {score:+.2f})"
        )
        return score, note

    @staticmethod
    def _clamp(value: float, minimum: float = -1.0, maximum: float = 1.0) -> float:
        return max(minimum, min(maximum, value))
