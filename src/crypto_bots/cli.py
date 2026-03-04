"""CLI application for crypto trading bots using Typer."""

from typing import Optional

import typer
from rich.panel import Panel
from crypto_bots.core.config import Settings, load_settings, validate_settings
from crypto_bots.core.console import BotConsole, format_usd, setup_logging

app = typer.Typer(
    name="crypto-bot", help="Prediction market trading bots", rich_markup_mode="rich"
)


@app.command()
def start(
    bot: str = typer.Argument(..., help="Bot type to run. Currently supported: 'btc-5min'"),
    # ── General ──────────────────────────────────────────────────────
    paper: bool = typer.Option(
        False,
        "--paper",
        "-p",
        envvar="PAPER_MODE",
        help="Simulate trades without real money. [default: off]",
        rich_help_panel="General",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Show detailed debug output in the log panel.",
        rich_help_panel="General",
    ),
    # ── Trade Sizing ─────────────────────────────────────────────────
    amount: float = typer.Option(
        1.0,
        "--amount",
        "-a",
        envvar="TRADE_AMOUNT",
        help=(
            "Fixed USD amount per trade. Ignored when --risk-pct is set. "
            "[value: dollars, e.g. 1.0]"
        ),
        rich_help_panel="Trade Sizing",
    ),
    max_position: float = typer.Option(
        5.0,
        "--max-position",
        "-m",
        envvar="MAX_POSITION_PER_MARKET",
        help=(
            "Maximum total exposure in one market. Bot won't open new "
            "positions once this cap is reached. [value: dollars, e.g. 5.0]"
        ),
        rich_help_panel="Trade Sizing",
    ),
    risk_pct: Optional[float] = typer.Option(
        None,
        "--risk-pct",
        "-x",
        help=(
            "X% risk rule — risk this % of current account balance per trade. "
            "Overrides --amount. Trade size scales up with wins and down with "
            "losses. [value: 0-100, e.g. 2 = risk 2% per trade]"
        ),
        rich_help_panel="Trade Sizing",
    ),
    reinvest_pct: float = typer.Option(
        70.0,
        "--reinvest-pct",
        "-r",
        help=(
            "Percentage of net profits the bot can reinvest above the max "
            "position cap. [value: 0-100, e.g. 70 = reinvest 70% of winnings]"
        ),
        rich_help_panel="Trade Sizing",
    ),
    min_edge: float = typer.Option(
        0.10,
        "--min-edge",
        "-e",
        envvar="MIN_EDGE",
        help=(
            "Minimum edge required before the bot will trade. Higher = more "
            "selective. [value: 0-1 decimal, e.g. 0.10 = 10% edge required]"
        ),
        rich_help_panel="Trade Sizing",
    ),
    decision_threshold: float = typer.Option(
        0.30,
        "--decision-threshold",
        "-T",
        envvar="DECISION_THRESHOLD",
        help=(
            "Combined signal score threshold required before a buy signal "
            "is triggered. Higher = more selective. [value: 0-1 decimal, "
            "e.g. 0.30 = 30% conviction required]"
        ),
        rich_help_panel="Trade Sizing",
    ),
    # ── Risk Management ──────────────────────────────────────────────
    trailing_stop_loss: Optional[float] = typer.Option(
        None,
        "--trailing-stop-loss",
        "-l",
        help=(
            "Trailing stop loss — sell all positions if their value drops "
            "this % from peak. [value: 0-100, e.g. 10 = sell on 10% drop]"
        ),
        rich_help_panel="Risk Management",
    ),
    trailing_stop_win: Optional[float] = typer.Option(
        None,
        "--trailing-stop-win",
        "-w",
        help=(
            "Trailing stop win — once profitable, sell if profit pulls back "
            "this % of cost basis from peak. [value: 0-100, e.g. 5]"
        ),
        rich_help_panel="Risk Management",
    ),
    hard_loss_pct: Optional[float] = typer.Option(
        None,
        "--hard-loss-pct",
        "-L",
        help=(
            "Hard loss limit as % of starting capital. Bot shuts down when "
            "cumulative losses reach this threshold. "
            "[value: 0-100, e.g. 50 = stop after losing 50%]"
        ),
        rich_help_panel="Risk Management",
    ),
    hard_loss_usd: Optional[float] = typer.Option(
        None,
        "--hard-loss-usd",
        "-U",
        help=(
            "Hard loss limit as flat USD amount. Bot shuts down when "
            "cumulative losses reach this dollar value. "
            "[value: dollars, e.g. 10 = stop after losing $10]"
        ),
        rich_help_panel="Risk Management",
    ),
    min_balance: Optional[float] = typer.Option(
        None,
        "--min-balance",
        "-b",
        help=(
            "Minimum account balance floor (flat USD). Bot shuts down if "
            "balance falls to or below this amount. [value: dollars, e.g. 100]"
        ),
        rich_help_panel="Risk Management",
    ),
    min_balance_pct: Optional[float] = typer.Option(
        None,
        "--min-balance-pct",
        "-B",
        help=(
            "Minimum balance floor as % of peak balance (high-water mark). "
            "Floor rises as account grows. E.g. start $20, peak $100, 50% "
            "= floor is $50. [value: 0-100, e.g. 50]"
        ),
        rich_help_panel="Risk Management",
    ),
    max_order_failures: int = typer.Option(
        5,
        "--max-order-failures",
        "-F",
        envvar="MAX_ORDER_FAILURES",
        help=(
            "Maximum consecutive failed order attempts before skipping a market. "
            "Increase for flaky connections. [value: integer, e.g. 5]"
        ),
        rich_help_panel="Risk Management",
    ),
    # ── Take Profit ─────────────────────────────────────────────────
    take_profit: Optional[float] = typer.Option(
        None,
        "--take-profit",
        "-t",
        envvar="TAKE_PROFIT_PCT",
        help=(
            "Take profit at this % gain. Sells position when profit exceeds "
            "this threshold. With --take-profit-final set, this is level 1 "
            "(partial sell). [value: 0-100, e.g. 10 = take profit at 10%]"
        ),
        rich_help_panel="Take Profit",
    ),
    take_profit_ceiling: float = typer.Option(
        0.85,
        "--take-profit-ceiling",
        envvar="TAKE_PROFIT_PRICE_CEILING",
        help=(
            "Force sell when token price reaches this level (asymmetric risk). "
            "[value: 0-1, e.g. 0.85 = sell when price >= $0.85]"
        ),
        rich_help_panel="Take Profit",
    ),
    take_profit_final: Optional[float] = typer.Option(
        None,
        "--take-profit-final",
        envvar="TAKE_PROFIT_PCT_FINAL",
        help=(
            "Level 2 take-profit threshold. Must be > --take-profit. "
            "Sells remaining position at this % gain. "
            "[value: 0-100, e.g. 20 = sell rest at 20%]"
        ),
        rich_help_panel="Take Profit",
    ),
    take_profit_partial: float = typer.Option(
        50.0,
        "--take-profit-partial",
        envvar="TAKE_PROFIT_PARTIAL_PCT",
        help=(
            "Percentage of position to sell at level 1 (when level 2 is set). "
            "[value: 0-100 exclusive, e.g. 50 = sell half at level 1]"
        ),
        rich_help_panel="Take Profit",
    ),
    trailing_take_profit: Optional[float] = typer.Option(
        None,
        "--trailing-take-profit",
        envvar="TRAILING_TAKE_PROFIT_PCT",
        help=(
            "Trailing take-profit. At the final TP level, instead of selling "
            "immediately, let profits run and sell when they drop this many "
            "percentage points from peak. [value: 0-100, e.g. 3]"
        ),
        rich_help_panel="Take Profit",
    ),
    # ── Machine Learning ──────────────────────────────────────────────
    ml: bool = typer.Option(
        True,
        "--ml/--no-ml",
        envvar="ML_ENABLED",
        help="Enable ML-assisted signal filtering. [default: on]",
        rich_help_panel="Machine Learning",
    ),
    ml_weight: float = typer.Option(
        0.20,
        "--ml-weight",
        envvar="ML_WEIGHT",
        help="Influence of ML signal (blended with others). [default: 0.20]",
        rich_help_panel="Machine Learning",
    ),
    ml_window: int = typer.Option(
        500,
        "--ml-window",
        envvar="ML_WINDOW_SIZE",
        help="Number of markets to use for rolling retrain. [default: 500]",
        rich_help_panel="Machine Learning",
    ),
    ml_warmup: int = typer.Option(
        200,
        "--ml-warmup",
        envvar="ML_WARMUP",
        help="Minimum markets required before ML is active. [default: 200]",
        rich_help_panel="Machine Learning",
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
        max_position_per_market=max_position,
        decision_threshold=decision_threshold,
        trailing_stop_loss_pct=trailing_stop_loss,
        trailing_stop_win_pct=trailing_stop_win,
        profit_reinvest_pct=reinvest_pct,
        hard_loss_limit_pct=hard_loss_pct,
        hard_loss_limit_usd=hard_loss_usd,
        risk_pct=risk_pct,
        min_balance=min_balance,
        min_balance_pct=min_balance_pct,
        max_order_failures=max_order_failures,
        ml_enabled=ml,
        ml_weight=ml_weight,
        ml_window_size=ml_window,
        ml_warmup=ml_warmup,
        take_profit_pct=take_profit,
        take_profit_pct_final=take_profit_final,
        take_profit_partial_pct=take_profit_partial,
        take_profit_price_ceiling=take_profit_ceiling,
        trailing_take_profit_pct=trailing_take_profit,
    )
    console = BotConsole(verbose=settings.verbose)
    setup_logging(settings.verbose, console=console.console)

    # Validate settings
    try:
        validate_settings(settings)
    except Exception as e:
        console.error(f"Configuration error: {e}")
        raise typer.Exit(code=1)

    # Print banner
    mode = "PAPER" if settings.paper_mode else "LIVE"
    tsl_text = f"{settings.trailing_stop_loss_pct:.1f}%" if settings.trailing_stop_loss_pct else "OFF"
    tsw_text = f"{settings.trailing_stop_win_pct:.1f}%" if settings.trailing_stop_win_pct else "OFF"
    banner_text = (
        f"[bold cyan]Bot:[/bold cyan] {bot}\n"
        f"[bold cyan]Mode:[/bold cyan] {mode}\n"
        f"[bold cyan]Amount:[/bold cyan] {format_usd(settings.trade_amount)}\n"
        f"[bold cyan]Max Position:[/bold cyan] {format_usd(settings.max_position_per_market)}\n"
        f"[bold cyan]Reinvest:[/bold cyan] {settings.profit_reinvest_pct:.0f}% of profits\n"
        f"[bold cyan]Min Edge:[/bold cyan] {settings.min_edge:.2%}\n"
        f"[bold cyan]Decision Threshold:[/bold cyan] {settings.decision_threshold:.2f}\n"
        f"[bold cyan]Trailing Stop Loss:[/bold cyan] {tsl_text}\n"
        f"[bold cyan]Trailing Stop Win:[/bold cyan] {tsw_text}\n"
        f"[bold cyan]Hard Loss Limit:[/bold cyan] {_hard_loss_text(settings)}\n"
        f"[bold cyan]ML Assisted:[/bold cyan] {'YES' if settings.ml_enabled else 'NO'} (weight {settings.ml_weight})\n"
        f"[bold cyan]Risk Rule:[/bold cyan] {_risk_rule_text(settings)}\n"
        f"[bold cyan]Min Balance:[/bold cyan] {_min_balance_text(settings)}\n"
        f"[bold cyan]Take Profit:[/bold cyan] {_take_profit_text(settings)}"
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


def _hard_loss_text(settings: Settings) -> str:
    """Format the hard loss limit for display."""
    parts: list[str] = []
    if settings.hard_loss_limit_pct is not None:
        parts.append(f"{settings.hard_loss_limit_pct:.1f}%")
    if settings.hard_loss_limit_usd is not None:
        parts.append(format_usd(settings.hard_loss_limit_usd))
    return " / ".join(parts) if parts else "OFF"


def _risk_rule_text(settings: Settings) -> str:
    """Format the risk rule for display."""
    if settings.risk_pct is not None:
        return f"{settings.risk_pct:.1f}% of account per trade"
    return "OFF (fixed amount)"


def _min_balance_text(settings: Settings) -> str:
    """Format the min balance floor for display."""
    parts: list[str] = []
    if settings.min_balance is not None:
        parts.append(format_usd(settings.min_balance))
    if settings.min_balance_pct is not None:
        parts.append(f"{settings.min_balance_pct:.1f}% of peak")
    return " / ".join(parts) if parts else "OFF"


def _take_profit_text(settings: Settings) -> str:
    """Format the take-profit settings for display."""
    if settings.take_profit_pct is None:
        return "OFF"
    parts: list[str] = [f"{settings.take_profit_pct:.1f}%"]
    if settings.take_profit_pct_final is not None:
        parts.append(
            f"L2 at {settings.take_profit_pct_final:.1f}% "
            f"(partial {settings.take_profit_partial_pct:.0f}%)"
        )
    if settings.trailing_take_profit_pct is not None:
        parts.append(f"trailing {settings.trailing_take_profit_pct:.1f}%")
    parts.append(f"ceiling {settings.take_profit_price_ceiling:.2f}")
    return ", ".join(parts)

@app.command()
def status() -> None:
    """Show bot status (placeholder)."""
    BotConsole().info("Coming soon")


if __name__ == "__main__":
    app()
