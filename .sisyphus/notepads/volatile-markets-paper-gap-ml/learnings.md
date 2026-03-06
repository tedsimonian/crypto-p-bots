# Learnings - Volatile Markets Plan

## Conventions & Patterns
(Agents append findings here after each task)

---
## Task 1: Volatility Types and Config Settings - Completed

**Timestamp**: 2026-03-06

### What Was Done
- Added `VolatilityRegime` enum to `src/crypto_bots/core/models.py` with values: LOW, NORMAL, HIGH
- Added `VolatilityContext` frozen dataclass to models.py with 5 fields:
  - regime: VolatilityRegime
  - realized_vol_60s: float
  - realized_vol_300s: float
  - dampening_scale: float
  - momentum_gate_scale: float
- Added 10 new settings to `src/crypto_bots/core/config.py` Settings dataclass:
  - vol_regime_lookback_seconds: float = 120.0
  - vol_high_threshold: float = 0.003
  - vol_low_threshold: float = 0.001
  - dampening_rsi_distance_base: float = 20.0
  - dampening_rsi_distance_max: float = 40.0
  - momentum_gate_base: float = 0.10
  - paper_failure_rate: float = 0.10
  - paper_latency_min_ms: int = 200
  - paper_latency_max_ms: int = 500
  - paper_fee_pct: float = 1.5

### Key Patterns Observed
1. **Enum Pattern**: Used `from enum import Enum` with string values (e.g., `LOW = "LOW"`)
2. **Frozen Dataclass Pattern**: Used `@dataclass(frozen=True)` for immutable VolatilityContext, matching OrderBookSnapshot and Signal patterns
3. **Settings Pattern**: All new settings follow existing pattern with simple field defaults (no env var loading needed in __post_init__)
4. **Backward Compatibility**: All existing settings remain unchanged; new settings have sensible defaults

### Verification Results
✅ VolatilityContext instantiation works correctly
✅ VolatilityRegime enum values accessible
✅ Settings defaults preserved (trade_amount=1.0, take_profit_pct=15.0)
✅ New settings accessible with correct defaults (vol_regime_lookback_seconds=120.0)

### Dependencies Ready
- Tasks 4, 5, 6 can now use VolatilityRegime and VolatilityContext types
- Paper trading simulation parameters are configured and ready for use

## Task 2: Trade Logger Schema Enhancement

### Key Patterns Learned

1. **Table Naming Convention**: All tables use `{prefix}_{tablename}` pattern via `self._t()` helper method
   - Example: `btc5min_ticks`, `btc5min_orderbook_snapshots`
   - Allows multiple bot types to share same database with isolated data

2. **CREATE TABLE Pattern**: Use `CREATE TABLE IF NOT EXISTS` with f-string for prefix
   ```python
   CREATE TABLE IF NOT EXISTS {self._t("tablename")} (
       id INTEGER PRIMARY KEY AUTOINCREMENT,
       ...
   )
   ```

3. **INSERT Pattern**: Always use parameterized queries with `?` placeholders
   - Never use string interpolation for SQL values (SQL injection risk)
   - Use `self._t('tablename')` for table names (safe, no user input)
   - Example: `f"INSERT INTO {self._t('ticks')} ... VALUES (?, ?, ?, ...)"`

4. **Method Signature Pattern**: Optional parameters use `Optional[type] = None`
   - Makes parameters backward compatible
   - Allows callers to omit parameters they don't have

5. **Thread Safety**: All database operations wrapped in `with self._lock:`
   - Ensures thread-safe access to SQLite connection
   - Commit after each operation

6. **WAL Mode**: Already enabled at line 35 in `__init__`
   - `self._conn.execute("PRAGMA journal_mode=WAL")`
   - Improves concurrent read/write performance

### Implementation Details

**New Tables Created**:
- `{prefix}_orderbook_snapshots`: Stores orderbook levels (1-10) with bid/ask prices and sizes
- `{prefix}_btc_ticks`: Stores BTC price ticks with market_id and timestamp
- `{prefix}_execution_events`: Tracks trade execution with decision price, fill price, latency, status

