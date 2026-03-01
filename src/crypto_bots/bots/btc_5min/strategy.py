from __future__ import annotations

from crypto_bots.analysis.signals import SignalEngine
from crypto_bots.core.console import BotConsole
from crypto_bots.core.models import StrategyDecision


class BTC5MinStrategy:
    def __init__(
        self,
        console: BotConsole,
        min_edge: float = 0.10,
        momentum_weight: float = 0.40,
        orderbook_weight: float = 0.35,
        odds_weight: float = 0.25,
        decision_threshold: float = 0.20,
    ) -> None:
        self.signal_engine: SignalEngine = SignalEngine(
            console=console, min_edge=min_edge
        )
        self.signal_engine.MOMENTUM_WEIGHT = momentum_weight
        self.signal_engine.ORDERBOOK_WEIGHT = orderbook_weight
        self.signal_engine.ODDS_WEIGHT = odds_weight
        self.signal_engine.DECISION_THRESHOLD = decision_threshold

    def evaluate(
        self,
        indicators: dict[str, float],
        orderbook_metrics: dict[str, float],
        market_odds: dict[str, float],
    ) -> StrategyDecision:
        return self.signal_engine.evaluate(indicators, orderbook_metrics, market_odds)
