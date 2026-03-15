"""SQLite trade logger for detailed post-session analysis.

Each bot type gets its own set of tables (prefixed by bot name).
All sessions append to the same DB file so historical data accumulates.
"""

import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional


class TradeLogger:
    """Thread-safe SQLite logger that records every aspect of trading sessions.

    Tables are prefixed with ``bot_prefix`` so each bot type (btc_5min, etc.)
    keeps its own isolated data within the shared database.
    """

    def __init__(
        self,
        bot_prefix: str = "btc5min",
        db_dir: str = "trade_logs",
        paper_mode: bool = True,
    ) -> None:
        self._prefix = bot_prefix
        db_path = Path(db_dir)
        db_path.mkdir(parents=True, exist_ok=True)
        db_name = "trades_paper.db" if paper_mode else "trades_live.db"
        self._db_file = db_path / db_name
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self._db_file), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._create_tables()
        self._migrate_tables()
        self._session_id: Optional[int] = None
        self._current_market_id: Optional[int] = None
        self._last_tick_id: Optional[int] = None

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _t(self, name: str) -> str:
        """Return prefixed table name."""
        return f"{self._prefix}_{name}"

    def _create_tables(self) -> None:
        self._conn.executescript(
            f"""
            CREATE TABLE IF NOT EXISTS {self._t("sessions")} (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at      TEXT    NOT NULL,
                ended_at        TEXT,
                paper_mode      INTEGER NOT NULL,
                trade_amount    REAL,
                max_position    REAL,
                min_edge        REAL,
                take_profit_pct REAL,
                take_profit_ceiling REAL,
                stop_loss_pct   REAL,
                hold_exit_loss_pct REAL,
                starting_balance REAL,
                ending_balance  REAL,
                total_pnl       REAL,
                total_trades    INTEGER DEFAULT 0,
                win_rate        REAL
            );

            CREATE TABLE IF NOT EXISTS {self._t("markets")} (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id      INTEGER NOT NULL,
                slug            TEXT    NOT NULL,
                question        TEXT,
                beat_price      REAL,
                start_time      TEXT,
                end_time        TEXT,
                outcome         TEXT,
                market_pnl      REAL    DEFAULT 0.0,
                trades_count    INTEGER DEFAULT 0,
                skipped         INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS {self._t("ticks")} (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                market_id         INTEGER NOT NULL,
                timestamp         TEXT    NOT NULL,
                seconds_remaining INTEGER,
                btc_price         REAL,
                btc_rsi           REAL,
                btc_roc           REAL,
                btc_ema_short     REAL,
                btc_ema_long      REAL,
                up_price          REAL,
                down_price        REAL,
                ob_imbalance      REAL,
                ob_spread         REAL,
                ob_midpoint       REAL,
                value_signal      REAL,
                orderbook_signal  REAL,
                momentum_signal   REAL,
                odds_signal       REAL,
                combined_score    REAL,
                position_factor   REAL,
                threshold         REAL,
                phase             TEXT,
                action            TEXT,
                edge              REAL,
                reason            TEXT,
                bid_depth         REAL,
                ask_depth         REAL,
                pressure_ratio    REAL,
                balance           REAL,
                position_exposure REAL,
                realized_vol_60s  REAL,
                realized_vol_300s REAL,
                vol_regime        TEXT
            );

            CREATE TABLE IF NOT EXISTS {self._t("orderbook_snapshots")} (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                tick_id           INTEGER NOT NULL,
                level             INTEGER NOT NULL,
                bid_price         REAL    NOT NULL,
                bid_size          REAL    NOT NULL,
                ask_price         REAL    NOT NULL,
                ask_size          REAL    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS {self._t("btc_ticks")} (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                market_id         INTEGER NOT NULL,
                timestamp         TEXT    NOT NULL,
                price             REAL    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS {self._t("execution_events")} (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_id          INTEGER NOT NULL,
                decision_price    REAL,
                fill_price        REAL    NOT NULL,
                latency_ms        INTEGER,
                status            TEXT    NOT NULL,
                attempt_number    INTEGER,
                error_message     TEXT
            );

            CREATE TABLE IF NOT EXISTS {self._t("trades")} (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                market_id       INTEGER NOT NULL,
                tick_id         INTEGER,
                timestamp       TEXT    NOT NULL,
                action          TEXT    NOT NULL,
                direction       TEXT    NOT NULL,
                shares          REAL    NOT NULL,
                price           REAL    NOT NULL,
                cost            REAL    NOT NULL,
                pnl             REAL,
                balance_after   REAL,
                exit_reason     TEXT,
                entry_price     REAL,
                btc_price       REAL,
                rsi             REAL,
                signal_score    REAL,
                phase           TEXT,
                signal_bucket   TEXT,
                decision_price  REAL,
                slippage_pct    REAL
            );
            """
        )

    def _migrate_tables(self) -> None:
        """Add missing columns to existing tables (forward-only schema migration).

        ``CREATE TABLE IF NOT EXISTS`` silently skips tables that already exist,
        so columns added after initial creation are never picked up.  This method
        introspects every table and issues ``ALTER TABLE ADD COLUMN`` for anything
        the code expects but the database doesn't have yet.
        """
        # Map of table suffix → [(column_name, column_type_and_default)].
        # Extend this list whenever new columns are added to a CREATE TABLE above.
        _expected: dict[str, list[tuple[str, str]]] = {
            "ticks": [
                ("realized_vol_60s", "REAL"),
                ("realized_vol_300s", "REAL"),
                ("vol_regime", "TEXT"),
            ],
            "trades": [
                ("signal_bucket", "TEXT"),
                ("decision_price", "REAL"),
                ("slippage_pct", "REAL"),
            ],
        }
        for suffix, columns in _expected.items():
            table = self._t(suffix)
            existing = {
                row[1]
                for row in self._conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for col_name, col_type in columns:
                if col_name not in existing:
                    self._conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}"
                    )
        self._conn.commit()

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def start_session(
        self,
        *,
        paper_mode: bool,
        trade_amount: float,
        max_position: float,
        min_edge: float,
        take_profit_pct: Optional[float],
        take_profit_ceiling: float,
        stop_loss_pct: Optional[float],
        hold_exit_loss_pct: float,
        starting_balance: float,
    ) -> int:
        """Start a new session. Returns session_id."""
        with self._lock:
            query = (
                "INSERT INTO "
                + self._t("sessions")
                + " (started_at, paper_mode, trade_amount, max_position, min_edge, "
                "take_profit_pct, take_profit_ceiling, stop_loss_pct, "
                "hold_exit_loss_pct, starting_balance) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            )
            cur = self._conn.execute(
                query,
                (
                    datetime.now().isoformat(),
                    int(paper_mode),
                    trade_amount,
                    max_position,
                    min_edge,
                    take_profit_pct,
                    take_profit_ceiling,
                    stop_loss_pct,
                    hold_exit_loss_pct,
                    starting_balance,
                ),
            )
            self._conn.commit()
            self._session_id = cur.lastrowid
            return self._session_id  # type: ignore[return-value]

    def end_session(
        self,
        *,
        ending_balance: float,
        total_pnl: float,
        total_trades: int,
        win_rate: float,
    ) -> None:
        """Close the current session with final stats."""
        if self._session_id is None:
            return
        with self._lock:
            query = (
                "UPDATE "
                + self._t("sessions")
                + " SET ended_at=?, ending_balance=?, total_pnl=?, "
                "total_trades=?, win_rate=? WHERE id=?"
            )
            self._conn.execute(
                query,
                (
                    datetime.now().isoformat(),
                    ending_balance,
                    total_pnl,
                    total_trades,
                    win_rate,
                    self._session_id,
                ),
            )
            self._conn.commit()

    # ------------------------------------------------------------------
    # Market lifecycle
    # ------------------------------------------------------------------

    def start_market(
        self,
        *,
        slug: str,
        question: str,
        beat_price: float,
        start_time: str,
        end_time: str,
    ) -> int:
        """Record a new market. Returns market_id."""
        with self._lock:
            query = (
                "INSERT INTO "
                + self._t("markets")
                + " (session_id, slug, question, beat_price, start_time, end_time) "
                "VALUES (?, ?, ?, ?, ?, ?)"
            )
            cur = self._conn.execute(
                query,
                (
                    self._session_id,
                    slug,
                    question,
                    beat_price,
                    start_time,
                    end_time,
                ),
            )
            self._conn.commit()
            self._current_market_id = cur.lastrowid
            return self._current_market_id  # type: ignore[return-value]

    def update_beat_price(self, beat_price: float) -> None:
        """Update the beat price for the current market.

        Called when the live BTC price is captured as the beat price
        (Polymarket question text doesn't contain a dollar amount so the
        reference price parsed at market creation is always 0.0).
        """
        if self._current_market_id is None:
            return
        with self._lock:
            query = "UPDATE " + self._t("markets") + " SET beat_price=? WHERE id=?"
            self._conn.execute(query, (beat_price, self._current_market_id))
            self._conn.commit()

    def end_market(
        self,
        *,
        outcome: str,
    ) -> None:
        """Record market resolution with auto-computed PnL and trade count."""
        if self._current_market_id is None:
            return
        with self._lock:
            # Auto-compute from trades table
            query = (
                "SELECT COALESCE(SUM(pnl), 0.0), COUNT(*) "
                "FROM " + self._t("trades") + " WHERE market_id=?"
            )
            row = self._conn.execute(query, (self._current_market_id,)).fetchone()
            market_pnl = row[0] if row else 0.0
            trades_count = row[1] if row else 0
            query = (
                "UPDATE "
                + self._t("markets")
                + " SET outcome=?, market_pnl=?, trades_count=? WHERE id=?"
            )
            self._conn.execute(
                query,
                (outcome, market_pnl, trades_count, self._current_market_id),
            )
            self._conn.commit()

    def skip_market(self) -> None:
        """Mark current market as skipped."""
        if self._current_market_id is None:
            return
        with self._lock:
            query = "UPDATE " + self._t("markets") + " SET skipped=1 WHERE id=?"
            self._conn.execute(query, (self._current_market_id,))
            self._conn.commit()

    # ------------------------------------------------------------------
    # Tick logging (every evaluation cycle, ~10 s)
    # ------------------------------------------------------------------

    def log_tick(
        self,
        *,
        seconds_remaining: int,
        indicators: dict,
        market_odds: dict,
        orderbook_metrics: dict,
        decision_action: str,
        decision_edge: float,
        decision_reason: str,
        signals: list,
        position_factor: Optional[float] = None,
        balance: Optional[float] = None,
        position_exposure: Optional[float] = None,
        realized_vol_60s: Optional[float] = None,
        realized_vol_300s: Optional[float] = None,
        vol_regime: Optional[str] = None,
    ) -> int:
        """Log one signal-evaluation tick. Returns tick_id."""
        extras = self._parse_decision_extras(decision_reason)
        if position_factor is not None:
            extras["position_factor"] = position_factor
        with self._lock:
            query = (
                "INSERT INTO "
                + self._t("ticks")
                + " (market_id, timestamp, seconds_remaining, "
                "btc_price, btc_rsi, btc_roc, btc_ema_short, btc_ema_long, "
                "up_price, down_price, "
                "ob_imbalance, ob_spread, ob_midpoint, "
                "value_signal, orderbook_signal, momentum_signal, odds_signal, "
                "combined_score, position_factor, threshold, "
                "phase, action, edge, reason, "
                "bid_depth, ask_depth, pressure_ratio, balance, position_exposure, "
                "realized_vol_60s, realized_vol_300s, vol_regime) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            )
            cur = self._conn.execute(
                query,
                (
                    self._current_market_id,
                    datetime.now().isoformat(),
                    seconds_remaining,
                    indicators.get("close", 0.0),
                    indicators.get("rsi_14", 50.0),
                    indicators.get("roc_5", 0.0),
                    indicators.get("ema_9", 0.0),
                    indicators.get("ema_21", 0.0),
                    market_odds.get("up_probability", 0.5),
                    market_odds.get("down_probability", 0.5),
                    orderbook_metrics.get("imbalance", 0.5),
                    orderbook_metrics.get("spread", 0.0),
                    orderbook_metrics.get("midpoint", 0.5),
                    self._find_signal(signals, "token_value"),
                    self._find_signal(signals, "orderbook_imbalance"),
                    self._find_signal(signals, "momentum_confirm"),
                    self._find_signal(signals, "market_odds_edge"),
                    extras["combined_score"],
                    extras["position_factor"],
                    extras["threshold"],
                    extras["phase"],
                    decision_action,
                    decision_edge,
                    decision_reason,
                    orderbook_metrics.get("bid_depth", 0.0),
                    orderbook_metrics.get("ask_depth", 0.0),
                    orderbook_metrics.get("pressure_ratio", 1.0),
                    balance,
                    position_exposure,
                    realized_vol_60s,
                    realized_vol_300s,
                    vol_regime,
                ),
            )
            self._conn.commit()
            self._last_tick_id = cur.lastrowid
            return self._last_tick_id  # type: ignore[return-value]

    # ------------------------------------------------------------------
    # Trade logging
    # ------------------------------------------------------------------

    def log_trade(
        self,
        *,
        action: str,
        direction: str,
        shares: float,
        price: float,
        cost: float,
        pnl: Optional[float] = None,
        balance_after: Optional[float] = None,
        exit_reason: Optional[str] = None,
        entry_price: Optional[float] = None,
        btc_price: Optional[float] = None,
        rsi: Optional[float] = None,
        signal_score: Optional[float] = None,
        phase: Optional[str] = None,
        decision_price: Optional[float] = None,
    ) -> None:
        """Log a buy or sell trade."""
        signal_bucket = self._signal_bucket(signal_score)
        slippage_pct: Optional[float] = None
        if decision_price and decision_price > 0 and price > 0:
            slippage_pct = abs(price - decision_price) / decision_price

        with self._lock:
            query = (
                "INSERT INTO "
                + self._t("trades")
                + " (market_id, tick_id, timestamp, action, direction, "
                "shares, price, cost, pnl, balance_after, exit_reason, entry_price, "
                "btc_price, rsi, signal_score, phase, signal_bucket, decision_price, slippage_pct) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            )
            self._conn.execute(
                query,
                (
                    self._current_market_id,
                    self._last_tick_id,
                    datetime.now().isoformat(),
                    action,
                    direction,
                    shares,
                    price,
                    cost,
                    pnl,
                    balance_after,
                    exit_reason,
                    entry_price,
                    btc_price,
                    rsi,
                    signal_score,
                    phase,
                    signal_bucket,
                    decision_price,
                    slippage_pct,
                ),
            )
            self._conn.commit()

    def log_orderbook_snapshot(
        self,
        *,
        tick_id: int,
        level: int,
        bid_price: float,
        bid_size: float,
        ask_price: float,
        ask_size: float,
    ) -> None:
        """Log an orderbook snapshot at a specific level (1-10)."""
        with self._lock:
            query = (
                "INSERT INTO "
                + self._t("orderbook_snapshots")
                + " (tick_id, level, bid_price, bid_size, ask_price, ask_size) "
                "VALUES (?, ?, ?, ?, ?, ?)"
            )
            self._conn.execute(
                query,
                (tick_id, level, bid_price, bid_size, ask_price, ask_size),
            )
            self._conn.commit()

    def log_btc_tick(
        self,
        *,
        market_id: int,
        timestamp: str,
        price: float,
    ) -> None:
        """Log a BTC price tick."""
        with self._lock:
            query = (
                "INSERT INTO "
                + self._t("btc_ticks")
                + " (market_id, timestamp, price) "
                "VALUES (?, ?, ?)"
            )
            self._conn.execute(query, (market_id, timestamp, price))
            self._conn.commit()

    def log_execution_event(
        self,
        *,
        trade_id: int,
        decision_price: Optional[float] = None,
        fill_price: Optional[float] = None,
        latency_ms: Optional[int] = None,
        status: str = "pending",
        attempt_number: Optional[int] = None,
        error_message: Optional[str] = None,
    ) -> None:
        """Log an execution event for a trade."""
        with self._lock:
            query = (
                "INSERT INTO "
                + self._t("execution_events")
                + " (trade_id, decision_price, fill_price, latency_ms, status, "
                "attempt_number, error_message) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)"
            )
            self._conn.execute(
                query,
                (
                    trade_id,
                    decision_price,
                    fill_price,
                    latency_ms,
                    status,
                    attempt_number,
                    error_message,
                ),
            )
            self._conn.commit()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _signal_bucket(signal_score: Optional[float]) -> str:
        if signal_score is None:
            return "unknown"
        score = abs(signal_score)
        if score >= 0.30:
            return "strong"
        if score >= 0.15:
            return "moderate"
        if score >= 0.05:
            return "weak"
        return "neutral"

    def query_win_rate_by_signal_bucket(self) -> list[dict]:
        with self._lock:
            query = (
                "SELECT signal_bucket, COUNT(*) as cnt, "
                "SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) as wins, "
                "SUM(CASE WHEN pnl < 0 THEN 1 ELSE 0 END) as losses, "
                "ROUND(AVG(pnl), 4) as avg_pnl, "
                "ROUND(SUM(pnl), 4) as total_pnl "
                "FROM " + self._t("trades") + " "
                "WHERE action='SELL' AND signal_bucket IS NOT NULL "
                "GROUP BY signal_bucket ORDER BY total_pnl DESC"
            )
            rows = self._conn.execute(query).fetchall()
        return [
            {
                "bucket": r[0],
                "count": r[1],
                "wins": r[2],
                "losses": r[3],
                "avg_pnl": r[4],
                "total_pnl": r[5],
            }
            for r in rows
        ]

    def query_session_comparison(self) -> list[dict]:
        with self._lock:
            query = (
                "SELECT s.id, s.paper_mode, s.starting_balance, s.ending_balance, "
                "s.total_pnl, s.total_trades, s.win_rate, "
                "s.started_at, s.ended_at "
                "FROM " + self._t("sessions") + " s "
                "WHERE s.ended_at IS NOT NULL "
                "ORDER BY s.id DESC LIMIT 20"
            )
            rows = self._conn.execute(query).fetchall()
        return [
            {
                "session_id": r[0],
                "paper_mode": bool(r[1]),
                "starting_balance": r[2],
                "ending_balance": r[3],
                "total_pnl": r[4],
                "total_trades": r[5],
                "win_rate": r[6],
                "started_at": r[7],
                "ended_at": r[8],
            }
            for r in rows
        ]

    @staticmethod
    def _find_signal(signals: list, name: str) -> float:
        """Extract a signal value by name from the signals list."""
        for s in signals:
            if hasattr(s, "name") and s.name == name:
                return float(s.value)
        return 0.0

    @staticmethod
    def _parse_decision_extras(reason: str) -> dict:
        """Extract combined_score, threshold, phase from the reason string.

        The reason string contains fragments like::

            "Score +0.02 vs threshold 0.40, action is HOLD."
            "Phase: ACTIVE (normal value trading)."
        """
        result: dict = {
            "combined_score": 0.0,
            "threshold": 0.0,
            "phase": "",
            "position_factor": 1.0,
        }
        score_match = re.search(
            r"Score ([+-]?\d+\.?\d*) vs threshold (\d+\.?\d*)", reason
        )
        if score_match:
            result["combined_score"] = float(score_match.group(1))
            result["threshold"] = float(score_match.group(2))
        phase_match = re.search(r"Phase: (\w+)", reason)
        if phase_match:
            result["phase"] = phase_match.group(1)
        return result

    @property
    def db_path(self) -> Path:
        """Path to the SQLite database file."""
        return self._db_file

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            self._conn.close()
