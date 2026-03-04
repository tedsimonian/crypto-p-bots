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
    │ Logs (tailed activity feed)                          │  ratio 1 (fills)
    ├────────────────┬─────────────────────────────────────┤
    │ Configuration  │ Analysis                            │  size 12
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

        # ── Row 1: countdown │ status │ BTC price │ UP/DOWN prices ──
        now = datetime.now(timezone.utc)
        end = s.get("market_end_time")
        start = s.get("market_start_time")

        if end is not None:
            if start is not None and now < start:
                secs = max(0, int((start - now).total_seconds()))
                label = f"Opens in {self._fmt(secs)}"
                t_style = "bold cyan"
            else:
                secs = max(0, int((end - now).total_seconds()))
                if secs == 0:
                    label, t_style = "CLOSED", "bold red"
                elif secs <= 15:
                    label, t_style = self._fmt(secs), "bold red"
                elif secs <= 60:
                    label, t_style = self._fmt(secs), "bold yellow"
                else:
                    label, t_style = self._fmt(secs), "bold green"
        else:
            label, t_style = "Waiting for market", "dim"

        text.append(f"\u23f1  {label}", style=t_style)

        sep = "  \u2502  "
        text.append(sep, style="dim")
        ms = s.get("market_status", "UNKNOWN")
        text.append(ms, style="bold green" if ms == "ACTIVE" else "bold red")

        # BTC price — read from live feed at 4fps, fall back to snapshot
        text.append(sep, style="dim")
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

        if pc > 0:
            trend, pc_style = "\u2191", "green"
        elif pc < 0:
            trend, pc_style = "\u2193", "red"
        else:
            trend, pc_style = "\u2192", "cyan"
        text.append(f"BTC ${btc:,.2f} ", style="bold white")
        text.append(f"{trend} {pc:+.2f}%", style=pc_style)

        # UP / DOWN prices — prefer live WS feed (4fps), fall back to
        # REST-derived snapshot values when WS data is stale (>15s old).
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
        text.append(sep, style="dim")
        text.append(f"UP ${up_p:.2f}", style="green")
        text.append("  ", style="dim")
        text.append(f"DN ${dn_p:.2f}", style="red")

        # Entry (beat) price
        entry = s.get("entry_price")
        if entry is not None:
            text.append(sep, style="dim")
            text.append(f"Beat ${entry:,.2f}", style="bold magenta")

        # ── Row 2: market question ──
        text.append("\n")
        text.append(s.get("market_name", "N/A"), style="cyan")

        # ── Row 3: signals ──
        text.append("\n")
        signals = self._live_signals(now)
        if signals:
            for i, sig in enumerate(signals):
                if i > 0:
                    text.append(sep, style="dim")
                name = sig.get("name", "?")
                val = sig.get("value", 0.0)
                conf = sig.get("confidence", 0.0)
                v_style = "green" if val > 0.1 else "red" if val < -0.1 else "yellow"
                c_style = "green" if conf >= 0.6 else "yellow" if conf >= 0.3 else "red"
                text.append(f"{name} ", style="dim")
                text.append(f"{val:+.2f}", style=v_style)
                text.append(f" ({conf:.0%})", style=c_style)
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
            indicators["rsi_14"] = max(0.0, min(100.0, 50.0 + pct_from_beat * 500.0))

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
                ml_signal=s.get("ml_status", {}).get("last_prediction", 0.0),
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
        positions = self._s.get("positions", [])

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
        tbl.add_column("Shares", justify="right")
        tbl.add_column("Cost", justify="right")
        tbl.add_column("PnL", justify="right")

        if not positions:
            tbl.add_row("\u2014", "\u2014", "\u2014", "\u2014", "\u2014")
        else:
            for idx, pos in enumerate(positions, 1):
                d = pos.direction if pos.direction else "\u2014"
                dc = "green" if d == "UP" else "red" if d == "DOWN" else "white"
                # Use live price to compute real-time PnL
                if d == "UP" and live_up > 0:
                    current_price = live_up
                elif d == "DOWN" and live_dn > 0:
                    current_price = live_dn
                else:
                    current_price = pos.current_price
                pnl = (current_price - pos.entry_price) * pos.size

                tbl.add_row(
                    str(idx),
                    Text(d, style=f"bold {dc}"),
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

        status_h = 6
        data_h = 14
        bottom_h = 12
        command_h = 1
        fixed = status_h + data_h + bottom_h + command_h  # 33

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

        tbl = Table(
            show_header=True, header_style="bold cyan", expand=True, padding=(0, 1)
        )
        tbl.add_column("Time", style="cyan", width=8)
        tbl.add_column("Dir", width=4)
        tbl.add_column("Shares", justify="right")
        tbl.add_column("Price", justify="right")
        tbl.add_column("Value", justify="right")

        if not trades:
            tbl.add_row("\u2014", "\u2014", "\u2014", "\u2014", "\u2014")
        else:
            for trade in reversed(trades[-5:]):
                ts = (
                    trade.timestamp.strftime("%H:%M:%S")
                    if hasattr(trade, "timestamp")
                    else "N/A"
                )
                d = getattr(trade, "direction", "\u2014")
                dc = "green" if d == "UP" else "red" if d == "DOWN" else "white"
                total_value = getattr(trade, "total_cost", trade.size * trade.price)
                tbl.add_row(
                    ts,
                    Text(d, style=f"bold {dc}"),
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

        tbl = Table(show_header=False, expand=True, box=None, padding=(0, 1))
        tbl.add_column("Key", style="dim", width=10)
        tbl.add_column("Value")

        mode = "PAPER" if cfg.get("paper_mode", True) else "LIVE"
        tbl.add_row("Mode", Text(mode, style="cyan" if mode == "PAPER" else "bold red"))
        risk_pct = cfg.get("risk_pct")
        if risk_pct is not None:
            tbl.add_row("Amount", Text(f"{risk_pct:.1f}% of balance", style="bold yellow"))
        else:
            tbl.add_row("Amount", format_usd(cfg.get("trade_amount", 0)))
        tbl.add_row("Min Edge", f"{cfg.get('min_edge', 0):.2%}")
        tbl.add_row("Max Pos", format_usd(cfg.get("max_position_per_market", 0)))

        tsl = cfg.get("trailing_stop_loss_pct")
        tbl.add_row(
            "Stop Loss",
            Text(f"{tsl:.1f}%", style="magenta") if tsl else Text("OFF", style="dim"),
        )
        tsw = cfg.get("trailing_stop_win_pct")
        tbl.add_row(
            "Stop Win",
            Text(f"{tsw:.1f}%", style="magenta") if tsw else Text("OFF", style="dim"),
        )
        tbl.add_row("Poll", f"{cfg.get('poll_interval', 0):.1f}s")

        # Hard loss limit
        hl_pct = cfg.get("hard_loss_limit_pct")
        hl_usd = cfg.get("hard_loss_limit_usd")
        if hl_pct is not None or hl_usd is not None:
            parts: list[str] = []
            if hl_pct is not None:
                parts.append(f"{hl_pct:.1f}%")
            if hl_usd is not None:
                parts.append(format_usd(hl_usd))
            tbl.add_row(
                "Hard Loss",
                Text(" / ".join(parts), style="bold red"),
            )
        else:
            tbl.add_row("Hard Loss", Text("OFF", style="dim"))

        # Risk rule + min balance
        risk = cfg.get("risk_pct")
        if risk is not None:
            tbl.add_row(
                "Risk Rule",
                Text(f"{risk:.1f}%/trade", style="bold yellow"),
            )
        min_bal = cfg.get("min_balance")
        min_bal_pct = cfg.get("min_balance_pct")
        peak_bal = cfg.get("peak_balance", 0.0)
        if min_bal is not None or min_bal_pct is not None:
            parts_mb: list[str] = []
            if min_bal is not None:
                parts_mb.append(format_usd(min_bal))
            if min_bal_pct is not None:
                pct_floor = peak_bal * min_bal_pct / 100.0 if peak_bal > 0 else 0.0
                parts_mb.append(f"{min_bal_pct:.0f}%={format_usd(pct_floor)}")
            tbl.add_row(
                "Min Bal",
                Text(" / ".join(parts_mb), style="bold red"),
            )
        else:
            tbl.add_row("Min Bal", Text("OFF", style="dim"))

        return Panel(tbl, title="[bold cyan]Config[/bold cyan]")

    # ------------------------------------------------------------------ #
    # Analysis (momentum + strategy verbose output)
    # ------------------------------------------------------------------ #

    def _render_analysis(self, state: Dict[str, Any]) -> Panel:
        analysis_log: List[str] = state.get("analysis_log", [])
        ml = state.get("ml_status", {})

        content = Text()
        
        # ML Status Line
        if ml:
            is_warm = ml.get("is_warm", False)
            trained = ml.get("trained_count", 0)
            threshold = ml.get("warmup_threshold", 200)
            last_pred = ml.get("last_prediction", 0.0)
            total_resolved = ml.get("total_markets", 0)
            
            if ml.get("is_anomaly", False):
                ml_text = "ML STATUS: [ANOMALY DETECTED] \u26a0\ufe0f (Signal Suppressed)"
                ml_style = "bold red"
            elif is_warm:
                ml_text = f"ML ACTIVE: score {last_pred:+.2f} | trained on {trained} markets"
                ml_style = "bold green"
            else:
                ml_text = f"ML WARMING UP: {total_resolved}/{threshold} markets collected"
                ml_style = "bold yellow"
            
            content.append(ml_text + "\n", style=ml_style)
            content.append("\u2500" * (len(ml_text)) + "\n", style="dim")

        if not analysis_log:
            content.append("Waiting for analysis data\u2026", style="dim")
        else:
            for i, line in enumerate(analysis_log):
                if i > 0:
                    content.append("\n")

                lower = line.lower()
                if "stop fired" in lower:
                    style = "bold red"
                elif any(kw in lower for kw in ("upward", "buying", "buy_up")):
                    style = "green"
                elif any(kw in lower for kw in ("downward", "selling", "buy_down")):
                    style = "red"
                elif "hold" in lower or "neutral" in lower or "balanced" in lower:
                    style = "yellow"
                elif "trailing" in lower:
                    style = "magenta"
                else:
                    style = "cyan"

                content.append(line, style=style)

        return Panel(
            content,
            title="[bold cyan]Analysis[/bold cyan]",
            subtitle="[dim]momentum \u2022 orderbook \u2022 odds \u2022 decision[/dim]",
        )

    # ------------------------------------------------------------------ #
    # Command input prompt
    # ------------------------------------------------------------------ #

    def _render_command_input(self, state: Dict[str, Any]) -> DynamicCommandInput:
        return DynamicCommandInput(state.get("command_input"))
