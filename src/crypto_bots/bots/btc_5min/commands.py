"""Interactive command system for the BTC 5-min bot.

Captures keystrokes in a background thread (cbreak terminal mode) so the
user can type commands while the Rich Live dashboard is running.  The
current input buffer is exposed for the dashboard to render, and completed
commands (on Enter) are queued for the bot loop to poll each tick.
"""

from __future__ import annotations

import select
import sys
import threading
from queue import Empty, Queue
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from crypto_bots.core.config import Settings
    from crypto_bots.core.console import BotConsole


# ---------------------------------------------------------------------------
# Keyboard input reader (runs alongside Rich Live)
# ---------------------------------------------------------------------------


class CommandInput:
    """Non-blocking keyboard reader using cbreak terminal mode.

    Each printable keypress is appended to an internal buffer (available
    via ``get_buffer()`` for the dashboard).  When Enter is pressed the
    complete line is pushed to a thread-safe queue.
    """

    def __init__(self) -> None:
        self._buffer: str = ""
        self._commands: Queue[str] = Queue()
        self._thread: threading.Thread | None = None
        self._running = False
        self._cli_active = False
        self._old_settings: list[Any] | None = None

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        """Enter cbreak mode and spawn the reader thread."""
        if not sys.stdin.isatty():
            return  # non-interactive (piped input, CI) — skip
        try:
            import termios
            import tty

            self._old_settings = termios.tcgetattr(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno())
        except Exception:
            return  # platform without termios (Windows) — skip
        self._running = True
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Restore terminal and stop the reader thread."""
        self._running = False
        if self._old_settings is not None:
            try:
                import termios

                termios.tcsetattr(
                    sys.stdin.fileno(), termios.TCSADRAIN, self._old_settings
                )
            except Exception:
                pass
            self._old_settings = None

    # -- public API ----------------------------------------------------------

    def get_buffer(self) -> str:
        """Return the current (incomplete) input buffer for display."""
        return self._buffer

    def poll(self) -> str | None:
        """Return the next completed command, or *None*."""
        try:
            return self._commands.get_nowait()
        except Empty:
            return None

    def is_active(self) -> bool:
        """Return True if the CLI is active (accepting text input)."""
        return self._cli_active

    # -- internals -----------------------------------------------------------

    def _read_loop(self) -> None:
        while self._running:
            try:
                ready, _, _ = select.select([sys.stdin], [], [], 0.1)
                if not ready:
                    continue
                ch = sys.stdin.read(1)
                if not ch:
                    continue

                # Navigation keys (only when CLI is inactive)
                if not self._cli_active and not self._buffer:
                    if ch == "1":
                        self._commands.put("_NAV:MAIN")
                        continue
                    elif ch == "2":
                        self._commands.put("_NAV:GRAPH")
                        continue

                if ch in ("\n", "\r"):
                    if not self._cli_active:
                        self._cli_active = True
                        continue

                    line = self._buffer.strip()
                    if line:
                        self._commands.put(line)
                    self._buffer = ""
                    self._cli_active = False
                elif ch == "\x1b":
                    # Escape key: cancel CLI if active
                    if self._cli_active:
                        self._buffer = ""
                        self._cli_active = False
                        continue

                    # Consume escape sequences (arrow keys etc.) so they
                    # don't leak into the buffer.
                    while select.select([sys.stdin], [], [], 0.02)[0]:
                        sys.stdin.read(1)
                elif ch in ("\x7f", "\x08"):  # backspace / delete
                    if self._cli_active:
                        self._buffer = self._buffer[:-1]
                elif ch == "\x03":  # Ctrl+C — let signal handler deal with it
                    import signal as _sig

                    _sig.raise_signal(_sig.SIGINT)
                elif ch.isprintable():
                    if self._cli_active:
                        self._buffer += ch
            except Exception:
                break


# ---------------------------------------------------------------------------
# Settable flags — maps user-facing name → (Settings attr, parser, label)
# ---------------------------------------------------------------------------

_SETTABLE_FLAGS: dict[str, tuple[str, type, str]] = {
    "amount": ("trade_amount", float, "Trade amount"),
    "risk": ("risk_pct", float, "Risk %"),
    "risk-pct": ("risk_pct", float, "Risk %"),
    "min-edge": ("min_edge", float, "Min edge"),
    "edge": ("min_edge", float, "Min edge"),
    "max-position": ("max_position_per_market", float, "Max position"),
    "max-pos": ("max_position_per_market", float, "Max position"),
    "stop-loss": ("trailing_stop_loss_pct", float, "Trailing stop loss %"),
    "stop-win": ("trailing_stop_win_pct", float, "Trailing stop win %"),
    "per-position-stop": ("per_position_stop_loss_pct", float, "Per-position stop %"),
    "pp-stop": ("per_position_stop_loss_pct", float, "Per-position stop %"),
    "poll": ("poll_interval", float, "Poll interval"),
    "poll-interval": ("poll_interval", float, "Poll interval"),
    "min-balance": ("min_balance", float, "Min balance (flat)"),
    "min-balance-pct": ("min_balance_pct", float, "Min balance %"),
    "max-failures": ("max_order_failures", int, "Max order failures"),
    "reinvest": ("profit_reinvest_pct", float, "Reinvest %"),
    "hold-exit-loss": ("hold_exit_loss_pct", float, "HOLD exit loss %"),
    "hold-exit-time": ("hold_exit_time_threshold", int, "HOLD exit time (seconds)"),
    "take-profit": ("take_profit_pct", float, "Take profit %"),
    "tp": ("take_profit_pct", float, "Take profit %"),
    "take-profit-ceiling": ("take_profit_price_ceiling", float, "TP price ceiling"),
    "tp-ceiling": ("take_profit_price_ceiling", float, "TP price ceiling"),
    "take-profit-final": ("take_profit_pct_final", float, "TP level 2 %"),
    "tp-final": ("take_profit_pct_final", float, "TP level 2 %"),
    "take-profit-partial": ("take_profit_partial_pct", float, "TP partial sell %"),
    "tp-partial": ("take_profit_partial_pct", float, "TP partial sell %"),
    "trailing-take-profit": ("trailing_take_profit_pct", float, "Trailing TP %"),
    "trailing-tp": ("trailing_take_profit_pct", float, "Trailing TP %"),
    "tp-cooldown": ("tp_cooldown_seconds", float, "TP cooldown (seconds)"),
}

# Settings attributes that accept None (Optional fields).
# Non-nullable settings like poll_interval, trade_amount, max_order_failures
# must NOT be set to None — doing so would crash the bot loop.
_NULLABLE_ATTRS: set[str] = {
    "risk_pct",
    "trailing_stop_loss_pct",
    "trailing_stop_win_pct",
    "per_position_stop_loss_pct",
    "hard_loss_limit_pct",
    "hard_loss_limit_usd",
    "min_balance",
    "min_balance_pct",
    "take_profit_pct",
    "take_profit_pct_final",
    "trailing_take_profit_pct",
}


# ---------------------------------------------------------------------------
# Command executor
# ---------------------------------------------------------------------------


class CommandExecutor:
    """Parses and executes user commands against a running bot.

    The bot passes itself (or the necessary references) at construction
    time.  Call ``execute(raw_line)`` from the bot loop.
    """

    def __init__(
        self,
        settings: "Settings",
        console: "BotConsole",
        get_positions: Any,  # callable() -> list[Position]
        close_position: Any,  # callable(Position) -> None
        close_all_positions: Any,  # callable() -> None
        request_shutdown: Any,  # callable() -> None
    ) -> None:
        self.settings = settings
        self.console = console
        self._get_positions = get_positions
        self._close_position = close_position
        self._close_all = close_all_positions
        self._request_shutdown = request_shutdown

    # -- public API ----------------------------------------------------------

    def execute(self, raw: str) -> None:
        """Parse and execute a single command string."""
        parts = raw.strip().split()
        if not parts:
            return
        cmd = parts[0].lower()
        args = parts[1:]

        try:
            if cmd == "help":
                self._cmd_help()
            elif cmd == "close":
                self._cmd_close(args)
            elif cmd == "set":
                self._cmd_set(args)
            elif cmd == "shutdown":
                self._cmd_shutdown()
            elif cmd == "status":
                self._cmd_status()
            else:
                self.console.warning(
                    f"Unknown command: '{cmd}'. Type 'help' for options."
                )
        except Exception as exc:
            self.console.error(f"Command failed: {exc}")

    # -- commands ------------------------------------------------------------

    def _cmd_help(self) -> None:
        lines = [
            "close <id>        — Close position by ID (shown in Positions table)",
            "close all         — Close all open positions",
            "set <flag> <val>  — Change a setting (see 'set help')",
            "shutdown          — Close all positions and stop the bot",
            "status            — Show current settings summary",
            "help              — Show this message",
        ]
        for line in lines:
            self.console.info(line)

    def _cmd_close(self, args: list[str]) -> None:
        if not args:
            self.console.warning("Usage: close <id> or close all")
            return

        if args[0].lower() == "all":
            self._close_all()
            self.console.success("Closed all positions")
            return

        # Close by numeric ID
        try:
            pos_id = int(args[0])
        except ValueError:
            self.console.warning(
                f"Invalid position ID: '{args[0]}'. Use a number or 'all'."
            )
            return

        positions = self._get_positions()
        if not positions:
            self.console.warning("No open positions to close.")
            return
        if pos_id < 1 or pos_id > len(positions):
            self.console.warning(
                f"Position #{pos_id} not found. Valid IDs: 1-{len(positions)}"
            )
            return

        pos = positions[pos_id - 1]
        self._close_position(pos)
        self.console.success(
            f"Closed position #{pos_id} ({pos.direction} — {pos.size:.1f} shares)"
        )

    def _cmd_set(self, args: list[str]) -> None:
        if not args or args[0].lower() == "help":
            self.console.info("Settable flags:")
            seen: set[str] = set()
            for name, (attr, _, label) in _SETTABLE_FLAGS.items():
                if attr in seen:
                    continue
                seen.add(attr)
                current = getattr(self.settings, attr, "?")
                self.console.info(f"  {name:18s} = {current}  ({label})")
            return

        if len(args) < 2:
            self.console.warning("Usage: set <flag> <value>")
            return

        flag = args[0].lower()
        raw_value = args[1]

        if flag not in _SETTABLE_FLAGS:
            self.console.warning(
                f"Unknown flag: '{flag}'. Type 'set help' for available flags."
            )
            return

        attr, typ, label = _SETTABLE_FLAGS[flag]
        try:
            # Support "off" / "none" to disable optional float settings.
            # Non-nullable settings (poll, amount, max-failures, etc.) reject None
            # to prevent TypeError crashes in the bot loop.
            if raw_value.lower() in ("off", "none", "disable"):
                if attr not in _NULLABLE_ATTRS:
                    self.console.warning(
                        f"'{flag}' cannot be disabled — it requires a {typ.__name__} value."
                    )
                    return
                value = None
            else:
                value = typ(raw_value)
        except (ValueError, TypeError):
            self.console.warning(
                f"Invalid value '{raw_value}' for {flag} (expected {typ.__name__})"
            )
            return

        old_value = getattr(self.settings, attr)
        setattr(self.settings, attr, value)
        self.console.success(f"{label}: {old_value} → {value}")

    def _cmd_shutdown(self) -> None:
        self.console.warning("Closing all positions and shutting down...")
        self._close_all()
        self._request_shutdown()

    def _cmd_status(self) -> None:
        s = self.settings
        lines = [
            f"Risk: {s.risk_pct}%/trade"
            if s.risk_pct
            else f"Amount: ${s.trade_amount:.2f}",
            f"Min edge: {s.min_edge:.2%}",
            f"Max position: ${s.max_position_per_market:.2f}",
            f"Stop loss: {s.trailing_stop_loss_pct}%"
            if s.trailing_stop_loss_pct
            else "Stop loss: OFF",
            f"Stop win: {s.trailing_stop_win_pct}%"
            if s.trailing_stop_win_pct
            else "Stop win: OFF",
            f"Per-position stop: {s.per_position_stop_loss_pct}%"
            if s.per_position_stop_loss_pct
            else "Per-position stop: OFF",
            f"HOLD exit loss: {s.hold_exit_loss_pct:.1f}%",
            f"HOLD exit time: {s.hold_exit_time_threshold}s",
            f"Poll: {s.poll_interval:.1f}s",
            f"Max failures: {s.max_order_failures}",
            f"Reinvest: {s.profit_reinvest_pct:.0f}%",
            f"Take profit: {s.take_profit_pct}%"
            if s.take_profit_pct
            else "Take profit: OFF",
            f"TP level 2: {s.take_profit_pct_final}%"
            if s.take_profit_pct_final
            else "TP level 2: OFF",
            f"TP partial: {s.take_profit_partial_pct:.0f}%",
            f"TP ceiling: {s.take_profit_price_ceiling:.2f}",
            f"Trailing TP: {s.trailing_take_profit_pct}%"
            if s.trailing_take_profit_pct
            else "Trailing TP: OFF",
            f"TP cooldown: {s.tp_cooldown_seconds:.0f}s",
        ]
        for line in lines:
            self.console.info(line)
