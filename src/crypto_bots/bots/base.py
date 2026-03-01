"""Abstract base class for crypto trading bots using template method pattern."""

import signal
import threading
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from crypto_bots.core.config import Settings
    from crypto_bots.core.console import BotConsole


class BaseBot(ABC):
    """Abstract base class for trading bots with graceful shutdown handling.

    Uses the template method pattern:
    - start() is the concrete template method that orchestrates the lifecycle
    - setup(), run_loop(), shutdown() are abstract hooks for subclasses to implement
    """

    def __init__(self, settings: "Settings", console: "BotConsole") -> None:
        """Initialize the bot with settings and console.

        Args:
            settings: Application settings
            console: Bot console for logging
        """
        self.settings = settings
        self.console = console
        self._shutdown_event = threading.Event()

    def start(self) -> None:
        """Template method: orchestrates bot lifecycle with signal handling.

        Lifecycle:
        1. Register signal handlers for graceful shutdown
        2. Call setup() hook for subclass initialization
        3. Call run_loop() hook for main execution
        4. Call shutdown() hook for cleanup
        """
        # Register signal handlers for graceful shutdown
        signal.signal(signal.SIGINT, self._handle_interrupt)
        signal.signal(signal.SIGTERM, self._handle_interrupt)

        # Execute lifecycle hooks
        self.setup()
        self.run_loop()
        self.shutdown()

    @abstractmethod
    def setup(self) -> None:
        """Initialize bot resources (connections, state, etc).

        Subclasses must implement this to set up any required resources
        before the main loop starts.
        """
        pass

    @abstractmethod
    def run_loop(self) -> None:
        """Main execution loop.

        Subclasses must implement this. Should check is_running property
        to detect shutdown signals and exit gracefully.
        """
        pass

    @abstractmethod
    def shutdown(self) -> None:
        """Clean up bot resources.

        Subclasses must implement this to release connections, save state, etc.
        """
        pass

    def _handle_interrupt(self, signum: int, frame) -> None:
        """Handle SIGINT (Ctrl+C) and SIGTERM signals.

        Args:
            signum: Signal number
            frame: Current stack frame
        """
        self.console.warning("Shutting down gracefully...")
        self._shutdown_event.set()

    @property
    def is_running(self) -> bool:
        """Check if bot should continue running.

        Returns:
            True if bot should continue, False if shutdown was signaled
        """
        return not self._shutdown_event.is_set()
