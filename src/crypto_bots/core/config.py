"""Configuration management for crypto trading bots."""

import os
from dataclasses import dataclass, field
from typing import Optional

from dotenv import load_dotenv


class ConfigError(Exception):
    """Raised when configuration validation fails."""

    pass


@dataclass
class Settings:
    """Application settings loaded from environment variables."""

    # Polymarket credentials
    private_key: str = ""
    funder_address: str = ""
    signature_type: int = 2  # GNOSIS_SAFE
    chain_id: int = 137  # Polygon mainnet

    # API hosts
    clob_host: str = "https://clob.polymarket.com"
    gamma_host: str = "https://gamma-api.polymarket.com"

    # Trading parameters
    paper_mode: bool = True
    trade_amount: float = 1.0
    min_edge: float = 0.10
    decision_threshold: float = 0.30
    heartbeat_interval: float = 5.0
    poll_interval: float = 10.0
    max_position_per_market: float = 5.0
    
    # ML parameters
    ml_enabled: bool = True
    ml_weight: float = 0.20
    ml_window_size: int = 500
    ml_warmup: int = 200

    # Trailing stop parameters (percentage, e.g. 10.0 = 10%)
    # None means disabled.
    trailing_stop_loss_pct: Optional[float] = None
    trailing_stop_win_pct: Optional[float] = None

    # Hard loss limit: once cumulative losses reach this threshold the bot
    # shuts down immediately.  Specify as a percentage of starting capital
    # (e.g. 50.0 = stop after losing 50%) or as a flat USD amount.
    # None means disabled.
    hard_loss_limit_pct: Optional[float] = None
    hard_loss_limit_usd: Optional[float] = None

    # Dynamic risk sizing (X% rule).  When set, each trade risks this
    # percentage of the current account balance instead of a fixed amount.
    # e.g. 2.0 = risk 2% of balance per trade.  None means disabled
    # (fixed trade_amount is used instead).
    risk_pct: Optional[float] = None

    # Per-position stop loss: sell any single position that has lost more
    # than this percentage from entry price.  None means disabled.
    per_position_stop_loss_pct: Optional[float] = None

    # HOLD-signal exit thresholds.  When the signal is HOLD, positions
    # losing more than hold_exit_loss_pct (%) OR with fewer than
    # hold_exit_time_threshold seconds remaining (with any loss) are sold.
    hold_exit_loss_pct: float = 5.0
    hold_exit_time_threshold: int = 120

    # Take-profit settings.
    #  Level 1: sell take_profit_partial_pct% of position when profit
    #           exceeds take_profit_pct (%).
    #  Level 2: sell remaining when profit exceeds take_profit_pct_final (%).
    #           If take_profit_pct_final is None, level 1 sells 100%.
    #  Ceiling: sell ALL if token price >= take_profit_price_ceiling
    #           (asymmetric risk/reward near $1.00).
    #  Trailing: if trailing_take_profit_pct is set, the final level does
    #           NOT sell immediately — instead it trails the peak profit and
    #           sells when profit drops trailing_take_profit_pct percentage
    #           points from the peak.
    #  In the last 150 seconds, profit thresholds are halved to lock in
    #  smaller gains before the window closes.  None means disabled.
    take_profit_pct: Optional[float] = None
    take_profit_pct_final: Optional[float] = None
    take_profit_partial_pct: float = 50.0
    take_profit_price_ceiling: float = 0.85
    trailing_take_profit_pct: Optional[float] = None

    # Minimum balance floor.  If the account balance falls to or below
    # this value the bot shuts down to preserve remaining capital.
    # Flat USD (min_balance) or percentage of peak balance (min_balance_pct).
    # When min_balance_pct is used, the floor rises as the account grows
    # (high-water mark).  Both can be set; whichever yields the higher
    # floor wins.  None means disabled.
    min_balance: Optional[float] = None
    min_balance_pct: Optional[float] = None

    # Profit reinvestment: what % of net profits can be added to max position.
    # e.g. 70.0 means if the bot earned $2 profit, max position grows by $1.40.
    profit_reinvest_pct: float = 70.0

    # Maximum consecutive order failures before skipping a market.
    # Default 5.  Increase for flaky connections, decrease to fail fast.
    max_order_failures: int = 5

    # UI flags
    verbose: bool = False


def _parse_bool(value: str) -> bool:
    """Parse string to boolean."""
    if value.lower() in ("true", "1", "yes"):
        return True
    elif value.lower() in ("false", "0", "no"):
        return False
    else:
        raise ValueError(f"Cannot parse '{value}' as boolean")


