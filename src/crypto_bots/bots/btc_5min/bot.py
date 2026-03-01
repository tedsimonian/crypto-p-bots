from __future__ import annotations

import socket
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from rich.live import Live

from crypto_bots.analysis.indicators import IndicatorEngine
from crypto_bots.analysis.orderbook import OrderBookAnalyzer, snapshot_from_clob
from crypto_bots.bots.base import BaseBot
from crypto_bots.bots.btc_5min.dashboard import BotDashboard
from crypto_bots.bots.btc_5min.strategy import BTC5MinStrategy
from crypto_bots.core.models import (
    MarketInfo,
    OrderBookSnapshot,
    PriceLevel,
    StrategyDecision,
)
from crypto_bots.feeds.binance import BinanceFeed
from crypto_bots.polymarket.auth import PolymarketAuth
from crypto_bots.polymarket.markets import MarketDiscovery
from crypto_bots.polymarket.paper import PaperTradingEngine
from crypto_bots.polymarket.trading import HeartbeatManager, OrderManager
from crypto_bots.core.rate_limiter import ORDER_LIMITER

if TYPE_CHECKING:
    from crypto_bots.core.config import Settings
    from crypto_bots.core.console import BotConsole
    from crypto_bots.core.models import Position


class BTC5MinBot(BaseBot):
    def __init__(self, settings: "Settings", console: "BotConsole") -> None:
        super().__init__(settings, console)
        self.market_discovery: MarketDiscovery | None = None
        self.execution_engine: OrderManager | PaperTradingEngine | None = None
        self.feed: BinanceFeed | None = None
        self.indicator_engine: IndicatorEngine | None = None
        self.orderbook_analyzer: OrderBookAnalyzer | None = None
        self.strategy: BTC5MinStrategy | None = None
        self.dashboard: BotDashboard | None = None
        self.heartbeat: HeartbeatManager | None = None
        self.client: object | None = None
        self.feed_started: bool = False

        self.current_market: MarketInfo | None = None
        self.current_market_entry_price: float | None = None
        self.current_market_exit_price: float | None = None
        self.skip_current_market: bool = False
        self.order_failures_for_market: int = 0
        self.last_decision: StrategyDecision | None = None
        self.last_market_odds: dict[str, float] = {
            "up_probability": 0.5,
            "down_probability": 0.5,
        }
        self.last_orderbook_metrics: dict[str, float] = {
            "imbalance": 0.5,
            "spread": 0.0,
            "midpoint": 0.5,
            "bid_depth": 0.0,
            "ask_depth": 0.0,
            "pressure_ratio": 1.0,
        }

    def setup(self) -> None:
        # Check internet connectivity before proceeding
        self._check_internet_connectivity()
        
        self.market_discovery = MarketDiscovery(self.settings, self.console)
        self.market_discovery = MarketDiscovery(self.settings, self.console)
        if self.settings.paper_mode:
            self.execution_engine = PaperTradingEngine(console=self.console)
            self.console.info("Running in paper mode with simulated orders")
        else:
            auth = PolymarketAuth(self.settings)
            self.client = auth.get_client()
            self.execution_engine = OrderManager(
                client=self.client,
                console=self.console,
                rate_limiter=ORDER_LIMITER,
            )
            self.heartbeat = HeartbeatManager(
                self.client, self.settings.heartbeat_interval
            )
            self.heartbeat.start()

        self.feed = BinanceFeed(symbol="BTCUSDT", interval="1m")
        self.indicator_engine = IndicatorEngine(console=self.console)
        self.orderbook_analyzer = OrderBookAnalyzer(console=self.console)
        self.strategy = BTC5MinStrategy(
            console=self.console, min_edge=self.settings.min_edge
        )
        self.dashboard = BotDashboard(console=self.console)

    def run_loop(self) -> None:
        if self.market_discovery is None:
            raise RuntimeError("Market discovery is not initialized")
        if self.execution_engine is None:
            raise RuntimeError("Execution engine is not initialized")
        if self.feed is None:
            raise RuntimeError("Feed is not initialized")
        if self.indicator_engine is None:
            raise RuntimeError("Indicator engine is not initialized")
        if self.orderbook_analyzer is None:
            raise RuntimeError("Orderbook analyzer is not initialized")
        if self.strategy is None:
            raise RuntimeError("Strategy is not initialized")
        if self.dashboard is None:
            raise RuntimeError("Dashboard is not initialized")

        with Live(
            self.dashboard.render(self._build_dashboard_state()),
            console=self.console.console,
            refresh_per_second=4,
        ) as live:
            while self.is_running:
                self._ensure_market_selected()
                if self.current_market is None:
                    time.sleep(self.settings.poll_interval)
                    continue

                if self._market_is_closed(self.current_market):
                    self._resolve_and_rotate_market(live)
                    continue

                self._wait_until_window_open(live)
                if not self.is_running:
                    break

                if self._seconds_remaining(self.current_market) < 30:
                    self.skip_current_market = True
                    self._update_dashboard(live)
                    time.sleep(min(self.settings.poll_interval, 3.0))
                    continue

                if not self.feed_started:
                    self.feed.start()
                    self.feed_started = True
                orderbook_snapshot = self._fetch_orderbook(self.current_market)
                candle_history = self.feed.get_history(100)
                indicators = self.indicator_engine.calculate(candle_history)
                latest_candle = self.feed.get_latest()
                indicators["close"] = (
                    latest_candle.close if latest_candle is not None else 0.0
                )
                if (
                    latest_candle is not None
                    and self.current_market_entry_price is None
                ):
                    self.current_market_entry_price = latest_candle.close
                self.last_orderbook_metrics = self.orderbook_analyzer.analyze(
                    orderbook_snapshot
                )
                self.last_market_odds = self._extract_market_odds(orderbook_snapshot)
                self.last_decision = self.strategy.evaluate(
                    indicators=indicators,
                    orderbook_metrics=self.last_orderbook_metrics,
                    market_odds=self.last_market_odds,
                )
                self._maybe_place_trade(self.current_market, self.last_decision)
                self._update_dashboard(live)
                time.sleep(self.settings.poll_interval)

                if self._market_is_closed(self.current_market):
                    self._resolve_and_rotate_market(live)

    def shutdown(self) -> None:
        if isinstance(self.execution_engine, OrderManager):
            try:
                self.execution_engine.cancel_all_orders()
            except Exception as exc:
                self.console.warning(f"Could not cancel open orders: {exc}")

        if self.heartbeat is not None:
            self.heartbeat.stop()

        if self.feed is not None:
            try:
                self.feed.stop()
                self.feed_started = False
            except Exception:
                pass

        if isinstance(self.execution_engine, PaperTradingEngine):
            total_pnl = self.execution_engine.get_total_pnl()
            if total_pnl >= 0:
                self.console.profit(f"Final paper trading profit: ${total_pnl:.2f}")
            else:
                self.console.loss(f"Final paper trading loss: ${abs(total_pnl):.2f}")
        else:
            self.console.info(
                "Final PnL summary is available on your Polymarket account history"
            )

    def _ensure_market_selected(self) -> None:
        if self.current_market is not None:
            return
        if self.market_discovery is None:
            return
        self.current_market = self.market_discovery.wait_for_next_market()
        self.current_market_entry_price = None
        self.current_market_exit_price = None
        self.skip_current_market = False
        self.order_failures_for_market = 0

    def _wait_until_window_open(self, live: Live) -> None:
        if self.current_market is None:
            return
        while self.is_running and self.current_market is not None:
            remaining_to_start = (
                self.current_market.start_time - datetime.now(timezone.utc)
            ).total_seconds()
            if remaining_to_start <= 0:
                return
            self._update_dashboard(live)
            time.sleep(min(self.settings.poll_interval, max(1.0, remaining_to_start)))

    def _fetch_orderbook(self, market: MarketInfo) -> OrderBookSnapshot:
        if self.settings.paper_mode or not isinstance(
            self.execution_engine, OrderManager
        ):
            return self._synthetic_orderbook_from_feed()

        try:
            raw_book = self.execution_engine.client.get_order_book(market.token_id_yes)
            return snapshot_from_clob(raw_book)
        except Exception as exc:
            self.console.warning(
                f"Could not fetch live order book, using fallback snapshot: {exc}"
            )
            return self._synthetic_orderbook_from_feed()

    def _synthetic_orderbook_from_feed(self) -> OrderBookSnapshot:
        midpoint = 0.5
        if self.feed is not None:
            candles = self.feed.get_history(6)
            if len(candles) >= 2:
                first_close = candles[0].close
                last_close = candles[-1].close
                if first_close > 0:
                    change = (last_close - first_close) / first_close
                    midpoint = max(0.05, min(0.95, 0.5 + (change * 10)))

        spread = 0.02
        best_bid = max(0.01, midpoint - (spread / 2))
        best_ask = min(0.99, midpoint + (spread / 2))
        bids = [
            PriceLevel(price=best_bid, size=100.0),
            PriceLevel(price=max(0.01, best_bid - 0.01), size=80.0),
        ]
        asks = [
            PriceLevel(price=best_ask, size=100.0),
            PriceLevel(price=min(0.99, best_ask + 0.01), size=80.0),
        ]
        return OrderBookSnapshot(
            bids=bids,
            asks=asks,
            spread=best_ask - best_bid,
            midpoint=(best_ask + best_bid) / 2,
            imbalance=0.5,
            timestamp=datetime.now(),
        )

    def _extract_market_odds(self, snapshot: OrderBookSnapshot) -> dict[str, float]:
        if snapshot.asks:
            up_probability = float(snapshot.asks[0].price)
        elif snapshot.bids:
            up_probability = float(snapshot.bids[0].price)
        else:
            up_probability = 0.5
        up_probability = max(0.0, min(1.0, up_probability))
        return {
            "up_probability": up_probability,
            "down_probability": 1.0 - up_probability,
            "yes_price": up_probability,
            "no_price": 1.0 - up_probability,
        }

    def _maybe_place_trade(
        self, market: MarketInfo, decision: StrategyDecision
    ) -> None:
        if self.skip_current_market:
            return

        seconds_remaining = self._seconds_remaining(market)
        if seconds_remaining < 30:
            self.skip_current_market = True
            return

        if decision.action == "HOLD":
            return

        market_exposure = self._market_exposure(market)
        if market_exposure >= self.settings.max_position_per_market:
            self.console.warning(
                "Skipping trade because market exposure is at configured maximum"
            )
            self.skip_current_market = True
            return

        max_new_amount = self.settings.max_position_per_market - market_exposure
        trade_amount = min(self.settings.trade_amount, max_new_amount)
        if trade_amount <= 0:
            self.skip_current_market = True
            return

        try:
            if decision.action == "BUY_UP":
                self._place_buy_up(market, trade_amount)
            elif decision.action == "BUY_DOWN":
                self._place_buy_down(market, trade_amount)
            self.order_failures_for_market = 0
        except Exception as exc:
            self.order_failures_for_market += 1
            self.console.warning(
                f"Trade attempt failed ({self.order_failures_for_market}/2): {exc}"
            )
            if self.order_failures_for_market >= 2:
                self.skip_current_market = True
                self.console.warning(
                    "Skipping this market after two failed order attempts"
                )

    def _place_buy_up(self, market: MarketInfo, amount: float) -> None:
        if isinstance(self.execution_engine, PaperTradingEngine):
            _ = self.execution_engine.buy_up(
                market,
                amount=amount,
                current_price=self.last_market_odds.get("up_probability", 0.5),
            )
            return
        if isinstance(self.execution_engine, OrderManager):
            response = self.execution_engine.buy_up(market, amount=amount)
            if response.status.upper() in {"REJECTED", "FAILED", "CANCELED"}:
                raise RuntimeError(response.error_msg or "order rejected")

    def _place_buy_down(self, market: MarketInfo, amount: float) -> None:
        if isinstance(self.execution_engine, PaperTradingEngine):
            _ = self.execution_engine.buy_down(
                market,
                amount=amount,
                current_price=self.last_market_odds.get("down_probability", 0.5),
            )
            return
        if isinstance(self.execution_engine, OrderManager):
            response = self.execution_engine.buy_down(market, amount=amount)
            if response.status.upper() in {"REJECTED", "FAILED", "CANCELED"}:
                raise RuntimeError(response.error_msg or "order rejected")

    def _market_exposure(self, market: MarketInfo) -> float:
        positions = self._positions_for_market(market)
        return sum(position.size * position.entry_price for position in positions)

    def _positions_for_market(self, market: MarketInfo) -> list["Position"]:
        if isinstance(self.execution_engine, PaperTradingEngine):
            return [
                position
                for position in self.execution_engine.get_positions()
                if position.market_slug == market.slug
            ]
        if isinstance(self.execution_engine, OrderManager):
            return self.execution_engine.get_positions(market)
        return []

    def _resolve_and_rotate_market(self, live: Live) -> None:
        if self.current_market is None:
            return

        self._wait_for_resolution_window(self.current_market)
        self._resolve_current_market_positions(self.current_market)
        self.current_market = None
        self.current_market_entry_price = None
        self.current_market_exit_price = None
        self.skip_current_market = False
        self.order_failures_for_market = 0
        self._update_dashboard(live)

    def _wait_for_resolution_window(self, market: MarketInfo) -> None:
        while self.is_running:
            seconds_since_close = (
                datetime.now(timezone.utc) - market.end_time
            ).total_seconds()
            if seconds_since_close >= 5:
                return
            time.sleep(1.0)

    def _resolve_current_market_positions(self, market: MarketInfo) -> None:
        latest_candle = self.feed.get_latest() if self.feed is not None else None
        if latest_candle is not None:
            self.current_market_exit_price = latest_candle.close
            if self.current_market_entry_price is None:
                self.current_market_entry_price = latest_candle.close

        if isinstance(self.execution_engine, PaperTradingEngine):
            outcome = self._determine_outcome()
            pnl = self.execution_engine.resolve_market(market, outcome)
            if pnl >= 0:
                self.console.profit(
                    f"Market resolved {outcome.upper()} — realized {pnl:.2f}"
                )
            else:
                self.console.loss(
                    f"Market resolved {outcome.upper()} — realized {pnl:.2f}"
                )
            return

        if isinstance(self.execution_engine, OrderManager):
            open_positions = self.execution_engine.get_positions(market)
            if open_positions:
                self.console.info(
                    "Market closed. Live settlement will finalize on Polymarket"
                )

    def _determine_outcome(self) -> str:
        if (
            self.current_market_entry_price is None
            or self.current_market_exit_price is None
        ):
            return "Up"
        if self.current_market_exit_price >= self.current_market_entry_price:
            return "Up"
        return "Down"

    def _market_is_closed(self, market: MarketInfo) -> bool:
        return datetime.now(timezone.utc) >= market.end_time or (not market.is_active)

    def _seconds_remaining(self, market: MarketInfo) -> int:
        remaining = (market.end_time - datetime.now(timezone.utc)).total_seconds()
        return max(0, int(remaining))

    def _build_dashboard_state(self) -> dict[str, object]:
        market_name = (
            self.current_market.question
            if self.current_market is not None
            else "Waiting for market"
        )
        time_remaining = (
            self._seconds_remaining(self.current_market)
            if self.current_market is not None
            else 0
        )
        market_status = (
            "ACTIVE"
            if self.current_market is not None
            and not self._market_is_closed(self.current_market)
            else "CLOSED"
        )

        latest_candle = self.feed.get_latest() if self.feed is not None else None
        history = self.feed.get_history(6) if self.feed is not None else []
        btc_price = latest_candle.close if latest_candle is not None else 0.0
        if len(history) >= 2 and history[0].close > 0:
            price_change_5min = (
                (history[-1].close - history[0].close) / history[0].close
            ) * 100
        else:
            price_change_5min = 0.0

        positions = []
        if self.current_market is not None:
            positions = self._positions_for_market(self.current_market)

        trades = []
        total_pnl = 0.0
        win_rate = 0.0
        if isinstance(self.execution_engine, PaperTradingEngine):
            trades = self.execution_engine.get_trade_history()
            total_pnl = self.execution_engine.get_total_pnl()
            win_rate = self.execution_engine.get_win_rate()

        if isinstance(self.execution_engine, PaperTradingEngine):
            balance = self.execution_engine.get_balance().usdc_balance
        elif isinstance(self.execution_engine, OrderManager):
            try:
                balance = self.execution_engine.get_balance().usdc_balance
            except Exception:
                balance = 0.0
        else:
            balance = 0.0

        signals = []
        if self.last_decision is not None:
            signals = [
                {
                    "name": signal.name,
                    "value": signal.value,
                    "confidence": signal.confidence,
                }
                for signal in self.last_decision.signals
            ]

        return {
            "market_name": market_name,
            "time_remaining_seconds": time_remaining,
            "market_status": market_status,
            "btc_price": btc_price,
            "price_change_5min": price_change_5min,
            "signals": signals,
            "positions": positions,
            "trades": trades,
            "total_pnl": total_pnl,
            "win_rate": win_rate,
            "trades_today": len(trades),
            "balance": balance,
        }

    def _update_dashboard(self, live: Live) -> None:
        if self.dashboard is None:
            return
        live.update(self.dashboard.render(self._build_dashboard_state()), refresh=True)

    def _check_internet_connectivity(self) -> None:
        """Check internet connectivity before starting the bot.
        
        Attempts to connect to a reliable DNS server (Google's 8.8.8.8).
        If connection fails, prints an error and exits.
        """
        self.console.info("Checking internet connectivity...")
        try:
            # Try to connect to Google's DNS server on port 53 (DNS)
            socket.create_connection(("8.8.8.8", 53), timeout=3)
            self.console.success("Internet connection verified")
        except (socket.timeout, socket.error, OSError):
            self.console.error(
                "No internet connection detected. Please check your network and try again."
            )
            raise RuntimeError("Internet connectivity check failed")