**Ticks Table Enhancements**:
- Added 3 new columns: `realized_vol_60s`, `realized_vol_300s`, `vol_regime`
- All new columns are REAL or TEXT type (nullable)
- Updated `log_tick()` signature with optional parameters

**New Public Methods**:
- `log_orderbook_snapshot()`: Logs orderbook level data
- `log_btc_tick()`: Logs BTC price ticks
- `log_execution_event()`: Logs trade execution events

### Verification Results
- ✓ All 3 new tables created successfully
- ✓ All 3 new columns added to ticks table
- ✓ All 3 new methods callable and working
- ✓ WAL mode enabled
- ✓ File compiles without syntax errors
- ✓ Parameterized queries used throughout


---
## Task 3: VolatilityEngine - Completed

**Timestamp**: 2026-03-06

### What Was Done
- Added `VolatilityEngine` class to `src/crypto_bots/analysis/indicators.py` (after existing IndicatorEngine)
- 5 static methods: compute_realized_vol, classify_regime, compute_dampening_scale, compute_momentum_gate_scale, build_context
- Pure raw math (math.log, math.sqrt) — zero pandas dependency
- Runtime imports for VolatilityRegime/VolatilityContext; TYPE_CHECKING for deque/Settings

### Key Implementation Details
1. **Log return std dev**: population std dev (`/ n` not `/ (n-1)`) — consistent with short-window tick data
2. **Regime classification**: uses `max(vol_60s, vol_300s)` so short-term spikes aren't ignored
3. **Edge case guard**: `_MIN_POINTS = 5` — anything below returns NORMAL with 0.0 vol
4. **Scale lookup dicts**: class-level `_DAMPENING_SCALE` and `_MOMENTUM_GATE_SCALE` dicts for O(1) lookup
5. **All methods are @staticmethod** — no instance state needed, matches functional computation style

### Verification Results
✅ 100 synthetic points (0.05% noise) → vol_60s = 0.000456 > 0
✅ Empty deque → NORMAL regime, vol=0.0, dampening=1.5, gate=2.0
✅ 3 points (< 5 min) → NORMAL regime, vol=0.0
✅ 200 high-vol points (0.5% swings) → regime=HIGH, dampening=2.5, gate=3.0
✅ LSP diagnostics clean (no errors)

### Dependencies Ready
- Tasks 4 and 6 can now import and use VolatilityEngine.build_context()
- VolatilityContext flows into strategy decisions via dampening_scale and momentum_gate_scale


---
## Task 7: Execution Metrics Logging in Live OrderManager

**Timestamp**: 2026-03-06

### What Was Done
- Modified `src/crypto_bots/polymarket/trading.py` (OrderManager class)
- Added `trade_logger: TradeLogger | None = None` param to constructor
- Added `decision_price: float | None = None` keyword-only param to `buy_up()` and `buy_down()`
- Added `decision_price` param to `_post_fok_order()` (positional, default None)
- Wrapped timing (`time.monotonic()`) around ALL `post_order()` calls in `_post_fok_order`
- Added `_log_execution()` fire-and-forget helper method that calls `trade_logger.log_execution_event()`
- Logs ALL attempts: first attempt, timeout attempts, retry attempts, rejected attempts

### Key Patterns
1. **TYPE_CHECKING import**: Used `if TYPE_CHECKING:` block to import TradeLogger without runtime dependency
2. **Keyword-only param**: `decision_price` uses `*` separator for backward compatibility
3. **Fire-and-forget**: `_log_execution()` wraps logging in bare `except Exception: pass` to never block order flow
4. **fill_price sentinel**: Uses 0.0 for failed attempts since execution_events.fill_price is NOT NULL in schema
5. **trade_id proxy**: Uses `len(self._trades) + 1` as session-local trade sequence number
6. **Status mapping**: FILLED (success), TIMEOUT (status_code=None), FAILED (retry failure), REJECTED (API error)
7. **Attempt tracking**: attempt=1 for first try, attempt=2 for retry after timeout