def load_settings() -> Settings:
    """Load settings from environment variables and .env file.

    Returns:
        Settings instance with values from environment or defaults.
    """
    load_dotenv()

    # Read environment variables
    private_key = os.getenv("PRIVATE_KEY", "")
    funder_address = os.getenv("FUNDER_ADDRESS", "")
    signature_type = int(os.getenv("SIGNATURE_TYPE", "2"))
    chain_id = int(os.getenv("CHAIN_ID", "137"))

    clob_host = os.getenv("CLOB_HOST", "https://clob.polymarket.com")
    gamma_host = os.getenv("GAMMA_HOST", "https://gamma-api.polymarket.com")

    paper_mode_str = os.getenv("PAPER_MODE", "true")
    paper_mode = _parse_bool(paper_mode_str)

    trade_amount = float(os.getenv("TRADE_AMOUNT", "1.0"))
    min_edge = float(os.getenv("MIN_EDGE", "0.10"))
    heartbeat_interval = float(os.getenv("HEARTBEAT_INTERVAL", "5.0"))
    poll_interval = float(os.getenv("POLL_INTERVAL", "10.0"))
    max_position_per_market = float(os.getenv("MAX_POSITION_PER_MARKET", "5.0"))
    decision_threshold = float(os.getenv("DECISION_THRESHOLD", "0.30"))
    
    ml_enabled = _parse_bool(os.getenv("ML_ENABLED", "true"))
    ml_weight = float(os.getenv("ML_WEIGHT", "0.20"))
    ml_window_size = int(os.getenv("ML_WINDOW_SIZE", "500"))
    ml_warmup = int(os.getenv("ML_WARMUP", "200"))

    verbose_str = os.getenv("VERBOSE", "false")
    verbose = _parse_bool(verbose_str)

    # Trailing stops from environment (rarely used; CLI flags are primary)
    tsl_raw = os.getenv("TRAILING_STOP_LOSS_PCT")
    trailing_stop_loss_pct = float(tsl_raw) if tsl_raw else None
    tsw_raw = os.getenv("TRAILING_STOP_WIN_PCT")
    trailing_stop_win_pct = float(tsw_raw) if tsw_raw else None

    # Hard loss limits from environment (rarely used; CLI flags are primary)
    hl_pct_raw = os.getenv("HARD_LOSS_LIMIT_PCT")
    hard_loss_limit_pct = float(hl_pct_raw) if hl_pct_raw else None
    hl_usd_raw = os.getenv("HARD_LOSS_LIMIT_USD")
    hard_loss_limit_usd = float(hl_usd_raw) if hl_usd_raw else None

    # Dynamic risk sizing from environment
    risk_pct_raw = os.getenv("RISK_PCT")
    risk_pct = float(risk_pct_raw) if risk_pct_raw else None
    min_balance_raw = os.getenv("MIN_BALANCE")
    min_balance_pct_raw = os.getenv("MIN_BALANCE_PCT")
    min_balance_pct = float(min_balance_pct_raw) if min_balance_pct_raw else None
    min_balance = float(min_balance_raw) if min_balance_raw else None

    max_order_failures_raw = os.getenv("MAX_ORDER_FAILURES")
    max_order_failures = int(max_order_failures_raw) if max_order_failures_raw else 5

    # Per-position stop loss from environment
    pp_sl_raw = os.getenv("PER_POSITION_STOP_LOSS_PCT")
    per_position_stop_loss_pct = float(pp_sl_raw) if pp_sl_raw else None
    hold_exit_loss_pct = float(os.getenv("HOLD_EXIT_LOSS_PCT", "5.0"))
    hold_exit_time_threshold = int(os.getenv("HOLD_EXIT_TIME_THRESHOLD", "120"))

    # Take-profit from environment
    tp_pct_raw = os.getenv("TAKE_PROFIT_PCT")
    take_profit_pct = float(tp_pct_raw) if tp_pct_raw else None
    tp_final_raw = os.getenv("TAKE_PROFIT_PCT_FINAL")
    take_profit_pct_final = float(tp_final_raw) if tp_final_raw else None
    take_profit_partial_pct = float(os.getenv("TAKE_PROFIT_PARTIAL_PCT", "50.0"))
    take_profit_price_ceiling = float(os.getenv("TAKE_PROFIT_PRICE_CEILING", "0.85"))
    trailing_tp_raw = os.getenv("TRAILING_TAKE_PROFIT_PCT")
    trailing_take_profit_pct = float(trailing_tp_raw) if trailing_tp_raw else None

    return Settings(
        private_key=private_key,
        funder_address=funder_address,
        signature_type=signature_type,
        chain_id=chain_id,
        clob_host=clob_host,
        gamma_host=gamma_host,
        paper_mode=paper_mode,
        trade_amount=trade_amount,
        min_edge=min_edge,
        heartbeat_interval=heartbeat_interval,
        poll_interval=poll_interval,
        max_position_per_market=max_position_per_market,
        decision_threshold=decision_threshold,
        ml_enabled=ml_enabled,
        ml_weight=ml_weight,
        ml_window_size=ml_window_size,
        ml_warmup=ml_warmup,
        trailing_stop_loss_pct=trailing_stop_loss_pct,
        trailing_stop_win_pct=trailing_stop_win_pct,
        verbose=verbose,
        hard_loss_limit_pct=hard_loss_limit_pct,
        hard_loss_limit_usd=hard_loss_limit_usd,
        risk_pct=risk_pct,
        min_balance=min_balance,
        min_balance_pct=min_balance_pct,
        max_order_failures=max_order_failures,
        per_position_stop_loss_pct=per_position_stop_loss_pct,
        hold_exit_loss_pct=hold_exit_loss_pct,
        hold_exit_time_threshold=hold_exit_time_threshold,
        take_profit_pct=take_profit_pct,
        take_profit_pct_final=take_profit_pct_final,
        take_profit_partial_pct=take_profit_partial_pct,
        take_profit_price_ceiling=take_profit_price_ceiling,
        trailing_take_profit_pct=trailing_take_profit_pct,
    )


