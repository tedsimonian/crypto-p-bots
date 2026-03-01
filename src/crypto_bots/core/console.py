"""Bot console for color-coded, emoji-prefixed plain English messages."""

import logging
from rich.console import Console
from rich.logging import RichHandler


class BotConsole:
    """Wrapper around Rich Console for bot-specific messaging with colors and emojis."""

    def __init__(self, verbose: bool = False):
        """Initialize the bot console."""
        self.verbose = verbose
        self.console = Console()

    def info(self, msg: str) -> None:
        """Print info message in cyan with ℹ️ prefix.

        Example:
            console.info("Finding next market...")
        """
        self.console.print(f"[cyan]ℹ️  {msg}[/cyan]")

    def success(self, msg: str) -> None:
        """Print success message in green with ✅ prefix.

        Example:
            console.success("Trade executed successfully")
        """
        self.console.print(f"[green]✅ {msg}[/green]")

    def warning(self, msg: str) -> None:
        """Print warning message in yellow with ⚠️ prefix.

        Example:
            console.warning("Price volatility detected")
        """
        self.console.print(f"[yellow]⚠️  {msg}[/yellow]")

    def error(self, msg: str) -> None:
        """Print error message in red with ❌ prefix.

        Example:
            console.error("Connection lost")
        """
        self.console.print(f"[red]❌ {msg}[/red]")

    def trade_buy(self, msg: str) -> None:
        """Print buy trade message in bold green with 🟢 prefix.

        Example:
            console.trade_buy("Bought 10 shares betting Bitcoin goes UP at $0.52 each")
        """
        self.console.print(f"[bold green]🟢 {msg}[/bold green]")

    def trade_sell(self, msg: str) -> None:
        """Print sell trade message in bold red with 🔴 prefix.

        Example:
            console.trade_sell("Sold 8 shares on DOWN position at $0.48 each")
        """
        self.console.print(f"[bold red]🔴 {msg}[/bold red]")

    def profit(self, msg: str) -> None:
        """Print profit message in green (no emoji).

        Example:
            console.profit("Made $2.30 profit on the last trade!")
        """
        self.console.print(f"[green]{msg}[/green]")

    def loss(self, msg: str) -> None:
        """Print loss message in red (no emoji).

        Example:
            console.loss("Lost $1.50 on this trade")
        """
        self.console.print(f"[red]{msg}[/red]")

    def market_update(self, msg: str) -> None:
        """Print market update message in blue.

        Example:
            console.market_update("Bitcoin price updated to $45,000")
        """
        self.console.print(f"[blue]{msg}[/blue]")

    def signal(self, msg: str) -> None:
        """Print signal message in magenta.

        Example:
            console.signal("Strong buy signal detected")
        """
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


def setup_logging(verbose: bool) -> None:
    """Configure Python logging with RichHandler.

    Args:
        verbose: If True, set log level to INFO. If False, set to WARNING.

    Example:
        >>> setup_logging(verbose=True)
    """
    log_level = "INFO" if verbose else "WARNING"
    logging.basicConfig(
        level=log_level,
        format="%(message)s",
        handlers=[RichHandler(rich_tracebacks=True, markup=True)],
    )
