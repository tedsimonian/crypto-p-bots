"""CLI application for crypto trading bots using Typer."""

import typer
from typing import Optional
from rich.panel import Panel
from crypto_bots.core.config import Settings, load_settings, validate_settings
from crypto_bots.core.console import BotConsole, format_usd

app = typer.Typer(
    name="crypto-bot", help="Prediction market trading bots", rich_markup_mode="rich"
)

console = BotConsole()


@app.command()
def start(
    bot: str = typer.Argument(..., help="Bot type to start (e.g., 'btc-5min')"),
    paper: bool = typer.Option(
        False,
        "--paper",
        "-p",
        envvar="PAPER_MODE",
        help="Enable paper trading mode (no real money)",
    ),
    amount: float = typer.Option(
        5.0, "--amount", "-a", envvar="TRADE_AMOUNT", help="Trade amount in dollars"
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable verbose logging"
    ),
    min_edge: float = typer.Option(
        0.10, "--min-edge", envvar="MIN_EDGE", help="Minimum edge threshold for trades"
    ),
) -> None:
    """Start a trading bot with specified configuration."""

    # Load base settings from environment
    settings = load_settings()

    # Override with CLI flags
    settings.paper_mode = paper
    settings.trade_amount = amount
    settings.verbose = verbose
    settings.min_edge = min_edge

    # Validate settings
    try:
        validate_settings(settings)
    except Exception as e:
        console.error(f"Configuration error: {e}")
        raise typer.Exit(code=1)

    # Print banner
    mode = "PAPER" if settings.paper_mode else "LIVE"
    banner_text = (
        f"[bold cyan]Bot:[/bold cyan] {bot}\n"
        f"[bold cyan]Mode:[/bold cyan] {mode}\n"
        f"[bold cyan]Amount:[/bold cyan] {format_usd(settings.trade_amount)}\n"
        f"[bold cyan]Min Edge:[/bold cyan] {settings.min_edge:.2%}"
    )
    console.console.print(
        Panel(banner_text, title="[bold]Starting Bot[/bold]", expand=False)
    )

    # Show warning for live mode
    if not settings.paper_mode:
        console.warning(
            "This will use REAL money. Press Enter to continue or Ctrl+C to cancel"
        )
        input()

    # Initialize and start the bot
    if bot == "btc-5min":
        try:
            from crypto_bots.bots.btc_5min.bot import BTC5MinBot
            bot_instance = BTC5MinBot(settings, console)
            bot_instance.start()
        except ImportError:
            console.error(f"Bot module not found: {bot}")
            raise typer.Exit(code=1)
    else:
        console.error(f"Unknown bot type: {bot}")
        raise typer.Exit(code=1)


@app.command()
def status() -> None:
    """Show bot status (placeholder)."""
    console.info("Coming soon")


if __name__ == "__main__":
    app()
