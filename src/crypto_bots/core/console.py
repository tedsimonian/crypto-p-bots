"""Bot console for color-coded, emoji-prefixed plain English messages."""

import logging
from collections import deque
from datetime import datetime

from rich.console import Console
from rich.logging import RichHandler


class BotConsole:
    """Wrapper around Rich Console for bot-specific messaging with colors and emojis.

    All messages are also captured in an internal ring-buffer so the
    dashboard can render a scrolling *Logs* panel without console.print()
    calls interfering with Rich Live.
    """

    _MAX_LOG_ENTRIES = 100

    def __init__(self, verbose: bool = False):
        """Initialize the bot console."""
        self.verbose = verbose
        self.console = Console()
        # When True, skip console.print() — used inside Rich Live contexts
        # so direct prints don't corrupt the dashboard layout.
        self._suppress_print: bool = False
        # Ring-buffer: (timestamp_str, message, rich_style)
        self._log_buffer: deque[tuple[str, str, str]] = deque(
            maxlen=self._MAX_LOG_ENTRIES
        )
    # ------------------------------------------------------------------
    # Internal logging
    # ------------------------------------------------------------------

    def _log(self, msg: str, style: str) -> None:
        """Append a message to the internal ring-buffer."""
        ts = datetime.now().strftime("%H:%M:%S")
        self._log_buffer.append((ts, msg, style))

    def get_recent_logs(self, count: int = 30) -> list[tuple[str, str, str]]:
        """Return the *count* most recent log entries.

        Each entry is ``(timestamp_str, message, rich_style)``.
        """
        items = list(self._log_buffer)
        return items[-count:]

    def suppress_prints(self) -> None:
        """Suppress direct console.print() calls (use inside Rich Live)."""
        self._suppress_print = True

    def resume_prints(self) -> None:
        """Resume direct console.print() calls (use outside Rich Live)."""
        self._suppress_print = False
    # ------------------------------------------------------------------
    # Public message methods
    # ------------------------------------------------------------------

    def info(self, msg: str) -> None:
        """Print info message in cyan with ℹ️ prefix."""
        self._log(msg, "cyan")
        if not self._suppress_print:
            self.console.print(f"[cyan]ℹ️  {msg}[/cyan]")

    def success(self, msg: str) -> None:
        """Print success message in green with ✅ prefix."""
        self._log(msg, "green")
        if not self._suppress_print:
            self.console.print(f"[green]✅ {msg}[/green]")

    def warning(self, msg: str) -> None:
        """Print warning message in yellow with ⚠️ prefix."""
        self._log(msg, "yellow")
        if not self._suppress_print:
            self.console.print(f"[yellow]⚠️  {msg}[/yellow]")

    def error(self, msg: str) -> None:
        """Print error message in red with ❌ prefix."""
        self._log(msg, "red")
        if not self._suppress_print:
            self.console.print(f"[red]❌ {msg}[/red]")

    def trade_buy(self, msg: str) -> None:
        """Print buy trade message in bold green with 🟢 prefix."""
        self._log(msg, "bold green")
        if not self._suppress_print:
            self.console.print(f"[bold green]🟢 {msg}[/bold green]")

    def trade_sell(self, msg: str) -> None:
        """Print sell trade message in bold red with 🔴 prefix."""
        self._log(msg, "bold red")
        if not self._suppress_print:
            self.console.print(f"[bold red]🔴 {msg}[/bold red]")

    def profit(self, msg: str) -> None:
        """Print profit message in green (no emoji)."""
        self._log(msg, "green")
        if not self._suppress_print:
            self.console.print(f"[green]{msg}[/green]")

    def loss(self, msg: str) -> None:
        """Print loss message in red (no emoji)."""
        self._log(msg, "red")
        if not self._suppress_print:
            self.console.print(f"[red]{msg}[/red]")

    def market_update(self, msg: str) -> None:
        """Print market update message in blue."""
        self._log(msg, "blue")
        if not self._suppress_print:
            self.console.print(f"[blue]{msg}[/blue]")

    def signal(self, msg: str) -> None:
        """Print signal message in magenta."""
        self._log(msg, "magenta")
        if not self._suppress_print:
            self.console.print(f"[magenta]{msg}[/magenta]")


def format_usd(amount: float) -> str:
    """Format amount as USD string with 2 decimal places.

    Args:
        amount: The amount to format (can be negative)

    Returns:
        Formatted string like "$5.00" or "-$2.30"

    Examples:
        >>> format_usd(5.0)
        '$5.00'
        >>> format_usd(-2.3)
        '-$2.30'
    """
    if amount < 0:
        return f"-${abs(amount):.2f}"
    return f"${amount:.2f}"


def format_probability(prob: float) -> str:
    """Format probability as percentage string.

    Args:
        prob: Probability value between 0.0 and 1.0

    Returns:
        Formatted string like "52% chance"

    Examples:
        >>> format_probability(0.52)
        '52% chance'
        >>> format_probability(0.95)
        '95% chance'
    """
    percentage = int(round(prob * 100))
    return f"{percentage}% chance"


def setup_logging(verbose: bool, console: Console | None = None) -> None:
    """Configure Python logging with RichHandler.

    Args:
        verbose: If True, set log level to INFO. If False, set to WARNING.
        console: Optional Rich Console instance. When provided, the handler
            writes to the same Console that Rich Live manages so log output
            doesn't corrupt the live dashboard.

    Example:
        >>> setup_logging(verbose=True)
    """
    log_level = "INFO" if verbose else "WARNING"
    logging.basicConfig(
        level=log_level,
        format="%(message)s",
        handlers=[RichHandler(rich_tracebacks=True, markup=True, console=console)],
    )