def validate_settings(settings: Settings) -> None:
    """Validate settings for consistency.

    Args:
        settings: Settings instance to validate.

    Raises:
        ConfigError: If validation fails.
    """
    if not settings.paper_mode:
        if not settings.private_key:
            raise ConfigError(
                "PRIVATE_KEY environment variable is required when paper_mode is False"
            )
        if not settings.funder_address:
            raise ConfigError(
                "FUNDER_ADDRESS environment variable is required when paper_mode is False"
            )

    # Validate trailing stop percentages
    if settings.trailing_stop_loss_pct is not None:
        if not (0.0 < settings.trailing_stop_loss_pct <= 100.0):
            raise ConfigError(
                f"trailing-stop-loss must be between 0 and 100 (got {settings.trailing_stop_loss_pct})"
            )
    if settings.trailing_stop_win_pct is not None:
        if not (0.0 < settings.trailing_stop_win_pct <= 100.0):
            raise ConfigError(
                f"trailing-stop-win must be between 0 and 100 (got {settings.trailing_stop_win_pct})"
            )

    # Validate hard loss limits
    if settings.hard_loss_limit_pct is not None:
        if not (0.0 < settings.hard_loss_limit_pct <= 100.0):
            raise ConfigError(
                f"hard-loss-pct must be between 0 and 100 (got {settings.hard_loss_limit_pct})"
            )
    if settings.hard_loss_limit_usd is not None:
        if settings.hard_loss_limit_usd <= 0.0:
            raise ConfigError(
                f"hard-loss-usd must be greater than 0 (got {settings.hard_loss_limit_usd})"
            )

    # Validate risk percentage
    if settings.risk_pct is not None:
        if not (0.0 < settings.risk_pct <= 100.0):
            raise ConfigError(
                f"risk-pct must be between 0 and 100 (got {settings.risk_pct})"
            )

    # Validate minimum balance
    if settings.min_balance is not None:
        if settings.min_balance < 0.0:
            raise ConfigError(
                f"min-balance must be >= 0 (got {settings.min_balance})"
            )
    if settings.min_balance_pct is not None:
        if not (0.0 < settings.min_balance_pct <= 100.0):
            raise ConfigError(
                f"min-balance-pct must be between 0 and 100 (got {settings.min_balance_pct})"
            )

    # Validate per-position stop loss
    if settings.per_position_stop_loss_pct is not None:
        if not (0.0 < settings.per_position_stop_loss_pct <= 100.0):
            raise ConfigError(
                f"per-position-stop-loss must be between 0 and 100 "
                f"(got {settings.per_position_stop_loss_pct})"
            )
    if not (0.0 < settings.hold_exit_loss_pct <= 100.0):
        raise ConfigError(
            f"hold-exit-loss-pct must be between 0 and 100 "
            f"(got {settings.hold_exit_loss_pct})"
        )
    if settings.hold_exit_time_threshold <= 0:
        raise ConfigError(
            f"hold-exit-time-threshold must be > 0 "
            f"(got {settings.hold_exit_time_threshold})"
        )

    # Validate take-profit settings
    if settings.take_profit_pct is not None:
        if not (0.0 < settings.take_profit_pct <= 100.0):
            raise ConfigError(
                f"take-profit-pct must be between 0 and 100 "
                f"(got {settings.take_profit_pct})"
            )
    if not (0.0 < settings.take_profit_price_ceiling <= 1.0):
        raise ConfigError(
            f"take-profit-price-ceiling must be between 0 and 1 "
            f"(got {settings.take_profit_price_ceiling})"
        )
    if settings.take_profit_pct_final is not None:
        if not (0.0 < settings.take_profit_pct_final <= 100.0):
            raise ConfigError(
                f"take-profit-pct-final must be between 0 and 100 "
                f"(got {settings.take_profit_pct_final})"
            )
        if (
            settings.take_profit_pct is not None
            and settings.take_profit_pct_final <= settings.take_profit_pct
        ):
            raise ConfigError(
                f"take-profit-pct-final ({settings.take_profit_pct_final}) must be "
                f"greater than take-profit-pct ({settings.take_profit_pct})"
            )
    if not (0.0 < settings.take_profit_partial_pct < 100.0):
        raise ConfigError(
            f"take-profit-partial-pct must be between 0 and 100 exclusive "
            f"(got {settings.take_profit_partial_pct})"
        )
    if settings.trailing_take_profit_pct is not None:
        if not (0.0 < settings.trailing_take_profit_pct <= 100.0):
            raise ConfigError(
                f"trailing-take-profit-pct must be between 0 and 100 "
                f"(got {settings.trailing_take_profit_pct})"
            )
