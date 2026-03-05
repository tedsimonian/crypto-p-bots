from __future__ import annotations

from crypto_bots.analysis.signals import SignalEngine
from crypto_bots.core.console import BotConsole
from crypto_bots.core.models import StrategyDecision


class BTC5MinStrategy:
    def __init__(
        self,
        console: BotConsole,
        min_edge: float = 0.10,
        value_weight: float = 0.40,
        orderbook_weight: float = 0.25,
        momentum_weight: float = 0.20,
        odds_weight: float = 0.15,
        decision_threshold: float = 0.20,
    ) -> None:
        self.signal_engine: SignalEngine = SignalEngine(
            console=console, min_edge=min_edge
        )
        self.signal_engine.VALUE_WEIGHT = value_weight
        self.signal_engine.ORDERBOOK_WEIGHT = orderbook_weight
        self.signal_engine.MOMENTUM_WEIGHT = momentum_weight
        self.signal_engine.ODDS_WEIGHT = odds_weight
        self.signal_engine.DECISION_THRESHOLD = decision_threshold

    def evaluate(
        self,
        indicators: dict[str, float],
        orderbook_metrics: dict[str, float],
        market_odds: dict[str, float],
        time_remaining_seconds: int = 300,
        ml_signal: float = 0.0,
        is_anomaly: bool = False,
        anomaly_penalty: float = 0.0,
        ml_weight: float | None = None,
    ) -> StrategyDecision:
        return self.signal_engine.evaluate(
            indicators,
            orderbook_metrics,
            market_odds,
            time_remaining_seconds=time_remaining_seconds,
            ml_signal=ml_signal,
            is_anomaly=is_anomaly,
            anomaly_penalty=anomaly_penalty,
            ml_weight=ml_weight,
        )
