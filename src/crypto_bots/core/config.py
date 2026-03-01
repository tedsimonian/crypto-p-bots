"""Configuration management for crypto trading bots."""

import os
from dataclasses import dataclass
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
    trade_amount: float = 5.0
    min_edge: float = 0.10
    heartbeat_interval: float = 5.0
    poll_interval: float = 10.0
    max_position_per_market: float = 50.0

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

    trade_amount = float(os.getenv("TRADE_AMOUNT", "5.0"))
    min_edge = float(os.getenv("MIN_EDGE", "0.10"))
    heartbeat_interval = float(os.getenv("HEARTBEAT_INTERVAL", "5.0"))
    poll_interval = float(os.getenv("POLL_INTERVAL", "10.0"))
    max_position_per_market = float(os.getenv("MAX_POSITION_PER_MARKET", "50.0"))

    verbose_str = os.getenv("VERBOSE", "false")
    verbose = _parse_bool(verbose_str)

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
        verbose=verbose,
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
