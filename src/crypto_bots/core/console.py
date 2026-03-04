"""Bot console for color-coded, emoji-prefixed plain English messages."""

from __future__ import annotations

import logging
from collections import deque
from datetime import datetime
from typing import TYPE_CHECKING

from rich.console import Console
from rich.logging import RichHandler

if TYPE_CHECKING:
    pass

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
        # Reference to the RichHandler so suppress_prints() can mute it.
        self._rich_handler: RichHandler | None = None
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
        # Also mute the RichHandler so Python logging doesn't print
        # outside the Rich Live dashboard.
        if self._rich_handler is not None:
            self._rich_handler.setLevel(logging.CRITICAL)

    def resume_prints(self) -> None:
        """Resume direct console.print() calls (use outside Rich Live)."""
        self._suppress_print = False
        if self._rich_handler is not None:
            self._rich_handler.setLevel(logging.WARNING)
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



class _RingBufferHandler(logging.Handler):
    """Logging handler that routes records into a BotConsole ring buffer.

    Records appear in the dashboard Logs panel instead of printing
    directly to the terminal (which would corrupt the Rich Live layout).
    """

    def __init__(self, bot_console: BotConsole) -> None:
        super().__init__()
        self._console = bot_console

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            if record.levelno >= logging.ERROR:
                self._console._log(msg, "red")
            elif record.levelno >= logging.WARNING:
                self._console._log(msg, "yellow")
            else:
                self._console._log(msg, "dim")
        except Exception:
            self.handleError(record)


def setup_logging(
    verbose: bool,
    console: Console | None = None,
    bot_console: BotConsole | None = None,
) -> None:
    """Configure Python logging so output goes through the dashboard Logs panel.

    Third-party library loggers (httpx, httpcore, websockets) are muted to
    WARNING so their per-request INFO spam doesn't flood the dashboard.

    When *bot_console* is provided, a ring-buffer handler captures all
    records for display inside the Logs panel.  A RichHandler is kept at
    WARNING level for pre-dashboard terminal output (startup errors) and
    automatically suppressed once the dashboard is live.

    Args:
        verbose: If True, capture INFO+ records.  If False, WARNING+ only.
        console: Rich Console instance shared with Rich Live.
        bot_console: BotConsole whose ring buffer receives log records.
    """
    # -- Silence noisy third-party loggers --------------------------------
    for name in ("httpx", "httpcore", "hpack", "h2", "websockets"):
        logging.getLogger(name).setLevel(logging.WARNING)

    log_level = logging.INFO if verbose else logging.WARNING

    handlers: list[logging.Handler] = []

    # Terminal handler — WARNING+ only so INFO never prints outside the
    # dashboard.  Suppressed entirely once Rich Live is active.
    rich_handler = RichHandler(
        rich_tracebacks=True, markup=True, console=console,
    )
    rich_handler.setLevel(logging.WARNING)
    handlers.append(rich_handler)

    # Store reference so BotConsole.suppress_prints() can mute it.
    if bot_console is not None:
        bot_console._rich_handler = rich_handler

    # Ring-buffer handler — routes records into the dashboard Logs panel.
    if bot_console is not None:
        buf_handler = _RingBufferHandler(bot_console)
        buf_handler.setLevel(log_level)
        buf_handler.setFormatter(logging.Formatter("%(message)s"))
        handlers.append(buf_handler)

    # Apply to the root logger (clear stale handlers from prior calls).
    root = logging.getLogger()
    root.setLevel(log_level)
    for h in root.handlers[:]:
        root.removeHandler(h)
    for h in handlers:
        root.addHandler(h)
