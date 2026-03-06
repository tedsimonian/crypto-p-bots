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

---
## Task 8: BTC Price Tick Persistence in CryptoPriceFeed

**Timestamp**: 2026-03-06

### What Was Done
- Modified `src/crypto_bots/feeds/crypto_prices.py` (CryptoPriceFeed class)
- Added `TYPE_CHECKING` import and conditional `TradeLogger` import
- Added `trade_logger: TradeLogger | None = None` keyword-only param to constructor
- Added `market_id: int | None = None` public attribute (set by bot.py)
- Added throttle counters: `_log_every_n: int = 5`, `_log_counter: int = 0`
- Added throttled logging in `_on_message()` after callback block (outside lock)

### Key Implementation Details
1. **market_id type**: Used `int | None` (not `str | None`) to match actual `log_btc_tick(market_id: int)` signature
2. **timestamp generation**: Used `datetime.now(tz=timezone.utc).isoformat()` since `log_btc_tick` expects `str`
3. **Throttle placement**: Outside `self._lock` block, parallel to on_price_update callback pattern
4. **Guard condition**: `if self.trade_logger and self.market_id is not None` — skips logging when no market active
5. **Fire-and-forget**: Bare `except Exception: pass` to never block WS handler

### Verification Results
✅ LSP diagnostics clean (no errors)
✅ Import test passes
✅ Constructor accepts trade_logger kwarg
✅ Default values: trade_logger=None, market_id=None, _log_every_n=5, _log_counter=0

### Dependencies
- Task 10 will wire trade_logger to CryptoPriceFeed in bot.py and set market_id per market

---
## Task 9: Orderbook Snapshot Persistence

**Timestamp**: 2026-03-06

### What Was Done
- Modified `src/crypto_bots/feeds/polymarket.py` (PolymarketFeed class)
  - Added `TYPE_CHECKING` import and conditional `TradeLogger` import
  - Added `trade_logger: TradeLogger | None = None` keyword-only param to constructor
  - Added `self.trade_logger = trade_logger` instance variable
  - Added fire-and-forget orderbook snapshot logging in `_handle_book()` after callback block
- Modified `src/crypto_bots/analysis/orderbook.py` (OrderBookAnalyzer class)
  - Changed `analyze()` return type from `dict[str, float]` to `dict[str, Any]`
  - Added explicit `metrics: dict[str, Any]` type annotation to fix pyright error
  - Added `levels` key to return dict with top 10 bid/ask levels

### Key Implementation Details
1. **log_orderbook_snapshot signature**: Takes individual fields per level (tick_id, level, bid_price, bid_size, ask_price, ask_size) — NOT a list of dicts. Must loop and call once per level.
2. **tick_id generation**: Used `int(time.time() * 1000)` as millisecond timestamp since WS handler has no access to the bot's tick system. This is a pseudo-tick ID for feed-level snapshots.
3. **_handle_book is already book-only**: `_dispatch_event()` routes only `event_type == "book"` to `_handle_book()`, so no event type check needed inside the method.
4. **WS data format**: bids/asks are `list[dict[str, str]]` with "price" and "size" as string keys.
5. **Type annotation fix**: `metrics` dict needed explicit `dict[str, Any]` annotation because the dict literal infers `dict[str, float]`, which conflicts with assigning `list[dict]` to `metrics["levels"]`.
6. **levels uses max(bids, asks)**: Handles asymmetric books where bid/ask counts differ, with 0.0 fallback for missing side.

### Verification Results
✅ LSP diagnostics clean on both files (no errors)
✅ Import test passes: PolymarketFeed and OrderBookAnalyzer importable
✅ analyze() returns "levels" key with correct format
✅ Levels format: [{"level": 1, "bid_price": x, "bid_size": y, "ask_price": z, "ask_size": w}, ...]

### Dependencies
- Task 10 will wire trade_logger to PolymarketFeed in bot.py setup

---
## Task 10 (First Half): Strategy.py Wiring for VolatilityContext

**Timestamp**: 2026-03-06

### What Was Done
- Added `TYPE_CHECKING` import to strategy.py (line 3)
- Added conditional import of `VolatilityContext` from models (lines 9-10)
- Updated `evaluate()` signature to accept optional `vol_context: VolatilityContext | None = None` (line 39)
- Forwarded `vol_context` parameter to `signal_engine.evaluate()` call (line 46)

