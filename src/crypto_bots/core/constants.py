"""Constants and enums for crypto-p-bots."""

from enum import Enum


class OrderType(str, Enum):
    """Order type enumeration."""

    GTC = "GTC"  # Good-Til-Cancelled
    GTD = "GTD"  # Good-Til-Date
    FOK = "FOK"  # Fill-Or-Kill
    FAK = "FAK"  # Fill-And-Kill


# API Endpoints
CLOB_HOST = "https://clob.polymarket.com"
GAMMA_HOST = "https://gamma-api.polymarket.com"

# Market Configuration
BTC_5MIN_SLUG_PREFIX = "btc-updown-5m-"
