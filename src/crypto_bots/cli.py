"""CLI application for crypto trading bots using Typer."""

import typer
from rich.panel import Panel
from crypto_bots.core.config import Settings, load_settings, validate_settings
from crypto_bots.core.console import BotConsole, format_usd, setup_logging

app = typer.Typer(
    name="crypto-bot", help="Prediction market trading bots", rich_markup_mode="rich"
)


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

    if bot != "btc-5min":
        BotConsole().error(
            f"Unsupported bot '{bot}'. Only 'btc-5min' is supported right now."
        )
        raise typer.Exit(code=1)

    # Load base settings from environment
    env_settings = load_settings()
    settings = Settings(
        private_key=env_settings.private_key,
        funder_address=env_settings.funder_address,
        signature_type=env_settings.signature_type,
        chain_id=env_settings.chain_id,
        clob_host=env_settings.clob_host,
        gamma_host=env_settings.gamma_host,
        paper_mode=paper,
        trade_amount=amount,
        min_edge=min_edge,
        heartbeat_interval=env_settings.heartbeat_interval,
        poll_interval=env_settings.poll_interval,
        max_position_per_market=env_settings.max_position_per_market,
        verbose=verbose,
    )
    setup_logging(settings.verbose)
    console = BotConsole(verbose=settings.verbose)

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
    try:
        from crypto_bots.bots.btc_5min.bot import BTC5MinBot

        bot_instance = BTC5MinBot(settings=settings, console=console)
        bot_instance.start()
    except KeyboardInterrupt:
        # BaseBot already handles graceful shutdown; this is a final guard.
        console.warning("Shutting down gracefully...")
    except Exception as exc:
        console.error(f"Bot failed to start: {exc}")
        raise typer.Exit(code=1)


@app.command()
def status() -> None:
    """Show bot status (placeholder)."""
    BotConsole().info("Coming soon")


if __name__ == "__main__":
    app()
