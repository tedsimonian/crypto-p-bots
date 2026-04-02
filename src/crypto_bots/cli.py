"""CLI application for crypto trading bots using Typer."""

import typer
from rich.panel import Panel

from crypto_bots.core.console import BotConsole, format_usd, setup_logging
from crypto_bots.core.config import Settings, load_all_env_settings, validate_settings

app = typer.Typer(
    name="crypto-bot", help="Prediction market trading bots", rich_markup_mode="rich"
)


@app.callback()
def _cli_root() -> None:
    """Prediction market trading bots."""


@app.command()
def start(
    bot: str = typer.Argument(
        ..., help="Bot type to run. Currently supported: 'btc-5min'"
    ),
    # ── General ──────────────────────────────────────────────────────
    strategy: str = typer.Option(
        "signal",
        "--strategy",
        "-S",
        help=(
            "Trading strategy. "
            "'signal' = directional signal engine, "
            "'scalper' = high-frequency small-TP scalping."
        ),
        rich_help_panel="General",
    ),
    paper: bool = typer.Option(
        False,
        "--paper",
        "-p",
        help="Simulate trades without real money. [default: live]",
        rich_help_panel="General",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Show detailed debug output in the log panel.",
        rich_help_panel="General",
    ),
    # ── Position Sizing ──────────────────────────────────────────────
    risk: float = typer.Option(
        2.0,
        "--risk",
        "-r",
        help=(
            "Risk this % of current balance per trade. Trade size "
            "scales up with wins and down with losses. "
            "[value: 0-100, e.g. 2 = risk 2%]"
        ),
        rich_help_panel="Position Sizing",
    ),
    min_position: float = typer.Option(
        1.0,
        "--min-position",
        "-m",
        help="Minimum USD per trade (position floor). [value: dollars, e.g. 1.0]",
        rich_help_panel="Position Sizing",
    ),
    max_position: float = typer.Option(
        100.0,
        "--max-position",
        "-M",
        help=(
            "Maximum total exposure in one market. Bot won't open new "
            "positions once this cap is reached. [value: dollars, e.g. 100.0]"
        ),
        rich_help_panel="Position Sizing",
    ),
    min_balance: float = typer.Option(
        50.0,
        "--min-balance",
        "-b",
        help=(
            "Minimum balance floor as %% of peak balance (high-water mark). "
            "Bot shuts down if balance drops below this. Floor rises as "
            "account grows. [value: 0-100, e.g. 50]"
        ),
        rich_help_panel="Position Sizing",
    ),
    # ── Take Profit ──────────────────────────────────────────────────
    take_profit: bool = typer.Option(
        False,
        "--take-profit",
        "-t",
        help=(
            "Enable trailing take-profit. When profit exceeds the "
            "threshold, trail peak profit and sell on pullback."
        ),
        rich_help_panel="Take Profit",
    ),
    trailing_tp: float = typer.Option(
        5.0,
        "--trailing-tp",
        help=(
            "Trailing take-profit pullback — sell when profit drops "
            "this %% from peak. Only active when --take-profit is on. "
            "[value: 0-100, e.g. 5]"
        ),
        rich_help_panel="Take Profit",
    ),
    # ── Stop Loss ────────────────────────────────────────────────────
    stop_loss: bool = typer.Option(
        False,
        "--stop-loss",
        "-s",
        help=(
            "Enable trailing stop-loss. Sell positions if their value "
            "drops from peak by the trailing percentage."
        ),
        rich_help_panel="Stop Loss",
    ),
    trailing_sl: float = typer.Option(
        5.0,
        "--trailing-sl",
        help=(
            "Trailing stop-loss percentage — sell when position value "
            "drops this %% from peak. Only active when --stop-loss is on. "
            "[value: 0-100, e.g. 5]"
        ),
        rich_help_panel="Stop Loss",
    ),
) -> None:
    """Start a trading bot with specified configuration."""

    if bot != "btc-5min":
        BotConsole().error(
            f"Unsupported bot '{bot}'. Only 'btc-5min' is supported right now."
        )
        raise typer.Exit(code=1)

    if strategy not in ("signal", "scalper"):
        BotConsole().error(
            f"Unsupported strategy '{strategy}'. Use 'signal' or 'scalper'."
        )
        raise typer.Exit(code=1)

    settings = _build_settings(
        strategy,
        paper,
        verbose,
        risk,
        min_position,
        max_position,
        min_balance,
        take_profit,
        trailing_tp,
        stop_loss,
        trailing_sl,
    )
    console = BotConsole(verbose=settings.verbose)
    setup_logging(settings.verbose, console=console.console, bot_console=console)

    try:
        validate_settings(settings)
    except Exception as e:
        console.error(f"Configuration error: {e}")
        raise typer.Exit(code=1)

    _print_banner(bot, settings, console)

    if not settings.paper_mode:
        console.warning(
            "This will use REAL money. Press Enter to continue or Ctrl+C to cancel"
        )
        input()

    try:
        from crypto_bots.bots.btc_5min.bot import BTC5MinBot

        bot_instance = BTC5MinBot(settings=settings, console=console)
        bot_instance.start()
    except KeyboardInterrupt:
        console.warning("Shutting down gracefully...")
    except Exception as exc:
        console.error(f"Bot failed to start: {exc}")
        raise typer.Exit(code=1)