### Verification Results
✅ OrderManager.__init__ accepts trade_logger param (optional, default None)
✅ buy_up accepts decision_price kwarg (keyword-only)
✅ buy_down accepts decision_price kwarg (keyword-only)
✅ _post_fok_order accepts decision_price param
✅ _log_execution has all 6 required fields
✅ time module imported for latency measurement
✅ LSP diagnostics clean (no errors)

### Important Notes for Integration (Task 11)
- Sell methods (sell_position, sell_partial) also get execution logging via _post_fok_order
- Sell methods pass decision_price=None (no signal price for exits)
- Existing callers of buy_up/buy_down work unchanged (decision_price defaults to None)
- trade_logger=None means no logging overhead (early return in _log_execution)

---
## Task 6: Position Dampening + Confirmation Fixes - Completed

**Timestamp**: 2026-03-06

### What Was Done
- Added imports to bot.py: `VolatilityEngine` from indicators, `VolatilityRegime` and `VolatilityContext` from models
- Added instance variable `self._vol_context: VolatilityContext | None = None` in __init__ (line 121)
- Compute VolatilityContext each tick before strategy.evaluate() (lines 357-361):
  - Guarded with `if self.crypto_feed:` to handle None case
  - Calls `VolatilityEngine.build_context(self.crypto_feed._price_history, self.settings)`
- Added HIGH vol regime bypass in `_apply_signal_confirmation()` (lines 1920-1921):
  - Checks `if self._vol_context and self._vol_context.regime == VolatilityRegime.HIGH`
  - Returns decision immediately (skips 2-tick confirmation debounce)
- Updated `log_tick()` call to include 3 vol params (lines 400-402):
  - `realized_vol_60s=self._vol_context.realized_vol_60s if self._vol_context else None`
  - `realized_vol_300s=self._vol_context.realized_vol_300s if self._vol_context else None`
  - `vol_regime=self._vol_context.regime.value if self._vol_context else None`
- Added 2 keys to `_build_dashboard_state()` return dict (lines 2471-2472):
  - `"vol_regime": self._vol_context.regime.value if self._vol_context else "NORMAL"`
  - `"realized_vol": self._vol_context.realized_vol_60s if self._vol_context else 0.0`

### Key Implementation Details
1. **Null Safety**: All vol_context accesses guarded with `if self._vol_context` checks
2. **Enum Value Access**: Used `.regime.value` to get string representation for logging/dashboard
3. **Fallback Defaults**: 
   - vol_regime defaults to "NORMAL" string in dashboard
   - realized_vol defaults to 0.0 in dashboard
   - log_tick params default to None when vol_context is None
4. **HIGH Vol Bypass**: Placed at TOP of _apply_signal_confirmation() before hold_decision creation
   - Ensures HIGH vol acts on first signal without 2-tick debounce
   - Returns original decision (BUY_UP/BUY_DOWN) immediately

### Verification Results
✅ LSP diagnostics clean (only pre-existing dict type arg error at line 1260)
✅ Bot imports successfully: `from crypto_bots.bots.btc_5min.bot import BTC5MinBot`
✅ All 6 edits in place and syntactically correct
✅ Null safety guards prevent AttributeError on None crypto_feed

### Dependencies & Notes
- Task 10 (strategy.py wiring) will add vol_context param to strategy.evaluate()
- For now, vol_context is computed but not passed to strategy (will be wired in Task 10)
- Dashboard rendering is additive - new keys don't break existing layout
- HIGH vol bypass is independent of strategy changes - works immediately

### Code Patterns Established
1. **Null-safe context access**: `self._vol_context.field if self._vol_context else default`
2. **Enum value extraction**: `.regime.value` for string representation
3. **Conditional computation**: `if self.crypto_feed:` before accessing feed attributes
