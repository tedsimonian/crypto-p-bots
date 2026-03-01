"""Custom exception classes for crypto-p-bots."""


class BotError(Exception):
    """Base exception for all bot errors."""

    @property
    def user_message(self) -> str:
        """Return a user-friendly message."""
        return str(self)


class ConfigError(BotError):
    """Configuration error."""

    @property
    def user_message(self) -> str:
        """Return a user-friendly message."""
        return f"Configuration error: {self.args[0] if self.args else 'Unknown error'}"


class AuthError(BotError):
    """Authentication error."""

    @property
    def user_message(self) -> str:
        """Return a user-friendly message."""
        return (
            f"Authentication failed: {self.args[0] if self.args else 'Unknown error'}"
        )


class TradingError(BotError):
    """Trading operation error."""

    @property
    def user_message(self) -> str:
        """Return a user-friendly message."""
        return f"Trading operation failed: {self.args[0] if self.args else 'Unknown error'}"


class MarketNotFoundError(BotError):
    """Market not found error."""

    @property
    def user_message(self) -> str:
        """Return a user-friendly message."""
        return "No active market found matching your criteria"


class InsufficientBalanceError(TradingError):
    """Insufficient balance error."""

    @property
    def user_message(self) -> str:
        """Return a user-friendly message."""
        return "Not enough funds to place this trade"


class RateLimitError(BotError):
    """Rate limit error."""

    @property
    def user_message(self) -> str:
        """Return a user-friendly message."""
        return "Too many requests - please slow down"
