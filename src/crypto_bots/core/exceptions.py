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


