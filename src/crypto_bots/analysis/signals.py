from __future__ import annotations

from datetime import datetime

from ..core.console import BotConsole
from ..core.models import Signal, StrategyDecision


class SignalEngine:
    MOMENTUM_WEIGHT: float = 0.35
    ORDERBOOK_WEIGHT: float = 0.35
    ODDS_WEIGHT: float = 0.30
    DECISION_THRESHOLD: float = 0.20

    def __init__(self, console: BotConsole, min_edge: float = 0.10):
        self.console: BotConsole = console
        self.min_edge: float = min_edge

    def evaluate(
        self,
        indicators: dict[str, float],
        orderbook_metrics: dict[str, float],
        market_odds: dict[str, float],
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

        combined_score = (
            self.MOMENTUM_WEIGHT * momentum_signal
            + self.ORDERBOOK_WEIGHT * orderbook_signal
            + self.ODDS_WEIGHT * market_signal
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
        ]

        reason = (
            f"{momentum_note}. {orderbook_note}. {market_note}. "
            f"Overall score is {combined_score:+.2f}, so action is {action}."
        )

        return StrategyDecision(
            action=action, edge=edge, signals=signals, reason=reason
        )

    def _momentum_signal(self, indicators: dict[str, float]) -> tuple[float, str]:
        rsi = float(indicators.get("rsi_14", 50.0))
        ema_9 = float(indicators.get("ema_9", 0.0))
        ema_21 = float(indicators.get("ema_21", 0.0))
        close_price = float(indicators.get("close", indicators.get("price", 0.0)))
        roc_5 = float(indicators.get("roc_5", 0.0))

        rsi_component = 0.0
        if rsi < 30.0:
            rsi_component = 1.0
        elif rsi > 70.0:
            rsi_component = -1.0
        elif rsi < 45.0:
            rsi_component = 0.3
        elif rsi > 55.0:
            rsi_component = -0.3

        ema_component = 0.0
        if close_price > ema_9 > ema_21:
            ema_component = 0.5
        elif close_price < ema_9 < ema_21:
            ema_component = -0.5

        roc_component = 0.0
        if roc_5 > 0.3:
            roc_component = 0.3
        elif roc_5 < -0.3:
            roc_component = -0.3

        momentum_score = self._clamp(rsi_component + ema_component + roc_component)

        direction = (
            "upward"
            if momentum_score > 0.1
            else "downward"
            if momentum_score < -0.1
            else "flat"
        )
        note = f"Bitcoin momentum looks {direction} (RSI {rsi:.1f}, ROC {roc_5:+.2f}%)"
        return momentum_score, note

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

    @staticmethod
    def _clamp(value: float, minimum: float = -1.0, maximum: float = 1.0) -> float:
        return max(minimum, min(maximum, value))
