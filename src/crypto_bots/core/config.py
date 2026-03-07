"""Configuration management for crypto trading bots."""

import os
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv
from crypto_bots.core.constants import CLOB_HOST, GAMMA_HOST
from crypto_bots.core.exceptions import ConfigError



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
    heartbeat_interval: float = 5.0
    poll_interval: float = 10.0
    max_position_per_market: float = 5.0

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
    per_position_stop_loss_pct: Optional[float] = 20.0

    # HOLD-signal exit thresholds.  When the signal is HOLD, positions
    # losing more than hold_exit_loss_pct (%) OR with fewer than
    # hold_exit_time_threshold seconds remaining (with any loss) are sold.
    hold_exit_loss_pct: float = 12.0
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
    take_profit_pct: Optional[float] = 15.0
    take_profit_pct_final: Optional[float] = None
    take_profit_partial_pct: float = 50.0
    take_profit_price_ceiling: float = 0.85
    trailing_take_profit_pct: Optional[float] = None

    # Post-take-profit cooldown: seconds to wait before re-entering the
    # same direction after a take-profit exit.  Prevents the pattern of
    # taking profit then immediately re-buying at a worse price.
    tp_cooldown_seconds: float = 0.0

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

    # Volatility regime settings
    vol_regime_lookback_seconds: float = 120.0
    vol_high_threshold: float = 0.003
    vol_low_threshold: float = 0.001

    # Dampening and momentum gate scaling
    dampening_rsi_distance_base: float = 20.0
    dampening_rsi_distance_max: float = 40.0
    momentum_gate_base: float = 0.10

    # Macro trend settings
    macro_trend_weight: float = 0.0
    macro_trend_window: str = "24h"

    # Paper trading simulation parameters
    paper_failure_rate: float = 0.10
    paper_latency_min_ms: int = 200
    paper_latency_max_ms: int = 500
    paper_fee_pct: float = 1.5

    # UI flags
    verbose: bool = False


@dataclass
class EnvSettings:
    """Infrastructure settings loaded from environment (credentials, API hosts).

    Trading parameters are handled by Typer's envvar support in cli.py.
    This dataclass only carries values that have no CLI flags.
    """

    private_key: str = ""
    funder_address: str = ""
    signature_type: int = 2
    chain_id: int = 137
    clob_host: str = "https://clob.polymarket.com"
    gamma_host: str = "https://gamma-api.polymarket.com"
    heartbeat_interval: float = 5.0


def load_env_settings() -> EnvSettings:
    """Load infrastructure settings from environment variables.

    Trading parameters (amounts, stops, take-profit, etc.) are handled
    directly by Typer's ``envvar=`` support in ``cli.py``.  This function
    only loads credentials, API hosts, and infrastructure settings that
    have no corresponding CLI flags.

    Returns:
        EnvSettings with values from environment or defaults.
    """
    # Idempotent — safe to call even if cli.py already called load_dotenv().
    load_dotenv()

    return EnvSettings(
        private_key=os.getenv("PRIVATE_KEY", ""),
        funder_address=os.getenv("FUNDER_ADDRESS", ""),
        signature_type=int(os.getenv("SIGNATURE_TYPE", "2")),
        chain_id=int(os.getenv("CHAIN_ID", "137")),
        clob_host=os.getenv("CLOB_HOST", CLOB_HOST),
        gamma_host=os.getenv("GAMMA_HOST", GAMMA_HOST),
        heartbeat_interval=float(os.getenv("HEARTBEAT_INTERVAL", "5.0")),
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

    # Validate macro trend settings
    if not (0.0 <= settings.macro_trend_weight <= 1.0):
        raise ConfigError(
            f"macro-trend-weight must be between 0 and 1 (got {settings.macro_trend_weight})"
        )
    valid_windows = ["24h", "1w", "2w", "1m"]
    if settings.macro_trend_window not in valid_windows:
        raise ConfigError(
            f"macro-trend-window must be one of {valid_windows} (got '{settings.macro_trend_window}')"
        )
