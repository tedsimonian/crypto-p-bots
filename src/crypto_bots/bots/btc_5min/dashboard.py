"""BTC 5-minute bot dashboard with Rich-based terminal UI."""

from datetime import datetime
from typing import Optional, Dict, Any

from rich.console import RenderableType
from rich.layout import Layout
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from crypto_bots.core.console import BotConsole, format_usd


class BotDashboard:
    """Renders a beautiful Rich-based terminal dashboard for the BTC 5-min bot."""

    def __init__(self, console: BotConsole):
        """Initialize the dashboard with a BotConsole instance.

        Args:
            console: BotConsole instance for rendering
        """
        self.console = console

    def render(self, state: Dict[str, Any]) -> RenderableType:
        """Render the complete dashboard from bot state.

        Args:
            state: Dictionary containing bot state with keys:
                - market_name: str (e.g., "BTC/USD")
                - time_remaining_seconds: int
                - market_status: str (e.g., "ACTIVE", "CLOSED")
                - btc_price: float
                - price_change_5min: float (percentage)
                - signals: list of dicts with 'name', 'value', 'confidence'
                - positions: list of Position objects
                - trades: list of Trade objects (last 10)
                - total_pnl: float
                - win_rate: float (0.0-1.0)
                - trades_today: int
                - balance: float

        Returns:
            Rich renderable (Layout) for display
        """
        # Create main layout
        layout = Layout(name="root")
        layout.split_column(
            Layout(name="header", size=3),
            Layout(name="main"),
            Layout(name="footer", size=3),
        )

        # Header: Market Panel
        layout["header"].update(self._render_market_panel(state))

        # Main content: split into left and right
        layout["main"].split_row(
            Layout(name="left"),
            Layout(name="right"),
        )

        # Left column: Price, Signals, Positions
        layout["left"].split_column(
            Layout(name="price", size=3),
            Layout(name="signals", size=6),
            Layout(name="positions"),
        )

        layout["left"]["price"].update(self._render_price_panel(state))
        layout["left"]["signals"].update(self._render_signal_panel(state))
        layout["left"]["positions"].update(self._render_position_table(state))

        # Right column: Trade Log
        layout["right"].update(self._render_trade_log(state))

        # Footer: Summary Bar
        layout["footer"].update(self._render_summary_bar(state))

        return layout

    def _render_market_panel(self, state: Dict[str, Any]) -> Panel:
        """Render market information panel."""
        market_name = state.get("market_name", "N/A")
        time_remaining = self._format_time_remaining(
            state.get("time_remaining_seconds", 0)
        )
        market_status = state.get("market_status", "UNKNOWN")

        # Color status
        status_color = "green" if market_status == "ACTIVE" else "red"

        content = Text()
        content.append(f"Market: {market_name}  |  ", style="cyan")
        content.append(f"Time: {time_remaining}  |  ", style="cyan")
        content.append(f"Status: {market_status}", style=status_color)

        return Panel(content, title="[bold cyan]Market[/bold cyan]", expand=False)

    def _render_price_panel(self, state: Dict[str, Any]) -> Panel:
        """Render BTC price panel with 5-min change and trend."""
        btc_price = state.get("btc_price", 0.0)
        price_change = state.get("price_change_5min", 0.0)

        # Determine trend arrow and color
        if price_change > 0:
            trend = "↑"
            color = "green"
        elif price_change < 0:
            trend = "↓"
            color = "red"
        else:
            trend = "→"
            color = "cyan"

        content = Text()
        content.append(f"${btc_price:,.2f}  ", style="bold white")
        content.append(f"{trend} {price_change:+.2f}%", style=color)

        return Panel(content, title="[bold cyan]BTC Price[/bold cyan]", expand=False)

    def _render_signal_panel(self, state: Dict[str, Any]) -> Panel:
        """Render strategy signals with color-coded strength."""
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

            # Color by confidence strength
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
        """Render open positions table."""
        positions = state.get("positions", [])

        table = Table(
            title="Open Positions", show_header=True, header_style="bold cyan"
        )
        table.add_column("Token", style="cyan")
        table.add_column("Side", style="cyan")
        table.add_column("Size", justify="right")
        table.add_column("Entry Price", justify="right")
        table.add_column("Current Price", justify="right")
        table.add_column("PnL", justify="right")

        if not positions:
            table.add_row("—", "—", "—", "—", "—", "—")
        else:
            for pos in positions:
                token_id = pos.token_id[:8] if hasattr(pos, "token_id") else "N/A"
                side = pos.side if hasattr(pos, "side") else "N/A"
                size = f"{pos.size:.2f}" if hasattr(pos, "size") else "N/A"
                entry = (
                    f"${pos.entry_price:.4f}" if hasattr(pos, "entry_price") else "N/A"
                )
                current = (
                    f"${pos.current_price:.4f}"
                    if hasattr(pos, "current_price")
                    else "N/A"
                )

                pnl = pos.unrealized_pnl if hasattr(pos, "unrealized_pnl") else 0.0
                pnl_str = format_usd(pnl)
                pnl_color = "green" if pnl >= 0 else "red"

                table.add_row(
                    token_id, side, size, entry, current, pnl_str, style=pnl_color
                )

        return Panel(table, title="[bold cyan]Positions[/bold cyan]")

    def _render_trade_log(self, state: Dict[str, Any]) -> Panel:
        """Render last 10 trades table."""
        trades = state.get("trades", [])

        table = Table(
            title="Trade Log (Last 10)", show_header=True, header_style="bold cyan"
        )
        table.add_column("Time", style="cyan")
        table.add_column("Side", style="cyan")
        table.add_column("Size", justify="right")
        table.add_column("Price", justify="right")
        table.add_column("Fee", justify="right")
        table.add_column("Result", justify="right")

        if not trades:
            table.add_row("—", "—", "—", "—", "—", "—")
        else:
            # Show last 10 trades
            for trade in trades[-10:]:
                timestamp = (
                    trade.timestamp.strftime("%H:%M:%S")
                    if hasattr(trade, "timestamp")
                    else "N/A"
                )
                side = trade.side if hasattr(trade, "side") else "N/A"
                size = f"{trade.size:.2f}" if hasattr(trade, "size") else "N/A"
                price = f"${trade.price:.4f}" if hasattr(trade, "price") else "N/A"
                fee = format_usd(trade.fee) if hasattr(trade, "fee") else "N/A"

                # Calculate result (profit/loss) - simplified
                result = "—"
                result_color = "white"

                table.add_row(
                    timestamp, side, size, price, fee, result, style=result_color
                )

        return Panel(table, title="[bold cyan]Trades[/bold cyan]")

    def _render_summary_bar(self, state: Dict[str, Any]) -> Panel:
        """Render summary statistics bar."""
        total_pnl = state.get("total_pnl", 0.0)
        win_rate = state.get("win_rate", 0.0)
        trades_today = state.get("trades_today", 0)
        balance = state.get("balance", 0.0)

        # Color PnL
        pnl_color = "green" if total_pnl >= 0 else "red"
        pnl_str = format_usd(total_pnl)

        content = Text()
        content.append(f"Total PnL: {pnl_str}  |  ", style=pnl_color)
        content.append(f"Win Rate: {win_rate:.1%}  |  ", style="cyan")
        content.append(f"Trades: {trades_today}  |  ", style="cyan")
        content.append(f"Balance: {format_usd(balance)}", style="cyan")

        return Panel(content, title="[bold cyan]Summary[/bold cyan]", expand=False)

    def _format_time_remaining(self, seconds: int) -> str:
        """Format time remaining in human-readable format.

        Args:
            seconds: Number of seconds remaining

        Returns:
            Formatted string like "2 minutes 30 seconds left"
        """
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