def _build_settings(
    strategy: str,
    paper: bool,
    verbose: bool,
    risk: float,
    min_position: float,
    max_position: float,
    min_balance: float,
    take_profit: bool,
    trailing_tp: float,
    stop_loss: bool,
    trailing_sl: float,
) -> Settings:
    kwargs = load_all_env_settings()
    kwargs["strategy"] = strategy
    kwargs["paper_mode"] = paper
    kwargs["verbose"] = verbose
    kwargs["risk_pct"] = risk
    kwargs["trade_amount"] = min_position
    kwargs["max_position_per_market"] = max_position
    kwargs["min_balance_pct"] = min_balance
    kwargs["take_profit"] = take_profit
    kwargs["trailing_take_profit_pct"] = trailing_tp if take_profit else None
    kwargs["stop_loss"] = stop_loss
    kwargs["trailing_stop_loss_pct"] = trailing_sl if stop_loss else None

    return Settings(**kwargs)


def _print_banner(bot: str, settings: Settings, console: BotConsole) -> None:
    mode = "PAPER" if settings.paper_mode else "LIVE"
    is_scalper = settings.strategy == "scalper"
    strategy_label = (
        "Scalper (high-freq small-TP)" if is_scalper else "Signal (directional)"
    )

    lines = [
        f"[bold cyan]Bot:[/bold cyan] {bot}",
        f"[bold cyan]Strategy:[/bold cyan] {strategy_label}",
        f"[bold cyan]Mode:[/bold cyan] {mode}",
        f"[bold cyan]Risk:[/bold cyan] {settings.risk_pct:.1f}% per trade",
        f"[bold cyan]Position:[/bold cyan] {format_usd(settings.trade_amount)} — {format_usd(settings.max_position_per_market)}",
        f"[bold cyan]Min Balance:[/bold cyan] {settings.min_balance_pct:.0f}% of peak",
    ]

    if is_scalper:
        tp_pct = settings.trailing_take_profit_pct or 3.0
        lines.append(f"[bold cyan]Scalp TP:[/bold cyan] {tp_pct:.1f}%")
        lines.append("[bold cyan]Max Loss Cap:[/bold cyan] $15 per position")
        lines.append("[bold cyan]Sides:[/bold cyan] Both UP + DOWN")
    else:
        lines.append(
            f"[bold cyan]Take Profit:[/bold cyan] {_take_profit_text(settings)}"
        )
        sl_text = (
            f"{settings.trailing_stop_loss_pct:.1f}% trailing"
            if settings.trailing_stop_loss_pct
            else "OFF"
        )
        lines.append(f"[bold cyan]Stop Loss:[/bold cyan] {sl_text}")

    console.console.print(
        Panel("\n".join(lines), title="[bold]Starting Bot[/bold]", expand=False)
    )


def _take_profit_text(settings: Settings) -> str:
    if not settings.take_profit:
        return "OFF"
    parts: list[str] = ["ON"]
    if settings.trailing_take_profit_pct is not None:
        parts.append(f"trailing {settings.trailing_take_profit_pct:.1f}%")
    return ", ".join(parts)


if __name__ == "__main__":
    app()
