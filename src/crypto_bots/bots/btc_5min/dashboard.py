"""BTC 5-minute bot dashboard with Rich-based terminal UI."""

from typing import Dict, Any, List

from rich.console import RenderableType
from rich.layout import Layout
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from crypto_bots.core.console import BotConsole, format_usd


class BotDashboard:
    """Renders a Rich-based terminal dashboard for the BTC 5-min bot."""

    def __init__(self, console: BotConsole):
        self.console = console

    def render(self, state: Dict[str, Any]) -> RenderableType:
        """Render the complete dashboard from bot state."""
        layout = Layout(name="root")
        layout.split_column(
            Layout(name="header", size=3),
            Layout(name="main"),
            Layout(name="footer", size=3),
        )

        layout["header"].update(self._render_market_panel(state))

        layout["main"].split_row(
            Layout(name="left"),
            Layout(name="right"),
        )

        layout["left"].split_column(
            Layout(name="price", size=3),
            Layout(name="signals", size=6),
            Layout(name="positions"),
        )

        layout["left"]["price"].update(self._render_price_panel(state))
        layout["left"]["signals"].update(self._render_signal_panel(state))
        layout["left"]["positions"].update(self._render_position_table(state))
        layout["right"].update(self._render_trade_log(state))
        layout["footer"].update(self._render_summary_bar(state))

        return layout

    def _render_market_panel(self, state: Dict[str, Any]) -> Panel:
        market_name = state.get("market_name", "N/A")
        time_remaining = self._format_time_remaining(
            state.get("time_remaining_seconds", 0)
        )
        market_status = state.get("market_status", "UNKNOWN")
        status_color = "green" if market_status == "ACTIVE" else "red"

        content = Text()
        content.append(f"Market: {market_name}  |  ", style="cyan")
        content.append(f"Time: {time_remaining}  |  ", style="cyan")
        content.append(f"Status: {market_status}", style=status_color)

        return Panel(content, title="[bold cyan]Market[/bold cyan]", expand=False)

    def _render_price_panel(self, state: Dict[str, Any]) -> Panel:
        btc_price = state.get("btc_price", 0.0)
        price_change = state.get("price_change_5min", 0.0)

        if price_change > 0:
            trend, color = "↑", "green"
        elif price_change < 0:
            trend, color = "↓", "red"
        else:
            trend, color = "→", "cyan"

        content = Text()
        content.append(f"${btc_price:,.2f}  ", style="bold white")
        content.append(f"{trend} {price_change:+.2f}%", style=color)

        return Panel(content, title="[bold cyan]BTC Price[/bold cyan]", expand=False)

    def _render_signal_panel(self, state: Dict[str, Any]) -> Panel:
        signals = state.get("signals", [])

        if not signals:
            return Panel(
                Text("No signals", style="dim"),
                title="[bold cyan]Signals[/bold cyan]",
            )

        content = Text()
        for i, signal in enumerate(signals):
            if i > 0:
                content.append("\n")

            name = signal.get("name", "Unknown")
            value = signal.get("value", 0.0)
            confidence = signal.get("confidence", 0.0)

            if confidence >= 0.8:
                conf_color = "bold green"
            elif confidence >= 0.6:
                conf_color = "green"
            elif confidence >= 0.4:
                conf_color = "yellow"
            else:
                conf_color = "red"

            content.append(f"{name}: ", style="cyan")
            content.append(f"{value:+.4f} ", style="white")
            content.append(f"({confidence:.0%})", style=conf_color)

        return Panel(content, title="[bold cyan]Signals[/bold cyan]")

    def _render_position_table(self, state: Dict[str, Any]) -> Panel:
        positions = state.get("positions", [])

        table = Table(show_header=True, header_style="bold cyan", expand=True)
        table.add_column("Direction", style="cyan")
        table.add_column("Shares", justify="right")
        table.add_column("Avg Cost", justify="right")
        table.add_column("Total Cost", justify="right")
        table.add_column("Value If Win", justify="right")
        table.add_column("PnL", justify="right")

        if not positions:
            table.add_row("—", "—", "—", "—", "—", "—")
        else:
            for pos in positions:
                # Determine direction from token side stored in position key
                # Position side is always "BUY", direction comes from context
                direction = pos.direction if pos.direction else "—"
                dir_color = "green" if direction == "UP" else "red" if direction == "DOWN" else "white"

                size_str = f"{pos.size:.1f}"
                avg_cost = f"${pos.entry_price:.4f}"
                total_cost = format_usd(pos.size * pos.entry_price)
                value_if_win = format_usd(pos.size * 1.0)

                pnl = pos.unrealized_pnl
                pnl_str = format_usd(pnl)
                pnl_color = "green" if pnl >= 0 else "red"

                table.add_row(
                    Text(direction, style=f"bold {dir_color}"),
                    size_str,
                    avg_cost,
                    total_cost,
                    value_if_win,
                    Text(pnl_str, style=pnl_color),
                )

        return Panel(table, title="[bold cyan]Positions[/bold cyan]")

    def _render_trade_log(self, state: Dict[str, Any]) -> Panel:
        trades = state.get("trades", [])

        table = Table(show_header=True, header_style="bold cyan", expand=True)
        table.add_column("Time", style="cyan")
        table.add_column("Direction")
        table.add_column("Shares", justify="right")
        table.add_column("Price", justify="right")
        table.add_column("Cost", justify="right")

        if not trades:
            table.add_row("—", "—", "—", "—", "—")
        else:
            # Newest first, last 10
            recent_trades = list(reversed(trades[-10:]))
            for trade in recent_trades:
                timestamp = (
                    trade.timestamp.strftime("%H:%M:%S")
                    if hasattr(trade, "timestamp")
                    else "N/A"
                )

                direction = getattr(trade, "direction", "—")
                dir_color = "green" if direction == "UP" else "red" if direction == "DOWN" else "white"

                size_str = f"{trade.size:.1f}"
                price_str = f"${trade.price:.4f}"
                total_cost = format_usd(getattr(trade, "total_cost", trade.size * trade.price))

                table.add_row(
                    timestamp,
                    Text(direction, style=f"bold {dir_color}"),
                    size_str,
                    price_str,
                    total_cost,
                )

        return Panel(table, title="[bold cyan]Trades (newest first)[/bold cyan]")

    def _render_summary_bar(self, state: Dict[str, Any]) -> Panel:
        total_pnl = state.get("total_pnl", 0.0)
        win_rate = state.get("win_rate", 0.0)
        trades_today = state.get("trades_today", 0)
        balance = state.get("balance", 0.0)

        pnl_color = "green" if total_pnl >= 0 else "red"
        pnl_str = format_usd(total_pnl)

        content = Text()
        content.append(f"Total PnL: {pnl_str}  |  ", style=pnl_color)
        content.append(f"Win Rate: {win_rate:.1%}  |  ", style="cyan")
        content.append(f"Trades: {trades_today}  |  ", style="cyan")
        content.append(f"Balance: {format_usd(balance)}", style="cyan")

        return Panel(content, title="[bold cyan]Summary[/bold cyan]", expand=False)

    def _format_time_remaining(self, seconds: int) -> str:
        if seconds <= 0:
            return "0 seconds left"
        minutes = seconds // 60
        secs = seconds % 60
        if minutes == 0:
            return f"{secs} second{'s' if secs != 1 else ''} left"
        elif secs == 0:
            return f"{minutes} minute{'s' if minutes != 1 else ''} left"
        else:
            return f"{minutes} minute{'s' if minutes != 1 else ''} {secs} second{'s' if secs != 1 else ''} left"
