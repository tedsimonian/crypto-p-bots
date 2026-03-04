"""Shared utility functions for crypto-p-bots."""

from typing import Any


def safe_float(value: Any) -> float:
    """Convert a value to float, returning 0.0 on failure.

    Args:
        value: Any value to convert (typically str, int, float, or None).

    Returns:
        The float value, or 0.0 if conversion fails.
    """
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