### Key Implementation Details
1. **TYPE_CHECKING pattern**: Used conditional import to avoid runtime circular dependency
2. **Signature match**: `evaluate()` now matches the pattern used in SignalEngine (keyword-only param with None default)
3. **Parameter forwarding**: vol_context passed directly to signal_engine.evaluate() which already accepts it (Task 4)
4. **Backward compatibility**: All existing callers work unchanged (vol_context defaults to None)

### Verification Results
✅ LSP diagnostics clean (only stub file warnings, expected for internal modules)
✅ Import test passes: `from crypto_bots.bots.btc_5min.strategy import BTC5MinStrategy`
✅ File structure: 47 lines total (added 7 lines for TYPE_CHECKING block and vol_context param)

### Dependencies & Notes
- Task 4: SignalEngine.evaluate() already accepts vol_context ✅
- Task 6: bot.py computes self._vol_context and will pass it to strategy.evaluate() ✅
- Task 10 (Second Half): bot.py wiring will call strategy.evaluate(..., vol_context=self._vol_context)

---
## Task 10 (Second Half): Bot.py Wiring - Completed

**Timestamp**: 2026-03-06

### What Was Done
- Modified `src/crypto_bots/bots/btc_5min/bot.py` (BTC5MinBot class)
- **Edit 1 (Line 129)**: Updated PaperTradingEngine constructor to accept paper simulation params:
  - `failure_rate=self.settings.paper_failure_rate`
  - `latency_range_ms=(self.settings.paper_latency_min_ms, self.settings.paper_latency_max_ms)`
  - `fee_pct=self.settings.paper_fee_pct`
- **Edit 2 (Lines 139-144)**: Updated OrderManager constructor to accept trade_logger:
  - Added `trade_logger=self.trade_logger` keyword argument
- **Edit 3 (Line 186)**: Updated PolymarketFeed constructor to accept trade_logger:
  - Changed from `PolymarketFeed()` to `PolymarketFeed(trade_logger=self.trade_logger)`
- **Edit 4 (Line 194)**: Updated CryptoPriceFeed constructor to accept trade_logger:
  - Changed from `CryptoPriceFeed(symbol="btcusdt")` to `CryptoPriceFeed(symbol="btcusdt", trade_logger=self.trade_logger)`
- **Edit 5 (Lines 369-375)**: Updated strategy.evaluate() call to pass vol_context:
  - Added `vol_context=self._vol_context` keyword argument

### Key Implementation Details
1. **Paper params wiring**: All 3 paper simulation parameters now flow from settings → PaperTradingEngine
2. **Trade logger propagation**: Single trade_logger instance (created at line 154) now flows to:
   - OrderManager (live trading execution logging)
   - PolymarketFeed (orderbook snapshot logging)
   - CryptoPriceFeed (BTC price tick logging)
3. **Vol context wiring**: Computed at line 364-367, now passed to strategy.evaluate() at line 374
4. **Null safety**: All parameters use existing instance variables (self.trade_logger, self._vol_context) which are initialized in __init__

### Verification Results
✅ All 5 edits in place and syntactically correct
✅ Bot imports successfully: `from crypto_bots.bots.btc_5min.bot import BTC5MinBot`
✅ LSP diagnostics clean (only pre-existing dict type arg error at line 1267, unrelated to changes)
✅ All dependencies satisfied:
  - Task 4: SignalEngine.evaluate() accepts vol_context ✅
  - Task 5: PaperTradingEngine accepts paper params ✅
  - Task 6: bot.py computes self._vol_context ✅
  - Task 7: OrderManager accepts trade_logger ✅
  - Task 8: CryptoPriceFeed accepts trade_logger ✅
  - Task 9: PolymarketFeed accepts trade_logger ✅
  - Task 10a: strategy.evaluate() accepts vol_context ✅

### Code Patterns Established
1. **Parameter forwarding**: Constructor params flow from settings → engine instances
2. **Null-safe instance variables**: All wired params are instance variables initialized in __init__
3. **Keyword argument style**: All new params use keyword syntax for clarity

### Integration Complete
- Paper trading simulation now has realistic failure/latency/fee parameters
- All execution events (live orders, orderbook snapshots, BTC ticks) are logged to SQLite
- Volatility context flows through strategy decision pipeline
- Task 10 (both halves) fully complete
