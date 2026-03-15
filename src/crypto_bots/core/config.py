"""Configuration management for crypto trading bots."""

import os
from dataclasses import dataclass
from typing import Any, Optional

from dotenv import load_dotenv

from crypto_bots.core.constants import CLOB_HOST, GAMMA_HOST
from crypto_bots.core.exceptions import ConfigError


# ---------------------------------------------------------------------------
# Env-var helpers
# ---------------------------------------------------------------------------


def _env_float(key: str, default: float) -> float:
    """Read a float from an environment variable, falling back to *default*."""
    return float(os.getenv(key, str(default)))


def _env_optional_float(key: str) -> Optional[float]:
    """Read an optional float — returns ``None`` when the var is unset."""
    val = os.getenv(key)
    return float(val) if val is not None else None


def _env_int(key: str, default: int) -> int:
    """Read an int from an environment variable, falling back to *default*."""
    return int(os.getenv(key, str(default)))


# ---------------------------------------------------------------------------
# Settings dataclass
# ---------------------------------------------------------------------------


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

    # ── CLI-settable parameters ──────────────────────────────────────
    paper_mode: bool = True
    verbose: bool = False

    # Position sizing (risk-pct is the primary sizing method)
    risk_pct: Optional[float] = 2.0
    trade_amount: float = 1.0  # acts as minimum position size
    max_position_per_market: float = 100.0
    min_balance_pct: Optional[float] = 50.0

    # Take-profit & stop-loss
    take_profit_pct: Optional[float] = 15.0
    trailing_take_profit_pct: Optional[float] = None
    trailing_stop_loss_pct: Optional[float] = None

    # ── Env-only trading parameters ──────────────────────────────────
    min_edge: float = 0.10
    heartbeat_interval: float = 5.0
    poll_interval: float = 10.0
    max_order_failures: int = 5

    # ── Internal defaults (not configurable — used by bot logic) ─────
    profit_reinvest_pct: float = 70.0
    trailing_stop_win_pct: Optional[float] = None
    hard_loss_limit_pct: Optional[float] = None
    hard_loss_limit_usd: Optional[float] = None
    per_position_stop_loss_pct: Optional[float] = 20.0
    hold_exit_loss_pct: float = 12.0
    hold_exit_time_threshold: int = 120
    take_profit_pct_final: Optional[float] = None
    take_profit_partial_pct: float = 50.0
    take_profit_price_ceiling: float = 0.85
    tp_cooldown_seconds: float = 0.0
    min_balance: Optional[float] = None

    # ── Strategy tuning (env-configurable) ───────────────────────────
    vol_regime_lookback_seconds: float = 120.0
    vol_high_threshold: float = 0.003
    vol_low_threshold: float = 0.001
    dampening_rsi_distance_base: float = 20.0
    dampening_rsi_distance_max: float = 40.0
    momentum_gate_base: float = 0.10

    # ── Paper trading simulation (env-configurable) ──────────────────
    paper_failure_rate: float = 0.10
    paper_latency_min_ms: int = 200
    paper_latency_max_ms: int = 500
    paper_fee_pct: float = 1.5


# ---------------------------------------------------------------------------
# Env loading
# ---------------------------------------------------------------------------


def load_all_env_settings() -> dict[str, Any]:
    """Load all settings from environment variables.

    Returns a ``dict`` of keyword arguments for :class:`Settings`.  Only
    keys whose environment variable is **explicitly set** are included,
    allowing ``Settings`` dataclass defaults to apply for anything not
    configured in the environment.

    The 10 CLI-controlled parameters are **not** loaded here — Typer's
    ``envvar=`` handles them.  This function covers everything else:
    infrastructure, env-only trading params, strategy tuning, and paper-
    trading simulation.
    """
    load_dotenv()

    kwargs: dict[str, Any] = {
        # Infrastructure — always loaded (credentials, API hosts)
        "private_key": os.getenv("PRIVATE_KEY", ""),
        "funder_address": os.getenv("FUNDER_ADDRESS", ""),
        "signature_type": _env_int("SIGNATURE_TYPE", 2),
        "chain_id": _env_int("CHAIN_ID", 137),
        "clob_host": os.getenv("CLOB_HOST", CLOB_HOST),
        "gamma_host": os.getenv("GAMMA_HOST", GAMMA_HOST),
    }

    # All other settings — only override when the env var is explicitly set
    # so that Settings defaults are preserved otherwise.
    _env_overrides: list[tuple[str, str, type]] = [
        ("HEARTBEAT_INTERVAL", "heartbeat_interval", float),
        ("POLL_INTERVAL", "poll_interval", float),
        ("MIN_EDGE", "min_edge", float),
        ("MAX_ORDER_FAILURES", "max_order_failures", int),
        ("VOL_REGIME_LOOKBACK_SECONDS", "vol_regime_lookback_seconds", float),
        ("VOL_HIGH_THRESHOLD", "vol_high_threshold", float),
        ("VOL_LOW_THRESHOLD", "vol_low_threshold", float),
        ("DAMPENING_RSI_DISTANCE_BASE", "dampening_rsi_distance_base", float),
        ("DAMPENING_RSI_DISTANCE_MAX", "dampening_rsi_distance_max", float),
        ("MOMENTUM_GATE_BASE", "momentum_gate_base", float),
        # Paper trading simulation (was hardcoded)
        ("PAPER_FAILURE_RATE", "paper_failure_rate", float),
        ("PAPER_LATENCY_MIN_MS", "paper_latency_min_ms", int),
        ("PAPER_LATENCY_MAX_MS", "paper_latency_max_ms", int),
        ("PAPER_FEE_PCT", "paper_fee_pct", float),
    ]

    for env_key, attr, typ in _env_overrides:
        val = os.getenv(env_key)
        if val is not None:
            kwargs[attr] = typ(val)

    return kwargs


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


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

    # Validate risk percentage
    if settings.risk_pct is not None:
        if not (0.0 < settings.risk_pct <= 100.0):
            raise ConfigError(
                f"risk must be between 0 and 100 (got {settings.risk_pct})"
            )

    # Validate position sizing
    if settings.trade_amount <= 0.0:
        raise ConfigError(
            f"min-position must be greater than 0 (got {settings.trade_amount})"
        )
    if settings.max_position_per_market <= 0.0:
        raise ConfigError(
            f"max-position must be greater than 0 (got {settings.max_position_per_market})"
        )
    if settings.trade_amount > settings.max_position_per_market:
        raise ConfigError(
            f"min-position ({settings.trade_amount}) must be <= "
            f"max-position ({settings.max_position_per_market})"
        )

    if settings.trailing_stop_loss_pct is not None:
        if not (0.0 < settings.trailing_stop_loss_pct <= 100.0):
            raise ConfigError(
                f"trailing-sl must be between 0 and 100 (got {settings.trailing_stop_loss_pct})"
            )

    if settings.min_balance_pct is not None:
        if not (0.0 < settings.min_balance_pct <= 100.0):
            raise ConfigError(
                f"min-balance must be between 0 and 100 (got {settings.min_balance_pct})"
            )

    if settings.trailing_take_profit_pct is not None:
        if not (0.0 < settings.trailing_take_profit_pct <= 100.0):
            raise ConfigError(
                f"trailing-tp must be between 0 and 100 "
                f"(got {settings.trailing_take_profit_pct})"
            )
