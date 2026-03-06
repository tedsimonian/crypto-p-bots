"""BTC 5-minute bot dashboard with Rich-based terminal UI.

The layout is constrained to the terminal height so the user never
needs to scroll.  Logs are tailed — only the newest entries that fit
are shown.

Layout (every section has a fixed or ratio size — nothing shifts):

    ┌──────────────────── Status ─────────────────────────┐  size 6
    │ ⏱ countdown │ STATUS │ BTC $price │ UP $x │ DN $y  │
    │ Market question                                      │
    │ signals …                                            │
    │ PnL │ Win Rate │ Trades │ Balance                    │
    ├────────────────┬─────────────────────────────────────┤
    │ Positions      │ Trades                              │  size 14
    ├────────────────┴─────────────────────────────────────┤
    │ Logs (tailed activity feed)                          │  ratio 1 (¾ remaining)
    ├────────────────┬─────────────────────────────────────┤
    │ Configuration  │ Analysis                            │  size 12 + ¼ logs
    └────────────────┴─────────────────────────────────────┘
    │ > command input                                      │  size 1
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from rich.console import Console, ConsoleOptions, RenderableType, RenderResult
from rich.layout import Layout
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from crypto_bots.core.console import BotConsole, format_usd


# -----------------------------------------------------------------------
# Dynamic renderable — countdown ticks at 4 fps via Rich Live, everything
# else updates when the bot loop pushes a new state snapshot.
# -----------------------------------------------------------------------


class DynamicStatusLine:
    """Full-width status bar rendered on every Rich Live frame."""

    def __init__(self, state: Dict[str, Any]) -> None:
        self._s = state

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        s = self._s
        text = Text()

        # ── Compute live data first (needed for both display and outcome) ──
        now = datetime.now(timezone.utc)
        end = s.get("market_end_time")
        start = s.get("market_start_time")

        # BTC price — read from live feed at 4fps, fall back to snapshot
        crypto_feed = s.get("crypto_feed")
        binance_feed = s.get("binance_feed")
        btc = 0.0
        if crypto_feed is not None and getattr(crypto_feed, "has_data", False):
            btc = crypto_feed.get_current_price()
        if btc == 0.0 and binance_feed is not None:
            btc = binance_feed.get_current_price()
        if btc == 0.0:
            btc = s.get("btc_price", 0.0)

        pc = 0.0
        if crypto_feed is not None and getattr(crypto_feed, "has_data", False):
            pc = crypto_feed.get_price_change_pct(300.0)
        if pc == 0.0:
            pc = s.get("price_change_5min", 0.0)

        # UP / DOWN prices — prefer live WS feed, fall back to REST snapshot
        poly_feed = s.get("polymarket_feed")
        up_p = 0.0
        dn_p = 0.0
        ws_fresh = (
            poly_feed is not None
            and hasattr(poly_feed, "price_data_age")
            and poly_feed.price_data_age() < 15.0
        )
        if ws_fresh and poly_feed is not None:
            up_p = poly_feed.get_up_price()
            dn_p = poly_feed.get_down_price()
        if up_p == 0.0:
            up_p = s.get("up_price", 0.0)
        if dn_p == 0.0:
            dn_p = s.get("down_price", 0.0)

        # ── Row 1: countdown │ status/outcome │ BTC │ UP/DN │ Beat ──
        # Timer label computation
        is_closed = False
        if end is not None:
            if start is not None and now < start:
                secs = max(0, int((start - now).total_seconds()))
                label = f"Opens in {self._fmt(secs)}"
                t_style = "bold cyan"
            else:
                secs = max(0, int((end - now).total_seconds()))
                if secs == 0:
                    label, t_style = "CLOSED", "bold red"
                    is_closed = True
                elif secs <= 15:
                    label, t_style = self._fmt(secs), "bold red"
                elif secs <= 60:
                    label, t_style = self._fmt(secs), "bold yellow"
                else:
                    label, t_style = self._fmt(secs), "bold green"
        else:
            label, t_style = "Waiting", "dim"

        sep = "  \u2502  "
        # Timer — pad to consistent 14-char width to prevent UI shifting
        text.append(f"\u23f1  {label:<14s}", style=t_style)
        text.append(sep, style="dim")

        # Status / Outcome — when closed, show outcome instead of duplicate
        if is_closed:
            entry = s.get("entry_price")
            if entry is not None and btc > 0:
                outcome = "UP" if btc >= entry else "DOWN"
                arrow = "\u2191" if outcome == "UP" else "\u2193"
                o_style = "bold green" if outcome == "UP" else "bold red"
                text.append(f"{arrow} {outcome:<6s}", style=o_style)
            else:
                text.append(f"{'CLOSED':<8s}", style="bold red")
        else:
            ms = s.get("market_status", "UNKNOWN")
            text.append(f"{ms:<8s}", style="bold green" if ms == "ACTIVE" else "bold red")

        # BTC price with consistent right-aligned formatting
        text.append(sep, style="dim")
        if pc > 0:
            trend, pc_style = "\u2191", "green"
        elif pc < 0:
            trend, pc_style = "\u2193", "red"
        else:
            trend, pc_style = "\u2192", "cyan"
        text.append(f"BTC ${btc:>10,.2f} ", style="bold white")
        text.append(f"{trend} {pc:+.2f}%", style=pc_style)

        # UP/DN prices (already fixed-width at $X.XX)
        text.append(sep, style="dim")
        text.append(f"UP ${up_p:.2f}", style="green")
        text.append("  ", style="dim")
        text.append(f"DN ${dn_p:.2f}", style="red")

        # Entry (beat) price with consistent formatting
        entry = s.get("entry_price")
        if entry is not None:
            text.append(sep, style="dim")
            text.append(f"Beat ${entry:>10,.2f}", style="bold magenta")

        # ── Row 2: market question (with breathing room) ──
        text.append("\n")
        text.append("\n")
        text.append(s.get("market_name", "N/A"), style="bold bright_white")
        text.append("\n")
        # ── Row 3: signals ──
        text.append("\n")
        signals = self._live_signals(now)
        if signals:
            _SIGNAL_LABELS = {
                "token_value": "Price",
                "orderbook_imbalance": "Book",
                "momentum_confirm": "Trend",
                "market_odds_edge": "Odds",
                "ml_prediction": "ML",
            }
            for i, sig in enumerate(signals):
                if i > 0:
                    text.append(sep, style="dim")
                raw_name = sig.get("name", "?")
                label = _SIGNAL_LABELS.get(raw_name, raw_name)
                val = sig.get("value", 0.0)
                conf = sig.get("confidence", 0.0)
                v_style = "green" if val > 0.1 else "red" if val < -0.1 else "yellow"
                if raw_name == "ml_prediction":
                    v_style = "bold magenta"
                c_style = "green" if conf >= 0.6 else "yellow" if conf >= 0.3 else "red"
                # Fixed-width: 5-char label + 6-char value + 6-char confidence = 17 per signal
                text.append(f"{label:<5s} ", style="dim")
                text.append(f"{val:+.2f}", style=v_style)
                text.append(f" ({conf:>3.0%})", style=c_style)
            
            if s.get("is_anomaly"):
                text.append(" [bold red](ANOMALY)[/]", style="bold red")
        else:
            text.append("Signals: waiting for data\u2026", style="dim")

        # ── Row 4: summary ──
        text.append("\n")
        pnl = s.get("total_pnl", 0.0)
        pnl_style = "green" if pnl >= 0 else "red"
        text.append(f"PnL: {format_usd(pnl)}", style=pnl_style)
        text.append(sep, style="dim")
        text.append(f"Win: {s.get('win_rate', 0.0):.1%}", style="cyan")
        text.append(sep, style="dim")
        text.append(f"Trades: {s.get('trades_today', 0)}", style="cyan")
        text.append(sep, style="dim")
        text.append(f"Balance: {format_usd(s.get('balance', 0.0))}", style="cyan")

        yield from text.__rich_console__(console, options)

    @staticmethod
    def _fmt(seconds: int) -> str:
        if seconds <= 0:
            return "0s"
        m, sec = divmod(seconds, 60)
        return f"{sec}s left" if m == 0 else f"{m}m {sec:02d}s left"

    def _live_signals(self, now: datetime) -> list[Dict[str, Any]]:
        """Recompute signal values from live feed data at 4fps render time.

        Falls back to the snapshot from the last bot tick when the strategy
        object or BTC price data is unavailable.
        """
        s = self._s
        strategy = s.get("strategy")
        snapshot_signals: list[Dict[str, Any]] = s.get("signals", [])

        # Only compute live signals when the bot is actively computing them.
        # Before the first tick, snapshot_signals is empty → show "waiting".
        if strategy is None or not snapshot_signals:
            return snapshot_signals

        # Build indicators from live BTC data
        crypto_feed = s.get("crypto_feed")
        binance_feed = s.get("binance_feed")
        btc = 0.0
        if crypto_feed is not None and getattr(crypto_feed, "has_data", False):
            btc = crypto_feed.get_current_price()
        if btc == 0.0 and binance_feed is not None:
            btc = binance_feed.get_current_price()
        if btc <= 0:
            return snapshot_signals

        indicators: Dict[str, float] = {
            "rsi_14": 50.0,
            "ema_9": 0.0,
            "ema_21": 0.0,
            "roc_5": 0.0,
            "close": btc,
        }

        entry_price = s.get("entry_price")
        if entry_price and entry_price > 0:
            pct_from_beat = ((btc - entry_price) / entry_price) * 100.0
            indicators["rsi_14"] = max(0.0, min(100.0, 50.0 + pct_from_beat * 150.0))

        if crypto_feed is not None and getattr(crypto_feed, "has_data", False):
            short_avg = crypto_feed.get_price_average(30.0)
            long_avg = crypto_feed.get_price_average(120.0)
            if short_avg > 0:
                indicators["ema_9"] = short_avg
            if long_avg > 0:
                indicators["ema_21"] = long_avg
            indicators["roc_5"] = crypto_feed.get_price_change_pct(60.0)

        # Market odds from live WebSocket feed
        poly_feed = s.get("polymarket_feed")
        ws_fresh = (
            poly_feed is not None
            and hasattr(poly_feed, "price_data_age")
            and poly_feed.price_data_age() < 15.0
        )
        if ws_fresh and poly_feed is not None:
            up_p = poly_feed.get_up_price()
        else:
            up_p = s.get("up_price", 0.5)
        if up_p <= 0:
            up_p = 0.5
        market_odds = {
            "up_probability": up_p,
            "down_probability": 1.0 - up_p,
        }

        # Time remaining from market end time
        end = s.get("market_end_time")
        if end is not None:
            time_remaining = max(0, int((end - now).total_seconds()))
        else:
            time_remaining = 300

        # Orderbook metrics from last tick (best available between ticks)
        orderbook_metrics = s.get("last_orderbook_metrics", {
            "imbalance": 0.5,
            "spread": 0.0,
            "midpoint": 0.5,
            "bid_depth": 0.0,
            "ask_depth": 0.0,
            "pressure_ratio": 1.0,
        })

        try:
            decision = strategy.evaluate(
                indicators=indicators,
                orderbook_metrics=orderbook_metrics,
                market_odds=market_odds,
                time_remaining_seconds=time_remaining,
                ml_signal=s.get("last_ml_prediction", 0.0),
                is_anomaly=s.get("is_anomaly", False),
                anomaly_penalty=s.get("config", {}).get("ml_anomaly_penalty", 0.0),
            )
            return [
                {"name": sig.name, "value": sig.value, "confidence": sig.confidence}
                for sig in decision.signals
            ]
        except Exception:
            return snapshot_signals

class DynamicCommandInput:
    """Command input bar rendered on every Rich Live frame.

    Reads the keystroke buffer directly from the ``CommandInput`` object
    at render time (4 fps) so typed characters appear instantly instead of
    waiting for the next bot-loop tick.
    """

    def __init__(self, command_input: Any) -> None:
        self._command_input = command_input

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        buf = ""
        if self._command_input is not None:
            buf = self._command_input.get_buffer()

        text = Text()
        text.append(" > ", style="bold cyan")
        if buf:
            text.append(buf, style="bold white")
        else:
            text.append("type a command (help for options)", style="dim")
        text.append("\u2588", style="bold white")  # block cursor

        yield from text.__rich_console__(console, options)


class DynamicPositionsTable:
    """Positions table that recomputes PnL at 4fps using live feed prices."""

    def __init__(self, state: Dict[str, Any]) -> None:
        self._s = state

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        open_positions = self._s.get("positions", [])
        closed_positions = self._s.get("closed_positions", [])

        # Get live UP/DN prices from WebSocket feed
        poly_feed = self._s.get("polymarket_feed")
        live_up = 0.0
        live_dn = 0.0
        if (
            poly_feed is not None
            and hasattr(poly_feed, "price_data_age")
            and poly_feed.price_data_age() < 15.0
        ):
            live_up = poly_feed.get_up_price()
            live_dn = poly_feed.get_down_price()
        if live_up == 0.0:
            live_up = self._s.get("up_price", 0.0)
        if live_dn == 0.0:
            live_dn = self._s.get("down_price", 0.0)

        tbl = Table(
            show_header=True, header_style="bold cyan", expand=True, padding=(0, 1)
        )
        tbl.add_column("#", style="dim", width=3)
        tbl.add_column("Dir", style="cyan", width=4)
        tbl.add_column("Status", width=6)
        tbl.add_column("Shares", justify="right")
        tbl.add_column("Cost", justify="right")
        tbl.add_column("PnL", justify="right")

        # Merge open + closed positions for display
        all_positions = [(pos, True) for pos in open_positions] + \
                        [(pos, False) for pos in closed_positions]

        if not all_positions:
            tbl.add_row("\u2014", "\u2014", "\u2014", "\u2014", "\u2014", "\u2014")
        else:
            for idx, (pos, is_open) in enumerate(all_positions, 1):
                d = pos.direction if pos.direction else "\u2014"
                dc = "green" if d == "UP" else "red" if d == "DOWN" else "white"
                status_text = Text("OPEN", style="bold green") if is_open else Text("CLOSED", style="dim red")
                if is_open:
                    # Use live price to compute real-time PnL
                    if d == "UP" and live_up > 0:
                        current_price = live_up
                    elif d == "DOWN" and live_dn > 0:
                        current_price = live_dn
                    else:
                        current_price = pos.current_price
                    pnl = (current_price - pos.entry_price) * pos.size
                else:
                    # Closed position: PnL already computed
                    pnl = pos.unrealized_pnl

                tbl.add_row(
                    str(idx),
                    Text(d, style=f"bold {dc}"),
                    status_text,
                    f"{pos.size:.1f}",
                    format_usd(pos.size * pos.entry_price),
                    Text(format_usd(pnl), style="green" if pnl >= 0 else "red"),
                )

        yield from tbl.__rich_console__(console, options)


# -----------------------------------------------------------------------
# Dashboard
# -----------------------------------------------------------------------


class BotDashboard:
    """Renders the full terminal dashboard for the BTC 5-min bot."""

    def __init__(self, console: BotConsole) -> None:
        self.console = console

    # ------------------------------------------------------------------ #
    # Top-level render
    # ------------------------------------------------------------------ #

    def render(self, state: Dict[str, Any]) -> RenderableType:
        # Constrain layout to terminal height so the user never has to scroll.
        term_height = self.console.console.height

        status_h = 8
        data_h = 14
        bottom_h = 28
        command_h = 1
        fixed = status_h + data_h + bottom_h + command_h  # 51

        # Transfer a quarter of the logs space to the config/analysis row.
        log_space = term_height - fixed
        transfer = max(0, log_space // 4)
        bottom_h += transfer
        # On very small terminals, shrink bottom_row and data_row so logs
        # still get at least a few lines.
        min_log_h = 5  # 3 content + 2 panel border
        if term_height < fixed + min_log_h:
            overshoot = fixed + min_log_h - term_height
            # Reduce bottom first (config/analysis are least urgent)
            reduce_bottom = min(overshoot, bottom_h - 4)
            bottom_h -= reduce_bottom
            overshoot -= reduce_bottom
            if overshoot > 0:
                reduce_data = min(overshoot, data_h - 4)
                data_h -= reduce_data

        root = Layout(name="root", size=term_height)
        root.split_column(
            Layout(name="status", size=status_h),
            Layout(name="data_row", size=data_h),
            Layout(name="logs"),  # ratio=1 fills remaining
            Layout(name="bottom_row", size=bottom_h),
            Layout(name="command", size=command_h),
        )

        # How many log lines fit in the remaining space (minus panel border)
        log_panel_h = term_height - status_h - data_h - bottom_h - command_h
        max_log_lines = max(1, log_panel_h - 2)

        # Status — dynamic countdown + BTC + Up/Down + signals + summary
        root["status"].update(
            Panel(
                DynamicStatusLine(state),
                title="[bold cyan]Status[/bold cyan]",
            )
        )

        # Positions | Trades — side by side, compact
        root["data_row"].split_row(
            Layout(name="positions"),
            Layout(name="trades"),
        )
        root["data_row"]["positions"].update(self._render_positions(state))
        root["data_row"]["trades"].update(self._render_trades(state))

        # Logs — tailed scrolling activity feed
        root["logs"].update(self._render_logs(state, max_lines=max_log_lines))

        # Config | Analysis — split view
        root["bottom_row"].split_row(
            Layout(name="config"),
            Layout(name="analysis"),
        )
        root["bottom_row"]["config"].update(self._render_config(state))
        root["bottom_row"]["analysis"].update(self._render_analysis(state))

        # Command input prompt
        root["command"].update(self._render_command_input(state))
        return root

    # ------------------------------------------------------------------ #
    # Positions (compact)
    # ------------------------------------------------------------------ #

    def _render_positions(self, state: Dict[str, Any]) -> Panel:
        return Panel(
            DynamicPositionsTable(state),
            title="[bold cyan]Positions[/bold cyan]",
        )

    # ------------------------------------------------------------------ #
    # Trades (compact — last 5)
    # ------------------------------------------------------------------ #

    def _render_trades(self, state: Dict[str, Any]) -> Panel:
        trades = state.get("trades", [])
        # Build direction -> position index mapping for Pos column
        open_positions = state.get("positions", [])
        closed_positions = state.get("closed_positions", [])
        all_positions = list(open_positions) + list(closed_positions)
        dir_to_pos: Dict[str, int] = {}
        for idx, pos in enumerate(all_positions, 1):
            d = getattr(pos, "direction", "")
            if d and d not in dir_to_pos:
                dir_to_pos[d] = idx

        tbl = Table(
            show_header=True, header_style="bold cyan", expand=True, padding=(0, 1)
        )
        tbl.add_column("Time", style="cyan", width=8)
        tbl.add_column("Side", width=4)
        tbl.add_column("Dir", width=4)
        tbl.add_column("Pos", style="dim", width=3)
        tbl.add_column("Shares", justify="right")
        tbl.add_column("Price", justify="right")
        tbl.add_column("Value", justify="right")

        if not trades:
            tbl.add_row("\u2014", "\u2014", "\u2014", "\u2014", "\u2014", "\u2014", "\u2014")
        else:
            for trade in reversed(trades[-5:]):
                ts = (
                    trade.timestamp.strftime("%H:%M:%S")
                    if hasattr(trade, "timestamp")
                    else "N/A"
                )
                side = getattr(trade, "side", "\u2014")
                sc = "bold dodger_blue1" if side == "BUY" else "bold yellow" if side == "SELL" else "white"
                d = getattr(trade, "direction", "\u2014")
                dc = "green" if d == "UP" else "red" if d == "DOWN" else "white"
                total_value = getattr(trade, "total_cost", trade.size * trade.price)
                pos_ref = str(dir_to_pos.get(d, "\u2014"))
                tbl.add_row(
                    ts,
                    Text(side, style=sc),
                    Text(d, style=f"bold {dc}"),
                    pos_ref,
                    f"{trade.size:.1f}",
                    f"${trade.price:.4f}",
                    format_usd(total_value),
                )

        return Panel(tbl, title="[bold cyan]Trades[/bold cyan]")

    # ------------------------------------------------------------------ #
    # Logs (tailed activity feed)
    # ------------------------------------------------------------------ #

    def _render_logs(self, state: Dict[str, Any], max_lines: int = 10) -> Panel:
        log_entries: list[tuple[str, str, str]] = state.get("log_entries", [])

        # Tail: keep only the entries that fit so newest are always visible.
        if len(log_entries) > max_lines:
            log_entries = log_entries[-max_lines:]

        content = Text()
        if not log_entries:
            content.append("No activity yet\u2026", style="dim")
        else:
            for i, (ts, msg, style) in enumerate(log_entries):
                if i > 0:
                    content.append("\n")
                content.append(f"{ts} ", style="dim")
                content.append(msg, style=style)

        return Panel(content, title="[bold cyan]Logs[/bold cyan]")

    # ------------------------------------------------------------------ #
    # Configuration
    # ------------------------------------------------------------------ #

    def _render_config(self, state: Dict[str, Any]) -> Panel:
        cfg: Dict[str, Any] = state.get("config", {})

        tbl = Table(show_header=True, expand=True, box=None, padding=(0, 2))
        tbl.add_column("Flag", style="bold yellow", width=14, no_wrap=True)
        tbl.add_column("Value", width=18, no_wrap=True)
        tbl.add_column("Info", style="dim", ratio=1)

        def _val(v: Any, fmt: str = "", suffix: str = "") -> Text:
            """Format a config value as styled Text."""
            if v is None:
                return Text("OFF", style="dim")
            if fmt:
                return Text(f"{v:{fmt}}{suffix}")
            return Text(f"{v}{suffix}")

        def _pct(v: Any) -> Text:
            return _val(v, ".1f", "%") if v is not None else Text("OFF", style="dim")

        def _usd(v: Any) -> Text:
            if v is None:
                return Text("OFF", style="dim")
            return Text(format_usd(v))

        def _section(label: str) -> None:
            """Insert a blank row then a section header row."""
            tbl.add_row("", "", "")
            tbl.add_row(
                Text(f"\u2500 {label}", style="bold cyan"),
                "",
                "",
            )

        # \u2500\u2500 Mode \u2500\u2500
        mode = "PAPER" if cfg.get("paper_mode", True) else "LIVE"
        tbl.add_row(
            "",
            Text(mode, style="cyan" if mode == "PAPER" else "bold red"),
            "Simulated or real-money trading",
        )

        # \u2500\u2500 Sizing \u2500\u2500
        _section("Sizing")
        risk_pct = cfg.get("risk_pct")
        if risk_pct is not None:
            tbl.add_row("risk", Text(f"{risk_pct:.1f}%", style="bold yellow"), "% of balance risked per trade")
        tbl.add_row("amount", _usd(cfg.get("trade_amount")), "Fixed $ per trade (if no risk %)")
        tbl.add_row("edge", Text(f"{cfg.get('min_edge', 0):.0%}"), "Min edge needed to enter a trade")
        tbl.add_row("max-pos", _usd(cfg.get("max_position_per_market")), "Max $ exposure per market")
        tbl.add_row("reinvest", Text(f"{cfg.get('profit_reinvest_pct', 70):.0f}%"), "% of profits added to max pos")

        # \u2500\u2500 Protection \u2500\u2500
        _section("Protection")
        tbl.add_row("stop-loss", _pct(cfg.get("trailing_stop_loss_pct")), "Sell all if value drops X% from peak")
        tbl.add_row("stop-win", _pct(cfg.get("trailing_stop_win_pct")), "Sell if profit pulls back X% from peak")
        tbl.add_row("pp-stop", _pct(cfg.get("per_position_stop_loss_pct")), "Sell single position losing X%")

        hl_pct = cfg.get("hard_loss_limit_pct")
        hl_usd = cfg.get("hard_loss_limit_usd")
        if hl_pct is not None or hl_usd is not None:
            parts: List[str] = []
            if hl_pct is not None:
                parts.append(f"{hl_pct:.1f}%")
            if hl_usd is not None:
                parts.append(format_usd(hl_usd))
            tbl.add_row("hard-loss", Text(" / ".join(parts), style="red"), "Shut down after losing this much")
        else:
            tbl.add_row("hard-loss", Text("OFF", style="dim"), "Shut down after losing this much")

        min_bal = cfg.get("min_balance")
        min_bal_pct = cfg.get("min_balance_pct")
        if min_bal is not None or min_bal_pct is not None:
            parts_mb: List[str] = []
            if min_bal is not None:
                parts_mb.append(format_usd(min_bal))
            if min_bal_pct is not None:
                parts_mb.append(f"{min_bal_pct:.0f}%")
            tbl.add_row("min-balance", Text(" / ".join(parts_mb), style="red"), "Shut down if balance drops here")
        else:
            tbl.add_row("min-balance", Text("OFF", style="dim"), "Shut down if balance drops here")

        tbl.add_row("max-failures", Text(str(cfg.get("max_order_failures", 5))), "Skip market after N failed orders")

        # \u2500\u2500 Take Profit \u2500\u2500
        _section("Take Profit")
        tbl.add_row("tp", _pct(cfg.get("take_profit_pct")), "Sell when profit exceeds X%")
        tbl.add_row("tp-final", _pct(cfg.get("take_profit_pct_final")), "Level 2: sell remainder at X%")
        tbl.add_row("tp-partial", Text(f"{cfg.get('take_profit_partial_pct', 50):.0f}%"), "% of position sold at level 1")
        tbl.add_row("tp-ceiling", Text(f"{cfg.get('take_profit_price_ceiling', 0.85):.2f}"), "Force sell if token price hits this")
        tbl.add_row("trailing-tp", _pct(cfg.get("trailing_take_profit_pct")), "Trail peak profit, sell on X% pullback")
        tbl.add_row("tp-cooldown", Text(f"{cfg.get('tp_cooldown_seconds', 0):.0f}s"), "Wait before re-entering after TP")

        # \u2500\u2500 Other \u2500\u2500
        _section("Other")
        tbl.add_row("hold-exit-loss", Text(f"{cfg.get('hold_exit_loss_pct', 12):.1f}%"), "Exit HOLD positions losing X%")
        tbl.add_row("hold-exit-time", Text(f"{cfg.get('hold_exit_time_threshold', 120)}s"), "Exit HOLD with <Ns left + any loss")
        tbl.add_row("poll", Text(f"{cfg.get('poll_interval', 10):.1f}s"), "Seconds between market checks")

        # ── Machine Learning ─────────────────────────────────────────────
        _section("Machine Learning")
        ml_enabled = cfg.get("ml_enabled", True)
        ml_stats = state.get("ml_stats", {})
        
        status_text = Text("OFF", style="dim")
        if ml_enabled:
            is_warm = ml_stats.get("is_warm", False)
            if is_warm:
                status_text = Text(f"ACTIVE (Trained {ml_stats.get('trained_count', 0)})", style="bold green")
            else:
                progress = ml_stats.get("sample_count", 0)
                warmup = ml_stats.get("warmup_threshold", 200)
                pct = (progress / warmup * 100) if warmup > 0 else 0
                status_text = Text(f"WARMING UP ({pct:.0f}% - {progress}/{warmup})", style="bold yellow")
        
        tbl.add_row("ml-status", status_text, "Current model training status")
        if ml_enabled:
            penalty = cfg.get("ml_anomaly_penalty", 0.50)
            tbl.add_row("ml-weight", Text(f"{cfg.get('ml_weight', 0.20):.2f}"), "Blending factor for ML signals")
            tbl.add_row("ml-anomaly-pen", Text(f"{penalty:.0%}"), "Signal dampening during anomalies")
            tbl.add_row("ml-imb-gate", Text(f"({cfg.get('ml_imb_low', -6.0)}, {cfg.get('ml_imb_high', 6.0)})"), "Imbalance Z-score gate")
            tbl.add_row("ml-spr-gate", Text(f"({cfg.get('ml_spr_low', -20.0)}, {cfg.get('ml_spr_high', 5.0)})"), "Spread Z-score gate")
            tbl.add_row("ml-window", Text(str(cfg.get("ml_window_size", 500))), "Lookback for rolling retrain")
            data_src = cfg.get("ml_training_data_source", "single")
            src_style = "cyan" if data_src == "dual" else "dim"
            tbl.add_row("ml-data-source", Text(data_src.upper(), style=src_style), "Training data: single DB or dual (paper+live)")
            
            # Benchmarking metrics
            train_ms = ml_stats.get("train_duration_ms", 0)
            pred_ms = ml_stats.get("predict_latency_ms", 0)
            latency_style = "green" if pred_ms < 50 else "yellow" if pred_ms < 150 else "red"
            
            tbl.add_row("ml-train-sp", Text(f"{train_ms:.0f}ms", style="dim"), "Time taken for last retrain")
            tbl.add_row("ml-latency", Text(f"{pred_ms:.1f}ms", style=latency_style), "Speed of prediction on each tick")

            # Auto-Heal: Rolling Accuracy & Effective Weight
            accuracy = ml_stats.get("rolling_accuracy", 0.5)
            window_filled = ml_stats.get("rolling_window_filled", 0)
            acc_style = "green" if accuracy > 0.65 else "yellow" if accuracy >= 0.45 else "red"
            base_w = cfg.get("ml_weight", 0.20)
            # Compute effective weight from accuracy
            if window_filled < 5:
                eff_w = base_w
                heal_label = "WARMING"
            elif accuracy < 0.45:
                eff_w = 0.0
                heal_label = "SAFETY OFF"
            elif accuracy > 0.65:
                eff_w = min(base_w * 1.5, 1.0)
                heal_label = "BOOSTED"
            else:
                eff_w = base_w
                heal_label = "NORMAL"
            tbl.add_row("ml-accuracy", Text(f"{accuracy:.0%} ({window_filled}/20)", style=acc_style), "Rolling ML accuracy")
            tbl.add_row("ml-eff-weight", Text(f"{eff_w:.2f} ({heal_label})", style=acc_style), "Dynamic ML weight (auto-heal)")

        return Panel(tbl, title="[bold cyan]Config[/bold cyan]")

    # ------------------------------------------------------------------ #
    # Analysis (momentum + strategy verbose output)
    # ------------------------------------------------------------------ #

    def _render_analysis(self, state: Dict[str, Any]) -> Panel:
        entries: List[Any] = state.get("analysis_entries", [])

        if not entries:
            content = Text("Waiting for analysis data\u2026", style="dim")
            return Panel(
                content,
                title="[bold cyan]Analysis[/bold cyan]",
                subtitle="[dim]momentum \u2022 strategy \u2022 risk[/dim]",
            )

        tbl = Table(
            show_header=False,
            show_edge=False,
            box=None,
            padding=(0, 2),
            expand=True,
        )
        tbl.add_column("label", style="dim", width=12, no_wrap=True)
        tbl.add_column("value", ratio=1)

        for entry in entries:
            if entry is None:
                # Section separator — blank row + header
                tbl.add_row("", "")
                continue
            label, value, style = entry
            tbl.add_row(f"{label}:", f"[{style}]{value}[/{style}]")

        return Panel(
            tbl,
            title="[bold cyan]Analysis[/bold cyan]",
            subtitle="[dim]momentum \u2022 strategy \u2022 risk[/dim]",
        )

    # ------------------------------------------------------------------ #
    # Command input prompt
    # ------------------------------------------------------------------ #

    def _render_command_input(self, state: Dict[str, Any]) -> DynamicCommandInput:
        return DynamicCommandInput(state.get("command_input"))
