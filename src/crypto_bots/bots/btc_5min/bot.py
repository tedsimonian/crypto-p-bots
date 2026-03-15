from __future__ import annotations

import socket
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from rich.live import Live

from crypto_bots.analysis.indicators import IndicatorEngine
from crypto_bots.analysis.orderbook import (
    OrderBookAnalyzer,
    snapshot_from_clob,
    snapshot_from_ws_book,
)
from crypto_bots.bots.base import BaseBot
from crypto_bots.bots.btc_5min.dashboard import BotDashboard
from crypto_bots.bots.btc_5min.strategy import BTC5MinStrategy
from crypto_bots.core.models import (
    MarketInfo,
    OrderBookSnapshot,
    PriceLevel,
    StrategyDecision,
    Trade,
)
from crypto_bots.feeds.binance import BinanceFeed
from crypto_bots.feeds.crypto_prices import CryptoPriceFeed
from crypto_bots.feeds.polymarket import PolymarketFeed
from crypto_bots.polymarket.auth import PolymarketAuth
from crypto_bots.polymarket.markets import MarketDiscovery
from crypto_bots.polymarket.paper import PaperTradingEngine
from crypto_bots.polymarket.trading import HeartbeatManager, OrderManager
from crypto_bots.bots.btc_5min.commands import CommandExecutor, CommandInput
from crypto_bots.core.rate_limiter import ORDER_LIMITER
from crypto_bots.analysis.trade_logger import TradeLogger
from crypto_bots.analysis.indicators import VolatilityEngine
from crypto_bots.core.models import VolatilityRegime, VolatilityContext
from crypto_bots.core.console import format_usd
from crypto_bots.core.events import EventBus, PriceEvent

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

        # Real-time WebSocket feeds
        self.polymarket_feed: PolymarketFeed | None = None
        self.crypto_feed: CryptoPriceFeed | None = None

        # Event-driven architecture
        self.event_bus: EventBus | None = None
        self._last_periodic_check: float = 0.0  # monotonic ts for periodic tasks
        self._last_dashboard_rebuild: float = (
            0.0  # monotonic ts for dashboard state rebuilds
        )

        self.current_market: MarketInfo | None = None
        self.current_market_entry_price: float | None = None
        self.current_market_exit_price: float | None = None
        self.skip_current_market: bool = False
        self.trade_logger: TradeLogger | None = None
        self._last_indicators: dict[str, float] = {}
        self.order_failures_for_market: int = 0
        self._last_order_time: float = 0.0  # monotonic ts of last placed order
        self._market_buy_count: dict[
            str, int
        ] = {}  # direction -> buy count for current market
        self._recent_up_prices: list[float] = []  # last N UP prices for stability check
        self._stopped_out_directions: set[str] = (
            set()
        )  # directions that hit stop-loss this market
        self._tp_cooldown: dict[
            str, float
        ] = {}  # direction -> monotonic ts of last take-profit exit
        self._tp_entry_prices: dict[
            str, float
        ] = {}  # direction -> entry price of last TP'd position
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

        # Trailing stop tracking — reset per market
        self.peak_position_value: float = 0.0
        self.peak_position_profit: float = 0.0
        self.trailing_stop_triggered: str = ""  # reason or empty

        # Take-profit tracking — reset per market
        # Which TP levels (1, 2) have been triggered per (slug, direction)
        self._tp_levels_hit: dict[tuple[str, str], set[int]] = {}
        # Whether trailing TP mode is active per (slug, direction)
        self._tp_trailing_active: dict[tuple[str, str], bool] = {}
        # Peak PnL % observed since trailing mode activated
        self._tp_trailing_peak: dict[tuple[str, str], float] = {}

        # Hard loss limit tracking
        self._starting_balance: float = 0.0
        self._peak_balance: float = 0.0  # high-water mark for min_balance_pct
        self._hard_loss_triggered: str = ""  # reason or empty
        self._last_known_balance: float = 0.0  # cached for API failure fallback
        self._balance_cache_time: float = (
            0.0  # monotonic timestamp of last successful fetch
        )

        # Interactive command system
        self.command_input: CommandInput | None = None
        self.command_executor: CommandExecutor | None = None

        # Signal confirmation state machine (P2: 2-tick debounce)
        self._signal_state: str = "NEUTRAL"
        # NEUTRAL / CONFIRMING_UP / LONG_UP / CONFIRMING_DOWN / LONG_DOWN
        self._signal_confirming_from: str = "NEUTRAL"
        self._vol_context: VolatilityContext | None = None

        # Circuit breaker: detect persistent errors that will never self-resolve
        self._consecutive_error_count: int = 0
        self._last_error_str: str = ""
        self._error_backoff: float = 0.0  # seconds to sleep before next iteration

    def setup(self) -> None:
        # Check internet connectivity before proceeding
        self._check_internet_connectivity()

        # SQLite trade logger — initialise BEFORE execution engine so that
        # OrderManager receives a live TradeLogger (not None) and can
        # actually record execution events (latency, slippage, failures).
        self.trade_logger = TradeLogger(
            bot_prefix="btc5min", paper_mode=self.settings.paper_mode
        )

        self.market_discovery = MarketDiscovery(self.settings, self.console)
        if self.settings.paper_mode:
            self.execution_engine = PaperTradingEngine(
                console=self.console,
                failure_rate=self.settings.paper_failure_rate,
                latency_range_ms=(
                    self.settings.paper_latency_min_ms,
                    self.settings.paper_latency_max_ms,
                ),
                fee_pct=self.settings.paper_fee_pct,
                trade_logger=self.trade_logger,
            )
            self.console.info("Running in paper mode with simulated orders")
        else:
            auth = PolymarketAuth(self.settings)
            self.client = auth.get_client()
            self.execution_engine = OrderManager(
                client=self.client,
                console=self.console,
                rate_limiter=ORDER_LIMITER,
                trade_logger=self.trade_logger,
            )
            self.heartbeat = HeartbeatManager(
                self.client, self.settings.heartbeat_interval
            )
            self.heartbeat.start()

        # Snapshot starting balance for hard loss limit checks
        self._starting_balance = (
            self.execution_engine.get_balance().usdc_balance
            if self.execution_engine is not None
            else 0.0
        )
        self._peak_balance = self._starting_balance
        self._last_known_balance = (
            self._starting_balance
        )  # seed cache for API failure fallback

        # Start the logging session (needs _starting_balance from above)
        self.trade_logger.start_session(
            paper_mode=self.settings.paper_mode,
            trade_amount=self.settings.trade_amount,
            max_position=self.settings.max_position_per_market,
            min_edge=self.settings.min_edge,
            take_profit_pct=self.settings.take_profit_pct,
            take_profit_ceiling=self.settings.take_profit_price_ceiling,
            stop_loss_pct=self.settings.per_position_stop_loss_pct,
            hold_exit_loss_pct=self.settings.hold_exit_loss_pct,
            starting_balance=self._starting_balance,
        )

        self.feed = BinanceFeed(symbol="BTCUSDT", interval="1m")
        self.indicator_engine = IndicatorEngine(console=self.console)
        self.orderbook_analyzer = OrderBookAnalyzer(console=self.console)
        self.strategy = BTC5MinStrategy(
            console=self.console, min_edge=self.settings.min_edge
        )
        self.dashboard = BotDashboard(console=self.console)

        # Event-driven architecture: EventBus + feed callbacks
        self.event_bus = EventBus()

        # Real-time WebSocket feeds — start immediately so data is
        # flowing before the first market is discovered.
        self.polymarket_feed = PolymarketFeed(trade_logger=self.trade_logger)
        self.polymarket_feed.on_price_update = self._on_token_price_event
        self.polymarket_feed.start()
        self.console.info("Connected to Polymarket real-time market feed")

        # Stagger WS connections to avoid triggering Cloudflare 429
        time.sleep(2)

        self.crypto_feed = CryptoPriceFeed(
            symbol="btcusdt", trade_logger=self.trade_logger
        )
        self.crypto_feed.on_price_update = self._on_btc_price_event
        self.crypto_feed.start()
        self.console.info("Connected to real-time Bitcoin price feed")

        # Interactive command system
        self.command_input = CommandInput()
        self.command_executor = CommandExecutor(
            settings=self.settings,
            console=self.console,
            get_positions=self._cmd_get_positions,
            close_position=self._cmd_close_position,
            close_all_positions=self._cmd_close_all_positions,
            request_shutdown=lambda: self._shutdown_event.set(),
        )
        self.command_input.start()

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

        # Outer loop: discover → dashboard → resolve → repeat.
        # Each market gets its own Rich Live context so startup/discovery/
        # resolution messages print normally between dashboards.
        while self.is_running:
            # --- Phase 1: discover market (prints normally) ---
            self._ensure_market_selected()
            if self.current_market is None:
                self._sleep_with_command_polling(self.settings.poll_interval)
                continue

            if self._market_is_closed(self.current_market):
                self._resolve_and_print_market()
                self._check_hard_loss_limit()
                self._check_min_balance()
                self._rotate_market()
                continue

            # --- Phase 2: run active market inside its own Live ---
            self.console.suppress_prints()
            with Live(
                self.dashboard.render(self._build_dashboard_state()),
                console=self.console.console,
                refresh_per_second=4,
            ) as live:
                self._run_market_loop(live)
            self.console.resume_prints()

            # --- Phase 3: resolve & rotate (prints normally) ---
            if self.current_market is not None:
                self._resolve_and_print_market()
                self._check_hard_loss_limit()
                self._check_min_balance()
            self._rotate_market()

    def _run_market_loop(self, live: Live) -> None:
        """Inner loop for an active market inside a Live context.

        Event-driven: blocks on ``event_bus.get()`` instead of sleeping.
        Reacts to WS price changes within 500 ms while still running
        periodic tasks (subscription health, commands, dashboard) on a
        time-based schedule.
        """
        assert self.current_market is not None  # noqa: S101
        assert self.feed is not None  # noqa: S101
        assert self.indicator_engine is not None  # noqa: S101
        assert self.orderbook_analyzer is not None  # noqa: S101
        assert self.strategy is not None  # noqa: S101

        # Wait for the trading window to open (dashboard ticks countdown)
        self._wait_until_window_open(live)
        if not self.is_running:
            return

        self._last_periodic_check = time.monotonic()

        while self.is_running:
            if self._market_is_closed(self.current_market):
                return  # exit Live context, outer loop resolves

            # ── Block until a price event arrives (or 1 s heartbeat) ──
            event = (
                self.event_bus.get(timeout=1.0) if self.event_bus is not None else None
            )

            # ── Periodic tasks (commands, subscription health, dashboard) ──
            now = time.monotonic()
            self._run_periodic_tasks(live, now)

            # No event and no evaluation needed — heartbeat iteration.
            if event is None:
                continue

            # Throttle: skip evaluation if < 500 ms since last eval.
            if self.event_bus is not None and not self.event_bus.should_evaluate():
                self.event_bus.drain()
                continue

            try:
                if self._seconds_remaining(self.current_market) < 30:
                    self.skip_current_market = True
                    if self.trade_logger:
                        self.trade_logger.skip_market()
                    self._update_dashboard(live)
                    continue

                if not self.feed_started:
                    self.feed.start()
                    self.feed_started = True

                orderbook_snapshot = self._fetch_orderbook(self.current_market)

                # Build indicators from current 5-min window data
                # (not from 1-minute Binance candles).
                indicators = self._build_window_indicators()

                # Store momentum note for dashboard analysis panel.
                if self.indicator_engine is not None:
                    self.indicator_engine.last_momentum_note = (
                        self._build_momentum_note(indicators)
                    )

                # If beat price still not set (no reference in question),
                # use the first live BTC price we see.
                if self.current_market_entry_price is None:
                    btc_now = indicators.get("close", 0.0)
                    if btc_now > 0:
                        self.current_market_entry_price = btc_now
                        # Update the trade log — question text never
                        # contains a dollar amount so beat_price was 0.
                        if self.trade_logger:
                            self.trade_logger.update_beat_price(btc_now)

                self.last_orderbook_metrics = self.orderbook_analyzer.analyze(
                    orderbook_snapshot
                )
                self.last_market_odds = self._extract_market_odds(orderbook_snapshot)

                # Track recent UP prices for stability check.
                # Only consider the WS price stable when 3+ consecutive
                # readings agree on direction (not flickering to 0.50).
                _up_now = self.last_market_odds.get("up_probability", 0.5)
                self._recent_up_prices.append(_up_now)
                if len(self._recent_up_prices) > 5:
                    self._recent_up_prices = self._recent_up_prices[-5:]

                if isinstance(self.execution_engine, PaperTradingEngine):
                    self.execution_engine.update_orderbook_context(
                        self.last_orderbook_metrics,
                    )
                    self.execution_engine.update_position_prices(
                        self.current_market.slug,
                        self.last_market_odds.get("up_probability", 0.0),
                        self.last_market_odds.get("down_probability", 0.0),
                    )
                seconds_remaining = self._seconds_remaining(self.current_market)

                self._last_indicators = indicators

                # P5: Pass time_remaining to strategy for mean reversion signal
                # Compute volatility context before strategy evaluation
                if self.crypto_feed:
                    self._vol_context = VolatilityEngine.build_context(
                        self.crypto_feed._price_history, self.settings
                    )

                raw_decision = self.strategy.evaluate(
                    indicators=indicators,
                    orderbook_metrics=self.last_orderbook_metrics,
                    market_odds=self.last_market_odds,
                    time_remaining_seconds=seconds_remaining,
                    vol_context=self._vol_context,
                )

                # P2: Signal confirmation debounce
                self.last_decision = self._apply_signal_confirmation(raw_decision)

                # Log tick to SQLite (with extended columns)
                if self.trade_logger:
                    # Compute position dampening factor (mirrors signals.py)
                    _rsi_dist = abs(indicators.get("rsi_14", 50.0) - 50.0)
                    if _rsi_dist <= 20:
                        _pos_factor = 1.0
                    elif _rsi_dist <= 30:
                        _pos_factor = 0.5
                    elif _rsi_dist <= 40:
                        _pos_factor = 0.15
                    else:
                        _pos_factor = 0.0
                    # Workstream D: compute balance + position_exposure
                    _balance = self._get_current_balance()
                    _exposure = self._market_exposure(self.current_market)
                    self.trade_logger.log_tick(
                        seconds_remaining=seconds_remaining,
                        indicators=indicators,
                        market_odds=self.last_market_odds,
                        orderbook_metrics=self.last_orderbook_metrics,
                        decision_action=self.last_decision.action,
                        decision_edge=self.last_decision.edge,
                        decision_reason=self.last_decision.reason,
                        signals=self.last_decision.signals,
                        position_factor=_pos_factor,
                        balance=_balance,
                        position_exposure=_exposure,
                        realized_vol_60s=self._vol_context.realized_vol_60s
                        if self._vol_context
                        else None,
                        realized_vol_300s=self._vol_context.realized_vol_300s
                        if self._vol_context
                        else None,
                        vol_regime=self._vol_context.regime.value
                        if self._vol_context
                        else None,
                    )

                # P4: Per-position stop loss (before trailing stops)
                self._check_per_position_stops(self.current_market, live)

                # Check trailing stops BEFORE placing new trades.
                if self._check_trailing_stops(self.current_market):
                    self._execute_trailing_stop_sell(self.current_market, live)
                    continue

                # P0: Direction switch (full exit via modified method)
                self._maybe_switch_direction(
                    self.current_market, self.last_decision, live
                )

                # P1: HOLD signal evaluates exits for losing positions
                if self.last_decision.action == "HOLD":
                    self._evaluate_hold_exits(self.current_market, live)

                # Take profit on winning positions when risk/reward justifies it
                self._check_take_profit(self.current_market, live)

                # P3: Exit-only mode — sell losers when < 90s remaining
                if seconds_remaining < 90:
                    self._sell_exit_window_losers(self.current_market, live)

                # P3: Only place new trades if not in exit-only mode
                # (time-decay sizing handled inside _maybe_place_trade)
                if seconds_remaining >= 90:
                    self._maybe_place_trade(self.current_market, self.last_decision)

                self._update_dashboard(live)

                # Successful iteration — reset circuit breaker
                if self._consecutive_error_count > 0:
                    self._consecutive_error_count = 0
                    self._last_error_str = ""
                    self._error_backoff = 0.0
            except Exception as exc:
                err_msg = str(exc)
                if err_msg == self._last_error_str:
                    self._consecutive_error_count += 1
                else:
                    self._consecutive_error_count = 1
                    self._last_error_str = err_msg
                    self._error_backoff = 0.0

                # Persistent non-transient errors (schema, import, logic)
                # will never self-resolve — shut down after a few retries.
                _fatal_hints = (
                    "has no column",
                    "no such table",
                    "no such column",
                    "ImportError",
                    "SyntaxError",
                    "TypeError",
                )
                _is_fatal = any(h in err_msg for h in _fatal_hints)

                if _is_fatal and self._consecutive_error_count >= 3:
                    self.console.error(
                        f"Fatal error repeated {self._consecutive_error_count}x, "
                        f"shutting down: {exc}"
                    )
                    self._shutdown_event.set()
                    return

                if self._consecutive_error_count >= 20:
                    self.console.error(
                        f"Error repeated {self._consecutive_error_count}x, "
                        f"shutting down: {exc}"
                    )
                    self._shutdown_event.set()
                    return

                # Exponential backoff: 1s, 2s, 4s, … capped at 30s
                if self._consecutive_error_count > 1:
                    self._error_backoff = min(
                        2 ** (self._consecutive_error_count - 1), 30.0
                    )
                    self.console.warning(
                        f"Trading loop error ({self._consecutive_error_count}x, "
                        f"backoff {self._error_backoff:.0f}s): {exc}"
                    )
                    time.sleep(self._error_backoff)
                else:
                    self.console.warning(f"Trading loop error (will retry): {exc}")

                try:
                    self._update_dashboard(live)
                except Exception:
                    pass  # dashboard render failed too, skip this frame

    def _run_periodic_tasks(self, live: Live, now: float) -> None:
        """Run time-based periodic tasks that don't need every event.

        Called on every loop iteration (event or heartbeat).  Each task
        checks its own cadence internally.  Dashboard state is rebuilt
        every 2s (between rebuilds, Rich Live auto-refreshes Dynamic*
        classes at 4fps using live feed data).
        """
        elapsed = now - self._last_periodic_check

        # Commands: poll every iteration (~1 s heartbeat or faster on events)
        self._poll_commands()

        # Dashboard: rebuild state every 2s to pick up trades/positions/logs.
        # Between rebuilds, Rich Live auto-refreshes at 4fps — DynamicStatusLine
        # and DynamicPositionsTable read live prices at render time.
        if now - self._last_dashboard_rebuild >= 2.0:
            self._update_dashboard(live)
            self._last_dashboard_rebuild = now

        if elapsed >= 5.0:
            self._last_periodic_check = now
            # WS subscription health check
            self._ensure_ws_subscription()
            # Hard loss limit (balance check)
            self._check_hard_loss_limit()

    # ------------------------------------------------------------------
    # Interactive command callbacks
    # ------------------------------------------------------------------

    def _cmd_get_positions(self) -> list["Position"]:
        """Return current positions (used by command executor)."""
        if self.current_market is None:
            return []
        return self._positions_for_market(self.current_market)

    def _cmd_close_position(self, position: "Position") -> None:
        """Close a single position (used by command executor)."""
        if isinstance(self.execution_engine, PaperTradingEngine):
            if self.current_market is None:
                return
            price = (
                self.last_market_odds.get("up_probability", 0.5)
                if position.direction == "UP"
                else self.last_market_odds.get("down_probability", 0.5)
            )
            self.execution_engine.sell_position(self.current_market, position, price)
            self._log_trade_event(
                action="SELL",
                direction=position.direction,
                shares=position.size,
                price=price,
                cost=position.entry_price * position.size,
                pnl=(price - position.entry_price) * position.size,
                entry_price=position.entry_price,
                exit_reason="manual_close",
            )
        elif isinstance(self.execution_engine, OrderManager):
            self.execution_engine.sell_position(position)
            if self.trade_logger and self.execution_engine._trades:
                _lt = self.execution_engine._trades[-1]
                self._log_trade_event(
                    action="SELL",
                    direction=position.direction,
                    shares=_lt.size,
                    price=_lt.price,
                    cost=position.entry_price * _lt.size,
                    pnl=(_lt.price - position.entry_price) * _lt.size,
                    entry_price=position.entry_price,
                    exit_reason="manual_close",
                )

    def _cmd_close_all_positions(self) -> None:
        """Close all open positions (used by command executor)."""
        positions = self._cmd_get_positions()
        for pos in positions:
            try:
                self._cmd_close_position(pos)
            except Exception as exc:
                self.console.warning(f"Failed to close {pos.direction} position: {exc}")

    def _poll_commands(self) -> None:
        """Poll for user commands and execute them."""
        if self.command_input is None or self.command_executor is None:
            return
        cmd = self.command_input.poll()
        if cmd is not None:
            self.console.info(f"> {cmd}")
            self.command_executor.execute(cmd)

    # ------------------------------------------------------------------ #
    # Event-driven callbacks (called from WS feed threads)
    # ------------------------------------------------------------------ #

    def _on_btc_price_event(self, price: float) -> None:
        """Called from CryptoPriceFeed WS thread."""
        if self.event_bus is not None:
            self.event_bus.push(
                PriceEvent(
                    source="btc_price",
                    timestamp=time.monotonic(),
                    data={"price": price},
                )
            )

    def _on_token_price_event(self, event_type: str, data: dict[str, object]) -> None:
        """Called from PolymarketFeed WS thread."""
        if self.event_bus is None or self.polymarket_feed is None:
            return
        # Build a unified payload with current UP/DN prices for the
        # significance filter to compare against.
        up = self.polymarket_feed.get_up_price()
        dn = self.polymarket_feed.get_down_price()
        source = "orderbook" if event_type == "book" else "token_price"
        self.event_bus.push(
            PriceEvent(
                source=source,
                timestamp=time.monotonic(),
                data={"type": event_type, "up_price": up, "dn_price": dn, **data},
            )
        )

    def _sleep_with_command_polling(self, duration: float) -> None:
        """Sleep for *duration* seconds, polling commands every 0.25 s.

        This replaces bare ``time.sleep(poll_interval)`` calls so that
        user commands (help, shutdown, etc.) are picked up within ~0.25 s
        instead of waiting for the full poll interval to elapse.
        """
        elapsed = 0.0
        interval = 0.25
        while elapsed < duration and self.is_running:
            chunk = min(interval, duration - elapsed)
            time.sleep(chunk)
            elapsed += chunk
            self._poll_commands()

    def shutdown(self) -> None:
        # Restore terminal before anything else so error messages render correctly.
        if self.command_input is not None:
            self.command_input.stop()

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

        if self.polymarket_feed is not None:
            self.polymarket_feed.stop()

        if self.crypto_feed is not None:
            self.crypto_feed.stop()

        # Close trade logger
        if self.trade_logger:
            _tl_pnl = 0.0
            _tl_trades = 0
            _tl_wr = 0.0
            _tl_bal = 0.0
            if isinstance(self.execution_engine, PaperTradingEngine):
                _tl_pnl = self.execution_engine.get_total_pnl()
                _tl_trades = len(self.execution_engine.get_trade_history())
                _tl_wr = self.execution_engine.get_win_rate()
                _tl_bal = self.execution_engine.get_balance().usdc_balance
            elif isinstance(self.execution_engine, OrderManager):
                _all_trades = self.execution_engine.get_trade_history()
                _sell_trades = [t for t in _all_trades if t.side == "SELL"]
                _tl_trades = len(_all_trades)
                if _sell_trades:
                    _tl_pnl = sum(
                        (t.price * t.size) - t.total_cost for t in _sell_trades
                    )
                    _wins = sum(
                        1 for t in _sell_trades if (t.price * t.size) > t.total_cost
                    )
                    _tl_wr = _wins / len(_sell_trades)
                try:
                    _tl_bal = self.execution_engine.get_balance().usdc_balance
                except Exception:
                    _tl_bal = self._last_known_balance
            self.trade_logger.end_session(
                ending_balance=_tl_bal,
                total_pnl=_tl_pnl,
                total_trades=_tl_trades,
                win_rate=_tl_wr,
            )
            self.trade_logger.close()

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
        self.skip_current_market = False
        self.order_failures_for_market = 0
        self._reset_trailing_stops()

        # Use Polymarket's reference price (parsed from question text) as
        # the beat price.  Fall back to None so the inner loop can set it
        # from the live BTC feed on first tick if the question didn't contain one.
        if self.current_market is not None and self.current_market.reference_price > 0:
            self.current_market_entry_price = self.current_market.reference_price
        else:
            self.current_market_entry_price = None
        self.current_market_exit_price = None

        # Subscribe the Polymarket WebSocket to this market's tokens
        if self.current_market is not None and self.polymarket_feed is not None:
            self.polymarket_feed.subscribe(
                token_id_yes=self.current_market.token_id_yes,
                token_id_no=self.current_market.token_id_no,
            )

        # Log market to SQLite
        if self.trade_logger and self.current_market:
            market_id = self.trade_logger.start_market(
                slug=self.current_market.slug,
                question=self.current_market.question,
                beat_price=self.current_market.reference_price,
                start_time=self.current_market.start_time.isoformat(),
                end_time=self.current_market.end_time.isoformat(),
            )
            # Wire market_id to CryptoPriceFeed for BTC tick logging
            if self.crypto_feed is not None:
                self.crypto_feed.market_id = market_id

    def _ensure_ws_subscription(self) -> None:
        """Verify the Polymarket WS subscription matches the current market.

        Catches two failure modes:
          1. Token mismatch (stale subscription from previous market).
          2. Subscription was lost (WS reconnect, silent drop).
        """
        if self.current_market is None or self.polymarket_feed is None:
            return
        sub_yes, sub_no = self.polymarket_feed.get_subscribed_tokens()
        if (
            sub_yes != self.current_market.token_id_yes
            or sub_no != self.current_market.token_id_no
        ):
            self.console.warning(
                "WS subscription mismatch detected — re-subscribing to current market"
            )
            self.polymarket_feed.subscribe(
                token_id_yes=self.current_market.token_id_yes,
                token_id_no=self.current_market.token_id_no,
            )
        else:
            self.polymarket_feed.ensure_subscribed()

    def _wait_until_window_open(self, live: Live) -> None:
        if self.current_market is None:
            return
        # Rich Live auto-refreshes at 4fps; DynamicStatusLine reads live
        # countdown + prices at render time.  Only rebuild the full layout
        # every 5s to pick up new log entries without excessive re-renders.
        last_rebuild = 0.0
        while self.is_running and self.current_market is not None:
            remaining_to_start = (
                self.current_market.start_time - datetime.now(timezone.utc)
            ).total_seconds()
            if remaining_to_start <= 0:
                return
            self._poll_commands()
            now_mono = time.monotonic()
            if now_mono - last_rebuild >= 5.0:
                self._update_dashboard(live)
                last_rebuild = now_mono
            self._sleep_with_command_polling(
                min(self.settings.poll_interval, max(1.0, remaining_to_start))
            )

    def _fetch_orderbook(self, market: MarketInfo) -> OrderBookSnapshot:
        """Fetch orderbook with fallback chain: WS book -> CLOB REST -> synthetic.

        Workstream A: prefer the real CLOB orderbook from the WS feed
        (zero latency, no rate limits).  Falls back to CLOB REST API in
        live mode, then synthetic 2-level book as last resort.
        """
        # 1. Try real WS orderbook first (works in both paper + live)
        if self.polymarket_feed is not None:
            raw = self.polymarket_feed.get_orderbook()
            if raw["bids"] or raw["asks"]:
                return snapshot_from_ws_book(raw)

        # 2. Fallback: CLOB REST API (live mode only)
        if isinstance(self.execution_engine, OrderManager):
            try:
                raw_book = self.execution_engine.client.get_order_book(
                    market.token_id_yes
                )
                return snapshot_from_clob(raw_book)
            except Exception as exc:
                self.console.warning(
                    f"Could not fetch live order book, using fallback: {exc}"
                )

        # 3. Last resort: synthetic
        return self._synthetic_orderbook_from_feed()

    def _synthetic_orderbook_from_feed(self) -> OrderBookSnapshot:
        midpoint = 0.5

        # Prefer real-time WS token prices when available and fresh.
        # In paper mode the Binance-candle fallback barely moves from 0.50
        # while WS prices reflect actual Polymarket token movement.
        if self.polymarket_feed is not None:
            ws_age = self.polymarket_feed.price_data_age()
            if ws_age < 15.0:
                ws_up = self.polymarket_feed.get_up_price()
                if ws_up > 0:
                    midpoint = max(0.05, min(0.95, ws_up))

        # Fallback: derive from Binance candle price changes.
        if midpoint == 0.5 and self.feed is not None:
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

    def _build_window_indicators(self) -> dict[str, float]:
        """Build indicator dict from current 5-min market window data.

        Replaces IndicatorEngine.calculate() which used 1-minute Binance
        candles.  All values derive from data within the current market
        window: RTDS BTC price, Polymarket orderbook, and token prices.
        """
        indicators: dict[str, float] = {
            "rsi_14": 50.0,
            "ema_9": 0.0,
            "ema_21": 0.0,
            "roc_5": 0.0,
            "close": 0.0,
        }

        # Current BTC price from RTDS (Polymarket's own source).
        btc = 0.0
        if self.crypto_feed is not None and self.crypto_feed.has_data:
            btc = self.crypto_feed.get_current_price()
        if btc == 0.0 and self.feed is not None:
            btc = self.feed.get_current_price()
        indicators["close"] = btc

        # Window position score (RSI-like 0-100 scale).
        # 50 = at beat price, >50 = above, <50 = below.
        # Each ~0.33% from beat = 50 points (so ±0.66% saturates at 0/100).
        # Previous 500x multiplier was too aggressive — a mere 0.1% BTC move
        # ($67 on $67k) slammed RSI to 0/100 and killed position_factor for
        # 50%+ of the market window.  150x allows normal BTC volatility
        # (±$200 / ±0.3%) to produce meaningful RSI readings (20-80) while
        # still dampening at genuine extremes (>0.5% moves).
        beat = self.current_market_entry_price
        if beat and beat > 0 and btc > 0:
            pct_from_beat = ((btc - beat) / beat) * 100.0
            indicators["rsi_14"] = max(0.0, min(100.0, 50.0 + pct_from_beat * 150.0))

        # Short-term and long-term BTC price averages within the window.
        if self.crypto_feed is not None and self.crypto_feed.has_data:
            short_avg = self.crypto_feed.get_price_average(30.0)
            long_avg = self.crypto_feed.get_price_average(120.0)
            if short_avg > 0:
                indicators["ema_9"] = short_avg
            if long_avg > 0:
                indicators["ema_21"] = long_avg
            # Rate of change over last 60 seconds.
            indicators["roc_5"] = self.crypto_feed.get_price_change_pct(60.0)

        # Fallback: when RTDS ROC is 0.0 (feed updates too infrequently),
        # compute ROC from the last two closed Binance 1-minute candles.
        if indicators["roc_5"] == 0.0 and self.feed is not None:
            candles = self.feed.get_history(2)
            if len(candles) >= 2:
                prev_close = candles[-2].close
                last_close = candles[-1].close
                if prev_close > 0:
                    indicators["roc_5"] = (
                        (last_close - prev_close) / prev_close
                    ) * 100.0
        return indicators

    def _build_momentum_note(self, indicators: dict[str, float]) -> str:
        """Build a plain-English momentum note for the analysis panel."""
        rsi = indicators.get("rsi_14", 50.0)
        roc = indicators.get("roc_5", 0.0)
        if rsi >= 65:
            direction = "Strong upward"
        elif rsi >= 55:
            direction = "Mild upward"
        elif rsi <= 35:
            direction = "Strong downward"
        elif rsi <= 45:
            direction = "Mild downward"
        else:
            direction = "Neutral"
        beat = self.current_market_entry_price or 0.0
        close = indicators.get("close", 0.0)
        pos_str = ""
        if beat > 0 and close > 0:
            diff = close - beat
            pos_str = f", ${diff:+,.2f} from beat"
        return (
            f"Window momentum: {direction} (score {rsi:.0f}, roc {roc:+.2f}%{pos_str})"
        )

    def _extract_market_odds(self, snapshot: OrderBookSnapshot) -> dict[str, float]:
        # Prefer real-time WS token prices when available and fresh.
        # The synthetic orderbook used in paper mode derives prices from
        # Binance candles which barely deviate from 0.50, while the WS
        # feed carries actual Polymarket token prices (can swing 0.05-0.95).
        if self.polymarket_feed is not None:
            ws_age = self.polymarket_feed.price_data_age()
            if ws_age < 15.0:
                ws_up = self.polymarket_feed.get_up_price()
                ws_dn = self.polymarket_feed.get_down_price()
                if ws_up > 0 or ws_dn > 0:
                    if ws_up > 0:
                        up_probability = ws_up
                    else:
                        up_probability = 1.0 - ws_dn
                    up_probability = max(0.0, min(1.0, up_probability))
                    return {
                        "up_probability": up_probability,
                        "down_probability": 1.0 - up_probability,
                        "yes_price": up_probability,
                        "no_price": 1.0 - up_probability,
                    }

        # Fallback: derive from orderbook snapshot (synthetic in paper mode).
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

    def _maybe_switch_direction(
        self, market: MarketInfo, decision: StrategyDecision, live: Live
    ) -> None:
        """Sell opposing positions when the signal flips direction.

        Always fully exits opposing positions to avoid holding both
        sides simultaneously.
        """
        if decision.action == "HOLD" or self.skip_current_market:
            return

        positions = self._positions_for_market(market)
        if not positions:
            return

        for pos in positions:
            # Only consider positions that oppose the new signal.
            if pos.direction == "UP" and decision.action == "BUY_DOWN":
                opposing = True
            elif pos.direction == "DOWN" and decision.action == "BUY_UP":
                opposing = True
            else:
                opposing = False

            if not opposing:
                continue

            # Get current price for the opposing position.
            if pos.direction == "UP":
                current_price = self.last_market_odds.get("up_probability", 0.5)
            else:
                current_price = self.last_market_odds.get("down_probability", 0.5)

            # P0: Always full exit on direction switch.
            shares_to_sell = pos.size
            if shares_to_sell < 1.0:
                continue

            try:
                if isinstance(self.execution_engine, PaperTradingEngine):
                    self.execution_engine.sell_position(market, pos, current_price)
                    self._log_trade_event(
                        action="SELL",
                        direction=pos.direction,
                        shares=pos.size,
                        price=current_price,
                        cost=pos.entry_price * pos.size,
                        pnl=(current_price - pos.entry_price) * pos.size,
                        entry_price=pos.entry_price,
                        exit_reason="direction_switch",
                    )
                elif isinstance(self.execution_engine, OrderManager):
                    response = self.execution_engine.sell_position(pos)
                    if response.status.upper() in {"REJECTED", "FAILED", "CANCELED"}:
                        self.console.warning(
                            f"Direction switch sell rejected: {response.error_msg}"
                        )
                    elif self.trade_logger and self.execution_engine._trades:
                        _lt = self.execution_engine._trades[-1]
                        self._log_trade_event(
                            action="SELL",
                            direction=pos.direction,
                            shares=_lt.size,
                            price=_lt.price,
                            cost=pos.entry_price * _lt.size,
                            pnl=(_lt.price - pos.entry_price) * _lt.size,
                            entry_price=pos.entry_price,
                            exit_reason="direction_switch",
                        )
            except Exception as exc:
                self.console.warning(f"Direction switch sell failed: {exc}")

        self._update_dashboard(live)

    def _effective_max_position(self) -> float:
        """Compute the dynamic max position per market.

        Starts at ``settings.max_position_per_market`` and grows by
        ``profit_reinvest_pct`` of net profits.  e.g. base $3, profits $2,
        reinvest 70% → effective cap = $3 + $1.40 = $4.40.
        """
        base = self.settings.max_position_per_market
        pnl = 0.0
        engine = self.execution_engine
        if isinstance(engine, PaperTradingEngine):
            pnl = engine.get_total_pnl()
        if pnl > 0:
            reinvestable = pnl * (self.settings.profit_reinvest_pct / 100.0)
            return base + reinvestable
        return base

    def _maybe_place_trade(
        self, market: MarketInfo, decision: StrategyDecision
    ) -> None:
        if self.skip_current_market:
            return

        seconds_remaining = self._seconds_remaining(market)
        if seconds_remaining < 30:
            self.skip_current_market = True
            if self.trade_logger:
                self.trade_logger.skip_market()
            return

        # P3: Exit-only mode — no new positions when < 90s remaining
        if seconds_remaining < 90:
            return

        if decision.action == "HOLD":
            return

        # Minimum order interval: prevent rapid-fire trading.
        # The event-driven loop can evaluate sub-second, so without this
        # guard the bot placed 7 orders in 5 seconds.  10s cooldown ensures
        # the signal is persistent rather than a momentary flicker.
        now_mono = time.monotonic()
        if now_mono - self._last_order_time < 10.0:
            return

        # Cap buys to 3 per direction per market.  This prevents
        # over-concentration when the signal stays active across many ticks.
        target_dir = "UP" if decision.action == "BUY_UP" else "DOWN"
        dir_buys = self._market_buy_count.get(target_dir, 0)
        if dir_buys >= 3:
            return

        # Post-stop-loss direction ban: never re-enter a direction that
        # already hit stop-loss in this market.  In testing, the bot
        # repeatedly bought UP after being stopped out on UP, doubling
        # down on the same losing thesis.
        if target_dir in self._stopped_out_directions:
            return

        # Post-take-profit cooldown: after locking in gains on a
        # direction, wait before re-entering.  Configurable via
        # --tp-cooldown (default 0s).  Higher values reduce the
        # "take profit then get stopped out on re-entry" pattern.
        tp_cd = self.settings.tp_cooldown_seconds
        if tp_cd > 0:
            tp_ts = self._tp_cooldown.get(target_dir, 0.0)
            if now_mono - tp_ts < tp_cd:
                return

        # Post-take-profit price gate: only re-enter a direction we
        # already took profit on if the token price has dropped back
        # to or below the original entry price.  Without this, the
        # bot takes profit at e.g. 0.60 then immediately re-buys at
        # 0.58 — a worse entry that often gets stopped out.
        if target_dir in self._tp_entry_prices:
            tp_orig_entry = self._tp_entry_prices[target_dir]
            cur_token = self.last_market_odds.get(
                "up_probability" if target_dir == "UP" else "down_probability",
                0.5,
            )
            if cur_token > tp_orig_entry:
                return  # price hasn't dropped back to our original entry

        # Price stability check: require 3+ *non-fallback* UP prices to
        # agree on direction.  The WS feed flickers between real prices
        # and 0.50 fallback ~55% of the time.  Old logic checked the last
        # 3 raw prices, but with every other tick at 0.50 we never got 3
        # consecutive real prices — blocking ALL trades.  Now we filter out
        # fallback values (0.48-0.52) and check the last 3 real prices.
        real_prices = [p for p in self._recent_up_prices if abs(p - 0.50) > 0.02]
        if len(real_prices) >= 3:
            last_3_real = real_prices[-3:]
            all_above = all(p > 0.52 for p in last_3_real)
            all_below = all(p < 0.48 for p in last_3_real)
            if not (all_above or all_below):
                return  # real prices disagree on direction — wait

        # Block adding to positions already losing > 10%
        existing_positions = self._positions_for_market(market)
        for pos in existing_positions:
            target_dir = "UP" if decision.action == "BUY_UP" else "DOWN"
            if pos.direction == target_dir and pos.entry_price > 0:
                cur_price = (
                    self.last_market_odds.get("up_probability", 0.5)
                    if pos.direction == "UP"
                    else self.last_market_odds.get("down_probability", 0.5)
                )
                loss_pct = (cur_price - pos.entry_price) / pos.entry_price
                if loss_pct < -0.10:
                    return

        # Check min balance floor before placing any trade.
        if not self._balance_above_floor():
            return

        market_exposure = self._market_exposure(market)
        effective_max = self._effective_max_position()
        if market_exposure >= effective_max:
            return

        max_new_amount = effective_max - market_exposure

        # Determine base trade amount: dynamic (X% rule) or fixed.
        current_balance = self._get_current_balance()
        if self.settings.risk_pct is not None and current_balance > 0:
            base_amount = max(current_balance * self.settings.risk_pct / 100.0, 1.0)
        else:
            base_amount = self.settings.trade_amount

        # Value-based sizing: scale by token price (cheaper = bigger bet)
        # combined with signal confidence.
        confidence = min(1.0, abs(decision.edge) / max(self.settings.min_edge, 0.01))
        token_price = self._target_token_price(decision.action)
        value_scale = self._value_size_multiplier(token_price)
        size_scale = (0.25 + 0.75 * confidence) * value_scale
        # Time-decay: reduce sizing as window shrinks
        if seconds_remaining < 150:
            time_scale = 0.5  # half position size in 150-90s window
        else:
            time_scale = 1.0  # full conviction early in window
        trade_amount = max(
            min(base_amount * size_scale * time_scale, max_new_amount), 1.0
        )

        # If a min-balance floor is active, never spend more than what
        # keeps us above the floor.
        effective_floor = self._get_effective_min_balance()
        if effective_floor is not None and current_balance > 0:
            spendable = current_balance - effective_floor
            if spendable <= 0:
                return
            trade_amount = min(trade_amount, spendable)

        if trade_amount < 1.0:
            risk_info = (
                f"risk {self.settings.risk_pct}%"
                if self.settings.risk_pct is not None
                else f"fixed ${self.settings.trade_amount:.2f}"
            )
            self.console.warning(
                f"Trade amount ${trade_amount:.2f} is below $1.00 minimum "
                f"(balance ${current_balance:.2f}, {risk_info})"
            )
            return

        try:
            if decision.action == "BUY_UP":
                self._place_buy_up(market, trade_amount)
            elif decision.action == "BUY_DOWN":
                self._place_buy_down(market, trade_amount)
            self.order_failures_for_market = 0
            # Record order time and increment buy count for cooldown/cap.
            self._last_order_time = time.monotonic()
            _dir = "UP" if decision.action == "BUY_UP" else "DOWN"
            self._market_buy_count[_dir] = self._market_buy_count.get(_dir, 0) + 1
        except Exception as exc:
            self.order_failures_for_market += 1
            self.console.warning(
                f"Trade attempt failed ({self.order_failures_for_market}/{self.settings.max_order_failures}): {exc}"
            )
            if self.order_failures_for_market >= self.settings.max_order_failures:
                self.skip_current_market = True
                if self.trade_logger:
                    self.trade_logger.skip_market()
                self.console.warning(
                    f"Skipping this market after {self.settings.max_order_failures} failed order attempts"
                )

    def _place_buy_up(self, market: MarketInfo, amount: float) -> None:
        if isinstance(self.execution_engine, PaperTradingEngine):
            _ = self.execution_engine.buy_up(
                market,
                amount=amount,
                current_price=self.last_market_odds.get("up_probability", 0.5),
            )
            if self.trade_logger:
                up_price = self.last_market_odds.get("up_probability", 0.5)
                _snap = self._trade_snapshot()
                self.trade_logger.log_trade(
                    action="BUY",
                    direction="UP",
                    shares=amount / up_price if up_price > 0 else 0,
                    price=up_price,
                    cost=amount,
                    balance_after=self.execution_engine.get_balance().usdc_balance,
                    btc_price=_snap["btc_price"],
                    rsi=_snap["rsi"],
                    signal_score=_snap["signal_score"],
                    phase=_snap["phase"],
                )
            return
        if isinstance(self.execution_engine, OrderManager):
            up_price = self.last_market_odds.get("up_probability", 0.5)
            response = self.execution_engine.buy_up(
                market,
                amount=amount,
                decision_price=up_price,
            )
            if response.status.upper() in {"REJECTED", "FAILED", "CANCELED"}:
                raise RuntimeError(response.error_msg or "order rejected")
            if self.trade_logger and self.execution_engine._trades:
                _lt = self.execution_engine._trades[-1]
                self._log_trade_event(
                    action="BUY",
                    direction="UP",
                    shares=_lt.size,
                    price=_lt.price,
                    cost=_lt.total_cost,
                )

    def _place_buy_down(self, market: MarketInfo, amount: float) -> None:
        if isinstance(self.execution_engine, PaperTradingEngine):
            _ = self.execution_engine.buy_down(
                market,
                amount=amount,
                current_price=self.last_market_odds.get("down_probability", 0.5),
            )
            if self.trade_logger:
                down_price = self.last_market_odds.get("down_probability", 0.5)
                _snap = self._trade_snapshot()
                self.trade_logger.log_trade(
                    action="BUY",
                    direction="DOWN",
                    shares=amount / down_price if down_price > 0 else 0,
                    price=down_price,
                    cost=amount,
                    balance_after=self.execution_engine.get_balance().usdc_balance,
                    btc_price=_snap["btc_price"],
                    rsi=_snap["rsi"],
                    signal_score=_snap["signal_score"],
                    phase=_snap["phase"],
                )
            return
        if isinstance(self.execution_engine, OrderManager):
            down_price = self.last_market_odds.get("down_probability", 0.5)
            response = self.execution_engine.buy_down(
                market,
                amount=amount,
                decision_price=down_price,
            )
            if response.status.upper() in {"REJECTED", "FAILED", "CANCELED"}:
                raise RuntimeError(response.error_msg or "order rejected")
            if self.trade_logger and self.execution_engine._trades:
                _lt = self.execution_engine._trades[-1]
                self._log_trade_event(
                    action="BUY",
                    direction="DOWN",
                    shares=_lt.size,
                    price=_lt.price,
                    cost=_lt.total_cost,
                )

    def _target_token_price(self, action: str) -> float:
        """Return the token price for the side we're about to buy."""
        if action == "BUY_UP":
            return self.last_market_odds.get("up_probability", 0.5)
        elif action == "BUY_DOWN":
            return self.last_market_odds.get("down_probability", 0.5)
        return 0.5

    def _trade_snapshot(self) -> dict:
        """Return current market snapshot for trade logging."""
        import re as _re

        phase = ""
        score = None
        if self.last_decision:
            score = self.last_decision.edge
            m = _re.search(r"Phase: (\w+)", self.last_decision.reason)
            if m:
                phase = m.group(1)
        # Use the same fallback chain as _build_window_indicators() so
        # trade logs always capture the real BTC price even when the
        # RTDS WebSocket hasn't delivered data yet.
        btc_price = 0.0
        if self.crypto_feed is not None and self.crypto_feed.has_data:
            btc_price = self.crypto_feed.get_current_price()
        if btc_price == 0.0 and self.feed is not None:
            btc_price = self.feed.get_current_price()
        return {
            "btc_price": btc_price if btc_price > 0 else None,
            "rsi": self._last_indicators.get("rsi_14"),
            "signal_score": score,
            "phase": phase or None,
        }

    def _log_trade_event(
        self,
        *,
        action: str,
        direction: str,
        shares: float,
        price: float,
        cost: float,
        pnl: float | None = None,
        exit_reason: str | None = None,
        entry_price: float | None = None,
    ) -> None:
        """Log a trade event to SQLite for both paper and live modes."""
        if not self.trade_logger:
            return
        _snap = self._trade_snapshot()
        self.trade_logger.log_trade(
            action=action,
            direction=direction,
            shares=shares,
            price=price,
            cost=cost,
            pnl=pnl,
            balance_after=self._get_current_balance(),
            exit_reason=exit_reason,
            entry_price=entry_price,
            btc_price=_snap["btc_price"],
            rsi=_snap["rsi"],
            signal_score=_snap["signal_score"],
            phase=_snap["phase"],
        )

    @staticmethod
    def _value_size_multiplier(token_price: float) -> float:
        """Scale position size inversely with token price.

        Cheaper tokens = better risk/reward = bigger bets.
        At $0.25 -> 2.0x (deep value, max conviction)
        At $0.35 -> 1.5x (good value)
        At $0.45 -> 1.0x (fair value)
        At $0.55 -> 0.5x (expensive, minimal bet)
        At $0.65 -> 0.25x (overpriced, almost never buy)
        """
        if token_price >= 0.60:
            return 0.25
        elif token_price >= 0.50:
            return 0.50
        elif token_price >= 0.40:
            return 1.0
        elif token_price >= 0.30:
            return 1.5
        else:
            return 2.0

    # ------------------------------------------------------------------
    # Trailing stop logic
    # ------------------------------------------------------------------

    def _reset_trailing_stops(self) -> None:
        """Reset trailing stop and take-profit trackers for a new market."""
        self.peak_position_value = 0.0
        self.peak_position_profit = 0.0
        self.trailing_stop_triggered = ""
        self._tp_levels_hit.clear()
        self._tp_trailing_active.clear()
        self._tp_trailing_peak.clear()

    def _check_trailing_stops(self, market: MarketInfo) -> bool:
        """Check whether any trailing stop condition is met.

        Trailing stop loss: position value dropped X% from its peak.
        Trailing stop win : position was profitable and value dropped
                            X% from its peak profitable level.

        Returns True if a stop was triggered (caller should sell).
        """
        tsl = self.settings.trailing_stop_loss_pct
        tsw = self.settings.trailing_stop_win_pct
        if tsl is None and tsw is None:
            return False

        positions = self._positions_for_market(market)
        if not positions:
            return False

        # Compute aggregate position value and cost.
        total_cost = 0.0
        total_value = 0.0
        for pos in positions:
            cost = pos.size * pos.entry_price
            total_cost += cost
            if pos.direction == "UP":
                current_price = self.last_market_odds.get("up_probability", 0.5)
            else:
                current_price = self.last_market_odds.get("down_probability", 0.5)
            total_value += pos.size * current_price

        profit = total_value - total_cost

        # Update peaks (only ratchet upward).
        self.peak_position_value = max(self.peak_position_value, total_value)
        if profit > 0:
            self.peak_position_profit = max(self.peak_position_profit, profit)

        # --- trailing stop LOSS ---
        # Protect cheap entries: if average entry price is in deep-value
        # territory (< $0.35), skip the trailing stop loss.  The max
        # downside is already capped (risk $0.35 to gain $0.65) and a
        # trailing stop would prematurely exit positions that could
        # resolve to $1.00.
        avg_entry = total_cost / sum(p.size for p in positions) if positions else 0.5
        cheap_entry = avg_entry < 0.35
        if tsl is not None and self.peak_position_value > 0 and not cheap_entry:
            drop_pct = (
                (self.peak_position_value - total_value)
                / self.peak_position_value
                * 100.0
            )
            if drop_pct >= tsl:
                self.trailing_stop_triggered = (
                    f"Stop loss: value dropped {drop_pct:.1f}% from peak "
                    f"(threshold {tsl:.1f}%)"
                )
                return True

        # --- trailing stop WIN ---
        if tsw is not None and self.peak_position_profit > 0 and total_cost > 0:
            # Profit pullback as % of cost basis.
            profit_pullback_pct = (
                (self.peak_position_profit - profit) / total_cost * 100.0
            )
            if profit_pullback_pct >= tsw:
                self.trailing_stop_triggered = (
                    f"Stop win: profit pulled back {profit_pullback_pct:.1f}% "
                    f"of cost from peak (threshold {tsw:.1f}%)"
                )
                return True

        return False

    def _execute_trailing_stop_sell(self, market: MarketInfo, live: Live) -> None:
        """Sell all positions on this market because a trailing stop fired."""
        positions = self._positions_for_market(market)
        if not positions:
            return

        for pos in positions:
            if pos.direction == "UP":
                current_price = self.last_market_odds.get("up_probability", 0.5)
            else:
                current_price = self.last_market_odds.get("down_probability", 0.5)

            try:
                if isinstance(self.execution_engine, PaperTradingEngine):
                    self.execution_engine.sell_position(market, pos, current_price)
                    if self.trade_logger:
                        pnl = (current_price - pos.entry_price) * pos.size
                        _snap = self._trade_snapshot()
                        self.trade_logger.log_trade(
                            action="SELL",
                            direction=pos.direction,
                            shares=pos.size,
                            price=current_price,
                            cost=pos.entry_price * pos.size,
                            pnl=pnl,
                            entry_price=pos.entry_price,
                            balance_after=self.execution_engine.get_balance().usdc_balance,
                            exit_reason="trailing_stop",
                            btc_price=_snap["btc_price"],
                            rsi=_snap["rsi"],
                            signal_score=_snap["signal_score"],
                            phase=_snap["phase"],
                        )
                elif isinstance(self.execution_engine, OrderManager):
                    response = self.execution_engine.sell_position(pos)
                    if response.status.upper() in {"REJECTED", "FAILED", "CANCELED"}:
                        self.console.warning(
                            f"Trailing stop sell rejected: {response.error_msg}"
                        )
                        continue
                    if self.trade_logger and self.execution_engine._trades:
                        _lt = self.execution_engine._trades[-1]
                        self._log_trade_event(
                            action="SELL",
                            direction=pos.direction,
                            shares=_lt.size,
                            price=_lt.price,
                            cost=pos.entry_price * _lt.size,
                            pnl=(_lt.price - pos.entry_price) * _lt.size,
                            entry_price=pos.entry_price,
                            exit_reason="trailing_stop",
                        )
            except Exception as exc:
                self.console.warning(f"Trailing stop sell failed: {exc}")
                continue

        self.skip_current_market = True
        if self.trade_logger:
            self.trade_logger.skip_market()
        self._update_dashboard(live)

    # ------------------------------------------------------------------
    # Per-position stop loss (P4)
    # ------------------------------------------------------------------

    def _check_per_position_stops(self, market: MarketInfo, live: Live) -> None:
        """Sell any individual position whose loss exceeds the per-position stop."""
        threshold = self.settings.per_position_stop_loss_pct
        if threshold is None:
            threshold = 30.0

        positions = self._positions_for_market(market)
        if not positions:
            return

        threshold_frac = threshold / 100.0
        for pos in positions:
            if pos.direction == "UP":
                current_price = self.last_market_odds.get("up_probability", 0.5)
            else:
                current_price = self.last_market_odds.get("down_probability", 0.5)

            if pos.entry_price <= 0:
                continue
            pnl_pct = (current_price - pos.entry_price) / pos.entry_price

            if pnl_pct < -threshold_frac:
                self.console.warning(
                    f"Per-position stop: {pos.direction} position lost "
                    f"{abs(pnl_pct):.1%} (threshold {threshold:.1f}%), selling"
                )
                # Ban re-entry in this direction for remainder of market.
                self._stopped_out_directions.add(pos.direction)
                try:
                    if isinstance(self.execution_engine, PaperTradingEngine):
                        self.execution_engine.sell_position(market, pos, current_price)
                        if self.trade_logger:
                            pnl = (current_price - pos.entry_price) * pos.size
                            _snap = self._trade_snapshot()
                            self.trade_logger.log_trade(
                                action="SELL",
                                direction=pos.direction,
                                shares=pos.size,
                                price=current_price,
                                cost=pos.entry_price * pos.size,
                                pnl=pnl,
                                entry_price=pos.entry_price,
                                balance_after=self.execution_engine.get_balance().usdc_balance,
                                exit_reason="stop_loss",
                                btc_price=_snap["btc_price"],
                                rsi=_snap["rsi"],
                                signal_score=_snap["signal_score"],
                                phase=_snap["phase"],
                            )
                    elif isinstance(self.execution_engine, OrderManager):
                        self.execution_engine.sell_position(pos)
                        if self.trade_logger and self.execution_engine._trades:
                            _lt = self.execution_engine._trades[-1]
                            self._log_trade_event(
                                action="SELL",
                                direction=pos.direction,
                                shares=_lt.size,
                                price=_lt.price,
                                cost=pos.entry_price * _lt.size,
                                pnl=(_lt.price - pos.entry_price) * _lt.size,
                                entry_price=pos.entry_price,
                                exit_reason="stop_loss",
                            )
                except Exception as exc:
                    self.console.warning(f"Per-position stop sell failed: {exc}")

        self._update_dashboard(live)

    # ------------------------------------------------------------------
    # Take-profit logic
    # ------------------------------------------------------------------

    def _check_take_profit(self, market: MarketInfo, live: Live) -> None:
        """Multi-level take-profit with optional trailing.

        Level system:
          Level 1: sell take_profit_partial_pct% of position at take_profit_pct.
          Level 2: sell remaining at take_profit_pct_final.
          If take_profit_pct_final is None, level 1 sells 100%.

        Trailing:
          When trailing_take_profit_pct is set, the *final* level does NOT
          sell immediately.  Instead, it activates trailing mode: the bot
          tracks peak profit and sells when profit drops
          trailing_take_profit_pct percentage points from the peak.

        Safety overrides (bypass levels/trailing, sell 100% immediately):
          - Token price >= take_profit_price_ceiling (asymmetric risk).
          - Signal reversal while profitable (>= half threshold).

        In the last 150 seconds, profit thresholds are halved.
        """
        tp_pct = self.settings.take_profit_pct
        ceiling = self.settings.take_profit_price_ceiling
        tp_final = self.settings.take_profit_pct_final
        partial_pct = self.settings.take_profit_partial_pct
        trailing_tp = self.settings.trailing_take_profit_pct

        # Feature is disabled if no percentage threshold is configured
        if tp_pct is None:
            return

        positions = self._positions_for_market(market)
        if not positions:
            return

        seconds_remaining = self._seconds_remaining(market)

        # Time-adjusted thresholds: halve in the last 150s
        time_factor = 0.5 if seconds_remaining < 150 else 1.0
        effective_tp1 = tp_pct * time_factor
        effective_tp2 = (tp_final * time_factor) if tp_final is not None else None
        tp1_frac = effective_tp1 / 100.0
        tp2_frac = (effective_tp2 / 100.0) if effective_tp2 is not None else None
        has_level_2 = tp2_frac is not None

        # Current signal for reversal detection
        current_action = (
            self.last_decision.action if self.last_decision is not None else "HOLD"
        )

        for pos in positions:
            if pos.direction == "UP":
                current_price = self.last_market_odds.get("up_probability", 0.5)
            else:
                current_price = self.last_market_odds.get("down_probability", 0.5)

            if pos.entry_price <= 0:
                continue
            pnl_pct = (current_price - pos.entry_price) / pos.entry_price

            # Must be profitable to trigger any take-profit logic
            if pnl_pct <= 0:
                continue

            pos_key = (market.slug, pos.direction)
            levels_hit = self._tp_levels_hit.get(pos_key, set())

            # ── Safety override 1: price ceiling (always full sell) ──
            if current_price >= ceiling:
                reason = (
                    f"price {current_price:.2f} >= {ceiling:.2f} ceiling "
                    f"(remaining upside ${1.0 - current_price:.2f}, "
                    f"downside ${current_price:.2f})"
                )
                self._execute_tp_sell(market, pos, current_price, pos.size, reason)
                # Deactivate trailing if it was running
                self._tp_trailing_active.pop(pos_key, None)
                self._tp_trailing_peak.pop(pos_key, None)
                continue

            # ── Safety override 2: signal reversal (always full sell) ──
            reversal_threshold = tp1_frac * 0.5
            signal_opposes = (
                pos.direction == "UP" and current_action == "BUY_DOWN"
            ) or (pos.direction == "DOWN" and current_action == "BUY_UP")
            if pnl_pct >= reversal_threshold and signal_opposes:
                reason = (
                    f"signal reversed to {current_action} while "
                    f"{pnl_pct:.1%} profitable \u2014 locking gains"
                )
                self._execute_tp_sell(market, pos, current_price, pos.size, reason)
                self._tp_trailing_active.pop(pos_key, None)
                self._tp_trailing_peak.pop(pos_key, None)
                continue

            # ── Trailing TP check (if active for this position) ──
            if self._tp_trailing_active.get(pos_key, False):
                peak = self._tp_trailing_peak.get(pos_key, pnl_pct)
                peak = max(peak, pnl_pct)
                self._tp_trailing_peak[pos_key] = peak

                assert trailing_tp is not None  # noqa: S101
                trailing_drop = peak - pnl_pct
                trailing_frac = trailing_tp / 100.0
                if trailing_drop >= trailing_frac:
                    level_label = "Level 2" if has_level_2 else ""
                    reason = (
                        f"{level_label} trailing TP: profit dropped "
                        f"{pnl_pct:.1%} from peak {peak:.1%} "
                        f"(pullback {trailing_drop:.1%} >= {trailing_tp:.1f}%)"
                    ).strip()
                    self._execute_tp_sell(market, pos, current_price, pos.size, reason)
                    self._tp_trailing_active.pop(pos_key, None)
                    self._tp_trailing_peak.pop(pos_key, None)
                # Still trailing — skip level checks
                continue

            # ── Level 1 check ──
            if 1 not in levels_hit and pnl_pct >= tp1_frac:
                if has_level_2:
                    # Partial sell at level 1, keep rest for level 2
                    shares = pos.size * (partial_pct / 100.0)
                    reason = (
                        f"Level 1: profit {pnl_pct:.1%} >= "
                        f"{effective_tp1:.1f}% \u2014 selling {partial_pct:.0f}%"
                    )
                    self._execute_tp_sell(market, pos, current_price, shares, reason)
                    levels_hit.add(1)
                    self._tp_levels_hit[pos_key] = levels_hit
                elif trailing_tp is not None:
                    # Single level with trailing: activate trailing mode
                    self._tp_trailing_active[pos_key] = True
                    self._tp_trailing_peak[pos_key] = pnl_pct
                    self.console.info(
                        f"Take profit: {pos.direction} profit {pnl_pct:.1%} "
                        f">= {effective_tp1:.1f}% \u2014 trailing mode activated"
                    )
                    levels_hit.add(1)
                    self._tp_levels_hit[pos_key] = levels_hit
                else:
                    # Single level, no trailing: sell 100%
                    reason = f"profit {pnl_pct:.1%} >= {effective_tp1:.1f}% threshold"
                    self._execute_tp_sell(market, pos, current_price, pos.size, reason)
                    levels_hit.add(1)
                    self._tp_levels_hit[pos_key] = levels_hit
                continue

            # ── Level 2 check (only if level 1 was hit) ──
            if (
                has_level_2
                and 1 in levels_hit
                and 2 not in levels_hit
                and tp2_frac is not None
                and pnl_pct >= tp2_frac
            ):
                if trailing_tp is not None:
                    # Level 2 with trailing: activate trailing mode
                    self._tp_trailing_active[pos_key] = True
                    self._tp_trailing_peak[pos_key] = pnl_pct
                    self.console.info(
                        f"Take profit: {pos.direction} profit {pnl_pct:.1%} "
                        f">= {effective_tp2:.1f}% (L2) \u2014 trailing mode activated"
                    )
                    levels_hit.add(2)
                    self._tp_levels_hit[pos_key] = levels_hit
                else:
                    # Level 2, no trailing: sell remaining 100%
                    reason = (
                        f"Level 2: profit {pnl_pct:.1%} >= "
                        f"{effective_tp2:.1f}% threshold"
                    )
                    self._execute_tp_sell(market, pos, current_price, pos.size, reason)
                    levels_hit.add(2)
                    self._tp_levels_hit[pos_key] = levels_hit

        self._update_dashboard(live)

    def _execute_tp_sell(
        self,
        market: MarketInfo,
        pos: "Position",
        current_price: float,
        shares: float,
        reason: str,
    ) -> None:
        """Execute a take-profit sell (full or partial)."""
        is_partial = shares < pos.size
        label = (
            f"{shares:.0f}/{pos.size:.0f} {pos.direction}"
            if is_partial
            else f"{pos.direction}"
        )
        self.console.profit(f"Take profit: selling {label} position \u2014 {reason}")

        try:
            if isinstance(self.execution_engine, PaperTradingEngine):
                if is_partial:
                    self.execution_engine.sell_partial(
                        market, pos, shares, current_price
                    )
                else:
                    self.execution_engine.sell_position(market, pos, current_price)
                if self.trade_logger:
                    pnl = (current_price - pos.entry_price) * shares
                    _snap = self._trade_snapshot()
                    self.trade_logger.log_trade(
                        action="SELL",
                        direction=pos.direction,
                        shares=shares,
                        price=current_price,
                        cost=pos.entry_price * shares,
                        pnl=pnl,
                        entry_price=pos.entry_price,
                        balance_after=self.execution_engine.get_balance().usdc_balance,
                        exit_reason="take_profit",
                        btc_price=_snap["btc_price"],
                        rsi=_snap["rsi"],
                        signal_score=_snap["signal_score"],
                        phase=_snap["phase"],
                    )
                # Record take-profit cooldown to prevent immediate re-entry.
                self._tp_cooldown[pos.direction] = time.monotonic()
                # Track the entry price of the TP'd position so we only
                # re-enter if the token price drops back to this level.
                self._tp_entry_prices[pos.direction] = pos.entry_price
            elif isinstance(self.execution_engine, OrderManager):
                if is_partial:
                    response = self.execution_engine.sell_partial(pos, shares)
                else:
                    response = self.execution_engine.sell_position(pos)
                if response.status.upper() in {"REJECTED", "FAILED", "CANCELED"}:
                    tp_type = "partial " if is_partial else ""
                    self.console.warning(
                        f"Take profit {tp_type}sell rejected: {response.error_msg}"
                    )
                elif self.trade_logger and self.execution_engine._trades:
                    _lt = self.execution_engine._trades[-1]
                    self._log_trade_event(
                        action="SELL",
                        direction=pos.direction,
                        shares=_lt.size,
                        price=_lt.price,
                        cost=pos.entry_price * _lt.size,
                        pnl=(_lt.price - pos.entry_price) * _lt.size,
                        entry_price=pos.entry_price,
                        exit_reason="take_profit",
                    )
        except Exception as exc:
            self.console.warning(f"Take profit sell failed: {exc}")

    # ------------------------------------------------------------------
    # HOLD-signal exit logic (P1)
    # ------------------------------------------------------------------

    def _evaluate_hold_exits(self, market: MarketInfo, live: Live) -> None:
        """During HOLD signals, exit positions that are losing or running out of time."""
        if self.skip_current_market:
            return

        positions = self._positions_for_market(market)
        if not positions:
            return

        seconds_remaining = self._seconds_remaining(market)
        loss_threshold = self.settings.hold_exit_loss_pct / 100.0
        time_threshold = self.settings.hold_exit_time_threshold

        for pos in positions:
            if pos.direction == "UP":
                current_price = self.last_market_odds.get("up_probability", 0.5)
            else:
                current_price = self.last_market_odds.get("down_probability", 0.5)

            if pos.entry_price <= 0:
                continue
            pnl_pct = (current_price - pos.entry_price) / pos.entry_price

            # Condition 1: losing more than hold_exit_loss_pct
            loss_exit = pnl_pct < -loss_threshold
            # Condition 2: < time_threshold seconds remaining with ANY loss
            time_exit = seconds_remaining < time_threshold and pnl_pct < 0

            if not (loss_exit or time_exit):
                continue

            reason = (
                f"loss {abs(pnl_pct):.1%} > {self.settings.hold_exit_loss_pct}%"
                if loss_exit
                else f"{seconds_remaining}s remaining with {pnl_pct:+.1%} loss"
            )
            self.console.info(f"HOLD exit: selling {pos.direction} — {reason}")

            try:
                if isinstance(self.execution_engine, PaperTradingEngine):
                    self.execution_engine.sell_position(market, pos, current_price)
                    if self.trade_logger:
                        pnl = (current_price - pos.entry_price) * pos.size
                        _snap = self._trade_snapshot()
                        self.trade_logger.log_trade(
                            action="SELL",
                            direction=pos.direction,
                            shares=pos.size,
                            price=current_price,
                            cost=pos.entry_price * pos.size,
                            pnl=pnl,
                            entry_price=pos.entry_price,
                            balance_after=self.execution_engine.get_balance().usdc_balance,
                            exit_reason="hold_exit",
                            btc_price=_snap["btc_price"],
                            rsi=_snap["rsi"],
                            signal_score=_snap["signal_score"],
                            phase=_snap["phase"],
                        )
                elif isinstance(self.execution_engine, OrderManager):
                    self.execution_engine.sell_position(pos)
                    if self.trade_logger and self.execution_engine._trades:
                        _lt = self.execution_engine._trades[-1]
                        self._log_trade_event(
                            action="SELL",
                            direction=pos.direction,
                            shares=_lt.size,
                            price=_lt.price,
                            cost=pos.entry_price * _lt.size,
                            pnl=(_lt.price - pos.entry_price) * _lt.size,
                            entry_price=pos.entry_price,
                            exit_reason="hold_exit",
                        )
            except Exception as exc:
                self.console.warning(f"HOLD exit sell failed: {exc}")

        self._update_dashboard(live)

    # ------------------------------------------------------------------
    # Signal confirmation state machine (P2)
    # ------------------------------------------------------------------

    def _apply_signal_confirmation(
        self, decision: StrategyDecision
    ) -> StrategyDecision:
        """Apply 2-tick debounce: require 2 consecutive aligned signals to switch.

        Returns the original decision if confirmed, or a HOLD decision if
        still in the confirming phase.
        """
        action = decision.action
        state = self._signal_state
        came_from = self._signal_confirming_from

        # HIGH vol bypass: skip confirmation, act immediately
        if self._vol_context and self._vol_context.regime == VolatilityRegime.HIGH:
            return decision

        hold_decision = StrategyDecision(
            action="HOLD",
            edge=decision.edge,
            signals=decision.signals,
            reason=f"Signal confirmation pending ({decision.action}). {decision.reason}",
        )

        if state == "NEUTRAL":
            if action == "BUY_UP":
                self._signal_state = "CONFIRMING_UP"
                self._signal_confirming_from = "NEUTRAL"
                return hold_decision
            elif action == "BUY_DOWN":
                self._signal_state = "CONFIRMING_DOWN"
                self._signal_confirming_from = "NEUTRAL"
                return hold_decision
            return decision  # HOLD → stay NEUTRAL

        elif state == "CONFIRMING_UP":
            if action == "BUY_UP":
                self._signal_state = "LONG_UP"
                return decision  # confirmed!
            elif action == "BUY_DOWN":
                self._signal_state = "CONFIRMING_DOWN"
                self._signal_confirming_from = came_from
                return hold_decision
            else:  # HOLD → revert
                self._signal_state = came_from
                return decision

        elif state == "LONG_UP":
            if action == "BUY_UP":
                return decision  # continue
            elif action == "BUY_DOWN":
                self._signal_state = "CONFIRMING_DOWN"
                self._signal_confirming_from = "LONG_UP"
                return hold_decision
            return hold_decision  # HOLD → stay LONG_UP, output HOLD

        elif state == "CONFIRMING_DOWN":
            if action == "BUY_DOWN":
                self._signal_state = "LONG_DOWN"
                return decision  # confirmed!
            elif action == "BUY_UP":
                self._signal_state = "CONFIRMING_UP"
                self._signal_confirming_from = came_from
                return hold_decision
            else:  # HOLD → revert
                self._signal_state = came_from
                return decision

        elif state == "LONG_DOWN":
            if action == "BUY_DOWN":
                return decision  # continue
            elif action == "BUY_UP":
                self._signal_state = "CONFIRMING_UP"
                self._signal_confirming_from = "LONG_DOWN"
                return hold_decision
            return hold_decision  # HOLD → stay LONG_DOWN, output HOLD

        return decision  # fallback

    # ------------------------------------------------------------------
    # Exit-window logic (P3)
    # ------------------------------------------------------------------

    def _sell_exit_window_losers(self, market: MarketInfo, live: Live) -> None:
        """Exit-only mode: sell any position currently at a loss (current < entry)."""
        positions = self._positions_for_market(market)
        for pos in positions:
            if pos.direction == "UP":
                current_price = self.last_market_odds.get("up_probability", 0.5)
            else:
                current_price = self.last_market_odds.get("down_probability", 0.5)

            if pos.entry_price > 0 and current_price >= pos.entry_price:
                continue  # profitable — let it ride to resolution

            self.console.info(
                f"Exit-window: selling losing {pos.direction} position "
                f"(entry {pos.entry_price:.2f}, now {current_price:.2f})"
            )
            try:
                if isinstance(self.execution_engine, PaperTradingEngine):
                    self.execution_engine.sell_position(market, pos, current_price)
                    if self.trade_logger:
                        pnl = (current_price - pos.entry_price) * pos.size
                        _snap = self._trade_snapshot()
                        self.trade_logger.log_trade(
                            action="SELL",
                            direction=pos.direction,
                            shares=pos.size,
                            price=current_price,
                            cost=pos.entry_price * pos.size,
                            pnl=pnl,
                            entry_price=pos.entry_price,
                            balance_after=self.execution_engine.get_balance().usdc_balance,
                            exit_reason="exit_window",
                            btc_price=_snap["btc_price"],
                            rsi=_snap["rsi"],
                            signal_score=_snap["signal_score"],
                            phase=_snap["phase"],
                        )
                elif isinstance(self.execution_engine, OrderManager):
                    self.execution_engine.sell_position(pos)
                    if self.trade_logger and self.execution_engine._trades:
                        _lt = self.execution_engine._trades[-1]
                        self._log_trade_event(
                            action="SELL",
                            direction=pos.direction,
                            shares=_lt.size,
                            price=_lt.price,
                            cost=pos.entry_price * _lt.size,
                            pnl=(_lt.price - pos.entry_price) * _lt.size,
                            entry_price=pos.entry_price,
                            exit_reason="exit_window",
                        )
            except Exception as exc:
                self.console.warning(f"Exit-window sell failed: {exc}")

        self._update_dashboard(live)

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

    def _resolve_and_print_market(self) -> None:
        """Resolve the current market and print results outside Live."""
        if self.current_market is None:
            return
        self._wait_for_resolution_window(self.current_market)
        self._resolve_current_market_positions(self.current_market)
        # End market logging
        if self.trade_logger and self.current_market:
            self.trade_logger.end_market(
                outcome=self._determine_outcome(),
            )
        self._check_hard_loss_limit()

    def _rotate_market(self) -> None:
        """Reset per-market state for the next market rotation."""
        # Unsubscribe from old tokens so prices don't bleed into the next market.
        # Use unsubscribe() directly instead of subscribe("", "") to avoid
        # sending invalid empty-string subscription messages that can disrupt
        # the WebSocket connection.
        if self.polymarket_feed is not None and self.current_market is not None:
            old_ids = [
                self.current_market.token_id_yes,
                self.current_market.token_id_no,
            ]
            self.polymarket_feed.unsubscribe(old_ids)
        self.current_market = None
        self.current_market_entry_price = None
        self.current_market_exit_price = None
        self.skip_current_market = False
        self.order_failures_for_market = 0
        self._reset_trailing_stops()
        self._last_order_time = 0.0
        self._market_buy_count.clear()
        self._recent_up_prices.clear()
        self._stopped_out_directions.clear()
        self._tp_cooldown.clear()
        self._tp_entry_prices.clear()
        self._signal_state = "NEUTRAL"
        self._signal_confirming_from = "NEUTRAL"
        # Reset display state so the dashboard doesn't show stale data from
        # the previous market during the countdown to the next one.
        self.last_decision = None
        self.last_market_odds = {
            "up_probability": 0.5,
            "down_probability": 0.5,
        }
        self.last_orderbook_metrics = {
            "imbalance": 0.5,
            "spread": 0.0,
            "midpoint": 0.5,
            "bid_depth": 0.0,
            "ask_depth": 0.0,
            "pressure_ratio": 1.0,
        }
        # Clear closed positions from previous market
        if isinstance(self.execution_engine, PaperTradingEngine):
            self.execution_engine.clear_closed_positions()

    def _wait_for_resolution_window(self, market: MarketInfo) -> None:
        while self.is_running:
            seconds_since_close = (
                datetime.now(timezone.utc) - market.end_time
            ).total_seconds()
            if seconds_since_close >= 5:
                return
            time.sleep(1.0)

    def _resolve_current_market_positions(self, market: MarketInfo) -> None:
        # Use real-time RTDS price for resolution, fall back to candle.
        exit_price = (
            self.crypto_feed.get_current_price()
            if self.crypto_feed is not None and self.crypto_feed.has_data
            else 0.0
        )
        if exit_price == 0.0:
            latest_candle = self.feed.get_latest() if self.feed is not None else None
            if latest_candle is not None:
                exit_price = latest_candle.close
        if exit_price > 0:
            self.current_market_exit_price = exit_price
            if self.current_market_entry_price is None:
                self.current_market_entry_price = exit_price

        if isinstance(self.execution_engine, PaperTradingEngine):
            outcome = self._determine_outcome()
            winning_dir = "UP" if outcome == "Up" else "DOWN"
            # Capture positions BEFORE resolve clears them
            pre_resolve_positions = self._positions_for_market(market)
            pnl = self.execution_engine.resolve_market(market, outcome)
            if self.trade_logger:
                _snap = self._trade_snapshot()
                if pre_resolve_positions:
                    # Log each position's resolution individually
                    for pos in pre_resolve_positions:
                        settle_price = 1.0 if pos.direction == winning_dir else 0.0
                        pos_pnl = (settle_price - pos.entry_price) * pos.size
                        self.trade_logger.log_trade(
                            action="SELL",
                            direction=pos.direction,
                            shares=pos.size,
                            price=settle_price,
                            cost=pos.entry_price * pos.size,
                            pnl=pos_pnl,
                            entry_price=pos.entry_price,
                            balance_after=self.execution_engine.get_balance().usdc_balance,
                            exit_reason="market_resolution",
                            btc_price=_snap["btc_price"],
                            rsi=_snap["rsi"],
                            signal_score=_snap["signal_score"],
                            phase=_snap["phase"],
                        )
                else:
                    # No positions — still log the resolution event
                    self.trade_logger.log_trade(
                        action="SELL",
                        direction=outcome.upper(),
                        shares=0,
                        price=1.0 if outcome == "Up" else 0.0,
                        cost=0,
                        pnl=pnl,
                        balance_after=self.execution_engine.get_balance().usdc_balance,
                        exit_reason="market_resolution",
                        btc_price=_snap["btc_price"],
                        rsi=_snap["rsi"],
                        signal_score=_snap["signal_score"],
                        phase=_snap["phase"],
                    )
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
            outcome = self._determine_outcome()
            open_positions = self.execution_engine.get_positions(market)
            if open_positions:
                winning_dir = "UP" if outcome == "Up" else "DOWN"
                total_pnl = 0.0
                for pos in open_positions:
                    if pos.direction == winning_dir:
                        pnl = (1.0 - pos.entry_price) * pos.size
                    else:
                        pnl = -pos.entry_price * pos.size
                    total_pnl += pnl
                    # Record a synthetic sell trade for PnL tracking
                    self.execution_engine._trades.append(
                        Trade(
                            order_id=f"resolution-{market.slug[:12]}",
                            market_slug=market.slug,
                            side="SELL",
                            direction=pos.direction,
                            size=pos.size,
                            price=1.0 if pos.direction == winning_dir else 0.0,
                            total_cost=pos.size * pos.entry_price,
                            fee=0.0,
                            timestamp=datetime.now(timezone.utc),
                            is_paper=False,
                        )
                    )
                    self._log_trade_event(
                        action="SELL",
                        direction=pos.direction,
                        shares=pos.size,
                        price=1.0 if pos.direction == winning_dir else 0.0,
                        cost=pos.entry_price * pos.size,
                        pnl=pnl,
                        entry_price=pos.entry_price,
                        exit_reason="market_resolution",
                    )
                if total_pnl >= 0:
                    self.console.profit(
                        f"Market resolved {outcome.upper()} — estimated PnL: ${total_pnl:.2f}"
                    )
                else:
                    self.console.loss(
                        f"Market resolved {outcome.upper()} — estimated PnL: ${total_pnl:.2f}"
                    )
            else:
                self.console.info(
                    f"Market resolved {outcome.upper()} — no open positions"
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
        market_status = (
            "ACTIVE"
            if self.current_market is not None
            and not self._market_is_closed(self.current_market)
            else "CLOSED"
        )

        # Pass actual end/start times so the dashboard can compute a
        # live countdown on every Rich render frame (4 fps) without
        # waiting for the bot loop to cycle.
        market_end_time = (
            self.current_market.end_time if self.current_market is not None else None
        )
        market_start_time = (
            self.current_market.start_time if self.current_market is not None else None
        )

        latest_candle = self.feed.get_latest() if self.feed is not None else None
        history = self.feed.get_history(6) if self.feed is not None else []

        # Real-time BTC price: prefer Polymarket RTDS (matches their
        # resolution source), fall back to BinanceFeed live candle.
        btc_price = 0.0
        if self.crypto_feed is not None and self.crypto_feed.has_data:
            btc_price = self.crypto_feed.get_current_price()
        if btc_price == 0.0 and self.feed is not None:
            btc_price = self.feed.get_current_price()
        if btc_price == 0.0 and latest_candle is not None:
            btc_price = latest_candle.close

        # Price change: prefer RTDS rolling window, else candle history.
        if self.crypto_feed is not None and self.crypto_feed.has_data:
            price_change_5min = self.crypto_feed.get_price_change_pct(300.0)
        elif len(history) >= 2 and history[0].close > 0:
            price_change_5min = (
                (history[-1].close - history[0].close) / history[0].close
            ) * 100
        else:
            price_change_5min = 0.0

        # UP/DOWN prices for display.  The REST-derived last_market_odds
        # (set by _extract_market_odds each tick) is the source of truth.
        # The WS feed object is passed to DynamicStatusLine for real-time
        # 4fps reads, with these values as the fallback.
        up_price = self.last_market_odds.get("up_probability", 0.0)
        down_price = self.last_market_odds.get("down_probability", 0.0)

        positions = []
        if self.current_market is not None:
            positions = self._positions_for_market(self.current_market)

        closed_positions: list["Position"] = []
        if isinstance(self.execution_engine, PaperTradingEngine):
            closed_positions = self.execution_engine.get_closed_positions()
            if self.current_market is not None:
                closed_positions = [
                    p
                    for p in closed_positions
                    if p.market_slug == self.current_market.slug
                ]

        all_trades: list[Trade] = []
        total_pnl = 0.0
        win_rate = 0.0
        if isinstance(self.execution_engine, PaperTradingEngine):
            all_trades = self.execution_engine.get_trade_history()
            total_pnl = self.execution_engine.get_total_pnl()
            win_rate = self.execution_engine.get_win_rate()
        elif isinstance(self.execution_engine, OrderManager):
            all_trades = self.execution_engine.get_trade_history()
            # Calculate PnL and win rate from recorded live trades.
            sell_trades = [t for t in all_trades if t.side == "SELL"]
            if sell_trades:
                total_pnl = sum((t.price * t.size) - t.total_cost for t in sell_trades)
                wins = sum(1 for t in sell_trades if (t.price * t.size) > t.total_cost)
                win_rate = wins / len(sell_trades)

        # Filter trades to the current market for the dashboard display.
        # PnL and win_rate above remain cumulative (session-wide) by design.
        if self.current_market is not None:
            market_ids = {self.current_market.slug, self.current_market.question}
            trades = [t for t in all_trades if t.market_slug in market_ids]
        else:
            trades = all_trades
        # Use cached balance helper for live mode (handles API failures gracefully).
        if isinstance(self.execution_engine, PaperTradingEngine):
            balance = self.execution_engine.get_balance().usdc_balance
        elif isinstance(self.execution_engine, OrderManager):
            balance = self._get_current_balance()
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

        # Build structured analysis entries for the dashboard panel.
        # Each entry is (label, value, style) or None for a section break.
        analysis_entries: list[tuple[str, str, str] | None] = []

        # ── Strategy section ──
        if (
            self.indicator_engine is not None
            and self.indicator_engine.last_momentum_note
        ):
            analysis_entries.append(
                ("Momentum", self.indicator_engine.last_momentum_note, "cyan")
            )
        if self.last_decision is not None:
            action = self.last_decision.action
            a_style = (
                "bold green"
                if "UP" in action
                else "bold red"
                if "DOWN" in action
                else "yellow"
            )
            analysis_entries.append(("Action", action, a_style))
            analysis_entries.append(("Edge", f"{self.last_decision.edge:.4f}", "cyan"))
            score = sum(s.value for s in self.last_decision.signals)
            s_style = "green" if score > 0.1 else "red" if score < -0.1 else "yellow"
            analysis_entries.append(("Score", f"{score:+.2f}", s_style))
            analysis_entries.append(("Reason", self.last_decision.reason, "dim"))

        # ── Risk management section ──
        tsl = self.settings.trailing_stop_loss_pct
        tsw = self.settings.trailing_stop_win_pct
        has_risk_entries = (
            (tsl is not None or tsw is not None)
            or self.settings.hard_loss_limit_pct is not None
            or self.settings.hard_loss_limit_usd is not None
            or self.settings.risk_pct is not None
            or self.settings.min_balance is not None
            or self.settings.min_balance_pct is not None
        )
        if has_risk_entries and analysis_entries:
            analysis_entries.append(None)  # section break

        if tsl is not None or tsw is not None:
            if self.trailing_stop_triggered:
                analysis_entries.append(
                    (
                        "STOP FIRED",
                        self.trailing_stop_triggered,
                        "bold red",
                    )
                )
            elif self.peak_position_value > 0:
                parts = [f"Peak ${self.peak_position_value:.2f}"]
                if self.peak_position_profit > 0:
                    parts.append(f"Profit ${self.peak_position_profit:.2f}")
                if tsl is not None:
                    parts.append(f"SL {tsl:.1f}%")
                if tsw is not None:
                    parts.append(f"SW {tsw:.1f}%")
                analysis_entries.append(
                    ("Trailing", "  \u2502  ".join(parts), "magenta")
                )
            else:
                stops = []
                if tsl is not None:
                    stops.append(f"loss {tsl:.1f}%")
                if tsw is not None:
                    stops.append(f"win {tsw:.1f}%")
                analysis_entries.append(
                    ("Trailing", f"{', '.join(stops)} (waiting)", "dim")
                )

        hl_pct = self.settings.hard_loss_limit_pct
        hl_usd = self.settings.hard_loss_limit_usd
        if hl_pct is not None or hl_usd is not None:
            if self._hard_loss_triggered:
                analysis_entries.append(
                    ("HARD LOSS", self._hard_loss_triggered, "bold red")
                )
            else:
                parts_hl: list[str] = []
                if hl_pct is not None:
                    threshold_usd = self._starting_balance * hl_pct / 100.0
                    parts_hl.append(f"{hl_pct:.1f}% (${threshold_usd:.2f})")
                if hl_usd is not None:
                    parts_hl.append(f"${hl_usd:.2f}")
                total_pnl_now = 0.0
                if isinstance(self.execution_engine, PaperTradingEngine):
                    total_pnl_now = self.execution_engine.get_total_pnl()
                val = f"{' / '.join(parts_hl)}  \u2502  PnL ${total_pnl_now:+.2f}"
                analysis_entries.append(("Hard Loss", val, "red"))

        if self.settings.risk_pct is not None:
            cur_bal = self._get_current_balance()
            risk_amt = cur_bal * self.settings.risk_pct / 100.0 if cur_bal > 0 else 0.0
            analysis_entries.append(
                (
                    "Risk Rule",
                    f"{self.settings.risk_pct:.1f}% \u2192 ${risk_amt:,.2f}/trade",
                    "yellow",
                )
            )

        if (
            self.settings.min_balance is not None
            or self.settings.min_balance_pct is not None
        ):
            cur_bal = self._get_current_balance()
            eff_floor = self._get_effective_min_balance()
            floor_val = eff_floor if eff_floor is not None else 0.0
            headroom = cur_bal - floor_val
            parts_mb: list[str] = []
            if self.settings.min_balance is not None:
                parts_mb.append(f"${self.settings.min_balance:,.2f}")
            if self.settings.min_balance_pct is not None:
                pct_floor = (
                    self._peak_balance * self.settings.min_balance_pct / 100.0
                    if self._peak_balance > 0
                    else 0.0
                )
                parts_mb.append(
                    f"{self.settings.min_balance_pct:.0f}%=${format_usd(pct_floor)}"
                )
            h_style = "green" if headroom > 50 else "yellow" if headroom > 10 else "red"
            analysis_entries.append(
                (
                    "Min Bal",
                    f"{' / '.join(parts_mb)}  \u2502  Room ${headroom:,.2f}",
                    h_style,
                )
            )

        return {
            "vol_regime": self._vol_context.regime.value
            if self._vol_context
            else "NORMAL",
            "realized_vol": self._vol_context.realized_vol_60s
            if self._vol_context
            else 0.0,
            "market_name": market_name,
            "market_end_time": market_end_time,
            "market_start_time": market_start_time,
            "market_status": market_status,
            "btc_price": btc_price,
            "entry_price": self.current_market_entry_price,
            "price_change_5min": price_change_5min,
            "up_price": up_price,
            "down_price": down_price,
            "signals": signals,
            "positions": positions,
            "closed_positions": closed_positions,
            "trades": trades,
            "total_pnl": total_pnl,
            "win_rate": win_rate,
            "trades_today": len(all_trades),
            "balance": balance,
            "analysis_entries": analysis_entries,
            "log_entries": self.console.get_recent_logs(30),
            # Feed objects for 4fps real-time reads in DynamicStatusLine
            "polymarket_feed": self.polymarket_feed,
            "crypto_feed": self.crypto_feed,
            "binance_feed": self.feed,
            # Strategy + orderbook state for 4fps live signal recomputation
            "strategy": self.strategy,
            "last_orderbook_metrics": self.last_orderbook_metrics,
            "config": {
                "paper_mode": self.settings.paper_mode,
                "trade_amount": self.settings.trade_amount,
                "min_edge": self.settings.min_edge,
                "max_position_per_market": self.settings.max_position_per_market,
                "trailing_stop_loss_pct": self.settings.trailing_stop_loss_pct,
                "trailing_stop_win_pct": self.settings.trailing_stop_win_pct,
                "poll_interval": self.settings.poll_interval,
                "hard_loss_limit_pct": self.settings.hard_loss_limit_pct,
                "hard_loss_limit_usd": self.settings.hard_loss_limit_usd,
                "risk_pct": self.settings.risk_pct,
                "min_balance": self.settings.min_balance,
                "min_balance_pct": self.settings.min_balance_pct,
                "peak_balance": self._peak_balance,
                "per_position_stop_loss_pct": self.settings.per_position_stop_loss_pct,
                "hold_exit_loss_pct": self.settings.hold_exit_loss_pct,
                "hold_exit_time_threshold": self.settings.hold_exit_time_threshold,
                "take_profit_pct": self.settings.take_profit_pct,
                "take_profit_pct_final": self.settings.take_profit_pct_final,
                "take_profit_partial_pct": self.settings.take_profit_partial_pct,
                "take_profit_price_ceiling": self.settings.take_profit_price_ceiling,
                "trailing_take_profit_pct": self.settings.trailing_take_profit_pct,
                "tp_cooldown_seconds": self.settings.tp_cooldown_seconds,
                "profit_reinvest_pct": self.settings.profit_reinvest_pct,
                "max_order_failures": self.settings.max_order_failures,
            },
            "command_input": self.command_input,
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

    # ------------------------------------------------------------------
    # Hard loss limit logic
    # ------------------------------------------------------------------

    def _check_hard_loss_limit(self) -> None:
        """Check if cumulative losses have breached the hard loss limit.

        Compares total realized PnL (paper) or balance drawdown (live)
        against the configured threshold.  If breached, logs a clear
        message and signals the bot to shut down gracefully.
        """
        hl_pct = self.settings.hard_loss_limit_pct
        hl_usd = self.settings.hard_loss_limit_usd
        if hl_pct is None and hl_usd is None:
            return  # feature disabled

        # Determine current loss amount.
        loss_amount = 0.0
        if isinstance(self.execution_engine, PaperTradingEngine):
            total_pnl = self.execution_engine.get_total_pnl()
            if total_pnl < 0:
                loss_amount = abs(total_pnl)
        elif isinstance(self.execution_engine, OrderManager):
            current_balance = self._get_current_balance()
            if current_balance <= 0:
                return  # can't check right now, skip
            if self._starting_balance > 0 and current_balance < self._starting_balance:
                loss_amount = self._starting_balance - current_balance

        if loss_amount <= 0:
            return

        # Check percentage threshold.
        if hl_pct is not None and self._starting_balance > 0:
            threshold_usd = self._starting_balance * hl_pct / 100.0
            if loss_amount >= threshold_usd:
                self._hard_loss_triggered = (
                    f"Lost ${loss_amount:.2f} ({loss_amount / self._starting_balance * 100:.1f}% "
                    f"of ${self._starting_balance:.2f} starting capital) — "
                    f"limit was {hl_pct:.1f}% (${threshold_usd:.2f})"
                )
                self._initiate_hard_loss_shutdown()
                return

        # Check flat USD threshold.
        if hl_usd is not None:
            if loss_amount >= hl_usd:
                self._hard_loss_triggered = (
                    f"Lost ${loss_amount:.2f} — limit was ${hl_usd:.2f}"
                )
                self._initiate_hard_loss_shutdown()
                return

    def _initiate_hard_loss_shutdown(self) -> None:
        """Log the hard loss event and trigger graceful shutdown."""
        self.console.error(f"HARD LOSS LIMIT REACHED — {self._hard_loss_triggered}")
        self.console.warning("Bot is shutting down to protect remaining capital.")
        self._shutdown_event.set()

    # ------------------------------------------------------------------
    # Dynamic risk sizing & minimum balance helpers
    # ------------------------------------------------------------------

    def _get_current_balance(self) -> float:
        """Return the current account balance (paper or live).

        Caches the last successful balance so transient API failures
        don't return $0.00 and trigger false min-balance shutdowns.
        Results are cached for up to 5 seconds to reduce API pressure.
        """
        _BALANCE_CACHE_TTL = 5.0  # seconds

        if isinstance(self.execution_engine, PaperTradingEngine):
            balance = self.execution_engine.get_balance().usdc_balance
            self._last_known_balance = balance
            self._balance_cache_time = time.monotonic()
            return balance
        if isinstance(self.execution_engine, OrderManager):
            # Return cached value if still fresh
            now = time.monotonic()
            if (
                self._last_known_balance > 0
                and (now - self._balance_cache_time) < _BALANCE_CACHE_TTL
            ):
                return self._last_known_balance
            try:
                balance = self.execution_engine.get_balance().usdc_balance
                self._last_known_balance = balance
                self._balance_cache_time = now
                return balance
            except Exception:
                if self._last_known_balance > 0:
                    self.console.warning(
                        f"Balance API failed, using last known: "
                        f"${self._last_known_balance:,.2f}"
                    )
                    return self._last_known_balance
                return 0.0
        return 0.0

    def _get_effective_min_balance(self) -> float | None:
        """Compute the effective min-balance floor.

        Takes the *higher* of:
          - flat USD floor (--min-balance)
          - percentage of peak balance (--min-balance-pct)

        Returns None when neither is configured.
        """
        flat = self.settings.min_balance
        pct = self.settings.min_balance_pct
        if flat is None and pct is None:
            return None
        candidates: list[float] = []
        if flat is not None:
            candidates.append(flat)
        if pct is not None and self._peak_balance > 0:
            candidates.append(self._peak_balance * pct / 100.0)
        return max(candidates) if candidates else None

    def _balance_above_floor(self) -> bool:
        """Return True if balance is above the minimum balance floor.

        Updates the peak-balance high-water mark, then checks the
        effective floor.  If balance is at or below the floor, triggers
        shutdown and returns False.
        """
        floor = self._get_effective_min_balance()
        if floor is None:
            return True
        balance = self._get_current_balance()
        # Ratchet up the high-water mark.
        if balance > self._peak_balance:
            self._peak_balance = balance
        if balance <= floor:
            self._initiate_min_balance_shutdown(balance, floor)
            return False
        return True

    def _check_min_balance(self) -> None:
        """Check if balance has fallen to or below the minimum floor.

        Called after market resolutions and trailing stop sells.
        If breached, triggers graceful shutdown.
        """
        self._balance_above_floor()

    def _initiate_min_balance_shutdown(self, balance: float, floor: float) -> None:
        """Log the min-balance breach and trigger graceful shutdown."""
        self.console.error(
            f"MINIMUM BALANCE REACHED \u2014 Balance {format_usd(balance)} "
            f"is at or below the {format_usd(floor)} floor"
        )
        if self.settings.min_balance_pct is not None:
            self.console.error(
                f"  (peak balance was {format_usd(self._peak_balance)}, "
                f"{self.settings.min_balance_pct:.1f}% = {format_usd(floor)})"
            )
        self.console.warning("Bot is shutting down to preserve remaining capital.")
        self._shutdown_event.set()
