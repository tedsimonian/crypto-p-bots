"""Constants and enums for crypto-p-bots."""

from enum import Enum


class OrderSide(str, Enum):
    """Order side enumeration."""

    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    """Order type enumeration."""

    GTC = "GTC"  # Good-Til-Cancelled
    GTD = "GTD"  # Good-Til-Date
    FOK = "FOK"  # Fill-Or-Kill
    FAK = "FAK"  # Fill-And-Kill


class SignatureType(int, Enum):
    """Signature type enumeration."""

    EOA = 0  # Externally Owned Account (pays own gas)
    POLY_PROXY = 1  # Magic Link proxy
    GNOSIS_SAFE = 2  # MetaMask/Rabby proxy


class TradingMode(str, Enum):
    """Trading mode enumeration."""

    PAPER = "paper"
    LIVE = "live"


class SignalDirection(str, Enum):
    """Signal direction enumeration."""

    UP = "UP"
    DOWN = "DOWN"
    HOLD = "HOLD"


# API Endpoints
CLOB_HOST = "https://clob.polymarket.com"
GAMMA_HOST = "https://gamma-api.polymarket.com"
DATA_HOST = "https://data-api.polymarket.com"

# Market Configuration
BTC_5MIN_SLUG_PREFIX = "btc-updown-5m-"

# Trading Defaults
DEFAULT_TRADE_AMOUNT = 5.0
DEFAULT_MIN_EDGE = 0.10
DEFAULT_HEARTBEAT_INTERVAL = 5.0
DEFAULT_POLL_INTERVAL = 10.0
