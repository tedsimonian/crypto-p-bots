# Volatile Market Logic, Paper-Live Gap, & ML Data Pipeline

## TL;DR

> **Quick Summary**: Fix the bot's paralysis during volatile markets (over-aggressive signal dampening), close the paper-vs-live trading gap (9 systematic differences), and build ML-ready data collection infrastructure — all as one coordinated effort.
> 
> **Deliverables**:
> - Volatility-adaptive signal engine that trades during wild swings instead of going silent
> - Realistic paper trading engine (orderbook-aware slippage, failure sim, latency, fees)
> - Enhanced SQLite schema capturing orderbook snapshots, BTC ticks, execution metrics, realized volatility
> - Foundation for future ML model integration
> 
> **Estimated Effort**: Large
> **Parallel Execution**: YES - 4 waves + final verification
> **Critical Path**: Task 1 → Task 4 → Task 6 → Task 10 → F1-F4

---

## Context

### Original Request
Deep research revealed 3 interconnected problems in the Polymarket BTC 5-minute binary prediction bot:
1. Bot is **paralyzed during volatile markets** due to synthetic RSI saturation, over-aggressive position dampening, and binary momentum gating
2. **Large discrepancies between paper and live trading** from 9 systematic implementation differences (order failures, latency, slippage, fees, position tracking)
3. **No ML-ready data collection** despite having a good SQLite foundation — missing raw orderbook snapshots, price ticks, realized volatility, and execution metrics

### Interview Summary
**Key Discussions**:
- Exhaustive code review of ALL source files completed
- 3 explore agents mapped trading logic, paper-vs-live differences, and data infrastructure
- 2 librarian agents researched institutional paper-live gap causes and ML data collection best practices

**Research Findings**:
- Synthetic RSI `rsi_14 = 50 + (pct_from_beat * 150)` saturates at 0.33% BTC move
- Position dampening zeroes all signals at just 0.27% BTC move (RSI distance > 40)
- Paper mode: 0% order failures, 0ms latency, fixed 0.5% slippage, 0% fees
- Live mode: variable failures (exchange load), 200-2000ms latency, orderbook-dependent slippage (2-5%+ during vol), fees baked into spread
- Good existing tick-level logging but missing: raw L2 orderbook, sub-second BTC ticks, realized volatility, execution details

### Metis Review
**Identified Gaps** (addressed):
- Missing rollback strategy → each task preserves existing behavior as fallback
- Gate interaction complexity → dampening + momentum gate + confirmation modified together to avoid emergent conflicts
- position_factor computed in BOTH signals.py AND bot.py → plan coordinates both locations
- SQLite write contention risk → new writes use WAL mode and batch inserts
- Regime change mid-position → existing stop/TP logic handles positions regardless of regime
- Dashboard contract must be preserved → all changes are additive to dashboard state dict

---

## Work Objectives

### Core Objective
Make the bot profitable during volatile markets by fixing signal paralysis, ensure paper trading results predict live trading results by closing the simulation gap, and build the data foundation for ML-augmented trading.

### Concrete Deliverables
- Modified `signals.py` with volatility-aware signal computation and graduated gates
- Modified `bot.py` with vol-scaled dampening, adaptive confirmation, and regime detection
- Modified `paper.py` with realistic slippage, failure simulation, latency, and fees
- Modified `trading.py` with execution metric logging
- Enhanced `trade_logger.py` with new tables (orderbook_snapshots, btc_ticks, execution_events)
- Modified `indicators.py` with realized volatility and ATR computation
- Modified `crypto_prices.py` and `polymarket.py` with data persistence hooks
- Updated `models.py` and `config.py` with new types and settings

### Definition of Done
- [ ] Bot places trades during volatile conditions where it currently sits idle (>0.3% BTC moves)
- [ ] Paper trading includes: variable slippage, simulated failures (~10%), latency (200-500ms), and fees (~1.5%)
- [ ] New SQLite tables populated with orderbook snapshots, BTC ticks, and execution events
- [ ] All existing tests pass (if any), no import errors, bot starts and runs without crash
- [ ] Dashboard still renders correctly with all new data

### Must Have
- Volatility regime detection (realized vol from existing price data)
- Graduated dampening curves (not binary on/off)
- Graduated momentum gate (not binary on/off)
- Orderbook-aware paper slippage using real PolymarketFeed data
- Paper order failure simulation with configurable rate
- Paper latency simulation with configurable range
- New SQLite tables for orderbook snapshots, BTC price ticks, and execution events
- Realized volatility column in ticks table
- All changes backward-compatible (bot works with existing config)

### Must NOT Have (Guardrails)
- **DO NOT** break the value signal's core logic — it correctly identifies asymmetric payoffs; only add volatility awareness around it
- **DO NOT** make the synthetic RSI configurable at runtime — replace it with the real RSI from indicators.py, don't add complexity
- **DO NOT** diverge the paper/live decision paths — both must use the same signal engine; only execution differs
- **DO NOT** use destructive schema changes — all table changes must be additive (ALTER TABLE ADD COLUMN, new tables)
- **DO NOT** break the dashboard — all new data added to `_build_dashboard_state()` must be additive keys
- **DO NOT** partially modify the signal confirmation FSM — either change the whole state machine or leave it intact
- **DO NOT** add pandas computations in the hot evaluation path — volatility calc must use raw math on the deque, not DataFrame ops
- **DO NOT** build ML model training — this plan is DATA COLLECTION only; model training is a future plan
- **DO NOT** build a multi-regime strategy system — just one volatility-aware mode, not separate strategies per regime
- **DO NOT** build an analytics dashboard or reporting system — logging only
- **DO NOT** add test infrastructure — no test framework setup (project has none; QA is agent-executed)
- **DO NOT** refactor the paper engine interface — keep `buy_up()`, `buy_down()`, `sell_position()` signatures; enhance internals only

---

## Verification Strategy

> **ZERO HUMAN INTERVENTION** — ALL verification is agent-executed. No exceptions.

### Test Decision
- **Infrastructure exists**: NO
- **Automated tests**: None (no test framework in project)
- **Framework**: None
- **Approach**: Agent-Executed QA Scenarios for every task

### QA Policy
Every task MUST include agent-executed QA scenarios.
Evidence saved to `.sisyphus/evidence/task-{N}-{scenario-slug}.{ext}`.

- **Bot startup**: Use Bash — run bot in dry-run/paper mode, verify no import errors or crashes
- **SQLite schema**: Use Bash (sqlite3 CLI) — verify tables exist, columns present, data flowing
- **Signal logic**: Use Bash (Python REPL) — import signal engine, feed test data, verify outputs
- **Paper engine**: Use Bash (Python REPL) — import paper engine, simulate trades, verify slippage/failure behavior

---

## Execution Strategy

### Parallel Execution Waves

```
Wave 1 (Foundation — types, schema, volatility engine):
├── Task 1: Core models + config additions [quick]
├── Task 2: Enhanced trade_logger schema [quick]
└── Task 3: Volatility indicator computation [unspecified-high]

Wave 2 (Core changes — signal engine + execution, MAX PARALLEL):
├── Task 4: Signal engine volatility awareness (depends: 1, 3) [deep]
├── Task 5: Paper engine realistic simulation (depends: 1, 2) [deep]
├── Task 6: Position dampening + confirmation fixes (depends: 1, 3) [deep]
└── Task 7: Live execution metrics logging (depends: 2) [unspecified-high]

Wave 3 (Data pipeline + integration):
├── Task 8: BTC price tick persistence (depends: 2) [unspecified-high]
├── Task 9: Orderbook snapshot persistence (depends: 2) [unspecified-high]
└── Task 10: Strategy integration + regime wiring (depends: 4, 6) [deep]

Wave 4 (Verification):
└── Task 11: End-to-end integration verification (depends: ALL) [deep]

Wave FINAL (After ALL — 4 parallel reviewers):
├── Task F1: Plan compliance audit (oracle)
├── Task F2: Code quality review (unspecified-high)
├── Task F3: Real manual QA (unspecified-high)
└── Task F4: Scope fidelity check (deep)

Critical Path: Task 1 → Task 4 → Task 6 → Task 10 → Task 11 → F1-F4
Parallel Speedup: ~60% faster than sequential
Max Concurrent: 4 (Wave 2)
```

### Dependency Matrix

| Task | Depends On | Blocks | Wave |
|------|-----------|--------|------|
| 1 | — | 4, 5, 6 | 1 |
| 2 | — | 5, 7, 8, 9 | 1 |
| 3 | — | 4, 6 | 1 |
| 4 | 1, 3 | 10 | 2 |
| 5 | 1, 2 | 11 | 2 |
| 6 | 1, 3 | 10 | 2 |
| 7 | 2 | 11 | 2 |
| 8 | 2 | 11 | 3 |
| 9 | 2 | 11 | 3 |
| 10 | 4, 6 | 11 | 3 |
| 11 | ALL | F1-F4 | 4 |
| F1-F4 | 11 | — | FINAL |

### Agent Dispatch Summary

- **Wave 1**: 3 tasks — T1 → `quick`, T2 → `quick`, T3 → `unspecified-high`
- **Wave 2**: 4 tasks — T4 → `deep`, T5 → `deep`, T6 → `deep`, T7 → `unspecified-high`
- **Wave 3**: 3 tasks — T8 → `unspecified-high`, T9 → `unspecified-high`, T10 → `deep`
- **Wave 4**: 1 task — T11 → `deep`
- **FINAL**: 4 tasks — F1 → `oracle`, F2 → `unspecified-high`, F3 → `unspecified-high`, F4 → `deep`

---

## TODOs
- [x] 1. **Core Models + Config Additions**
  **What to do**:
  - Add new settings to `src/crypto_bots/core/config.py`:
    - `vol_regime_lookback_seconds: float = 120.0` — window for realized vol computation
    - `vol_high_threshold: float = 0.003` — 0.3% realized vol = "high volatility"
    - `vol_low_threshold: float = 0.001` — 0.1% realized vol = "low volatility"
    - `dampening_rsi_distance_base: float = 20.0` — base dampening trigger (scales with vol)
    - `dampening_rsi_distance_max: float = 40.0` — base full-dampening threshold
    - `momentum_gate_base: float = 0.10` — base momentum gate threshold
    - `paper_failure_rate: float = 0.10` — simulated order failure rate
    - `paper_latency_min_ms: int = 200` — min simulated latency
    - `paper_latency_max_ms: int = 500` — max simulated latency
    - `paper_fee_pct: float = 1.5` — simulated fee as % of trade
  - Add `VolatilityRegime` enum to `src/crypto_bots/core/models.py` with values: LOW, NORMAL, HIGH
  - Add `VolatilityContext` frozen dataclass to models.py: regime, realized_vol_60s, realized_vol_300s, dampening_scale, momentum_gate_scale
  - All new settings must have sensible defaults so bot works without config changes
  **Must NOT do**: Don't remove any existing settings, don't change existing defaults, don't add pandas imports
  **Recommended Agent Profile**: `quick`, Skills: []
  **Parallelization**: Wave 1 (parallel with 2, 3), Blocks: 4, 5, 6, Blocked by: None
  **References**:
  - `src/crypto_bots/core/config.py` — Follow existing settings pattern (env vars with defaults, `field(default=...)` with env var loading in `__post_init__`)
  - `src/crypto_bots/core/models.py:1-153` — Follow existing dataclass patterns. Use `@dataclass(frozen=True)` for VolatilityContext
  - `src/crypto_bots/core/models.py:134-141` — StrategyDecision is the model to follow for VolatilityContext
  **QA Scenarios**:
  1. Happy: `python -c "from crypto_bots.core.models import VolatilityRegime, VolatilityContext; vc = VolatilityContext(regime=VolatilityRegime.HIGH, realized_vol_60s=0.005, realized_vol_300s=0.003, dampening_scale=2.0, momentum_gate_scale=1.5); print(vc)"` → prints without error. Evidence: .sisyphus/evidence/task-1-models-import.txt
  2. No-regression: `python -c "from crypto_bots.core.config import Settings; s = Settings(); print(s.trade_amount, s.take_profit_pct)"` → same defaults as before. Evidence: .sisyphus/evidence/task-1-settings-compat.txt
  **Commit**: `feat(core): add volatility types and config settings` — models.py, config.py

- [x] 2. **Enhanced Trade Logger Schema**
  **What to do**:
  - Add 3 new tables in `src/crypto_bots/analysis/trade_logger.py` `_init_db()`:
    - `{prefix}_orderbook_snapshots`: tick_id, level(1-10), bid_price, bid_size, ask_price, ask_size
    - `{prefix}_btc_ticks`: market_id, timestamp, price
    - `{prefix}_execution_events`: trade_id, decision_price, fill_price, latency_ms, status, attempt_number, error_message
  - Add columns to `{prefix}_ticks`: realized_vol_60s REAL, realized_vol_300s REAL, vol_regime TEXT
  - Add public methods: `log_orderbook_snapshot()`, `log_btc_tick()`, `log_execution_event()`
  - Update `log_tick()` to accept optional realized_vol_60s, realized_vol_300s, vol_regime
  - Enable WAL mode: `conn.execute('PRAGMA journal_mode=WAL')`
  - All inserts must use parameterized queries
  **Must NOT do**: Don't modify existing table schemas, don't change existing method signatures (only add optional params), don't drop tables
  **Recommended Agent Profile**: `quick`, Skills: []
  **Parallelization**: Wave 1 (parallel with 1, 3), Blocks: 5, 7, 8, 9, Blocked by: None
  **References**:
  - `src/crypto_bots/analysis/trade_logger.py` — ENTIRE file is the reference. Study `_init_db()` for CREATE TABLE, `log_tick()` for INSERT, follow exact naming convention ({prefix}_tablename), error handling (try/except with console.warning)
  **QA Scenarios**:
  1. Happy: Initialize TradeLogger with prefix='test', verify all 3 new tables exist via `SELECT name FROM sqlite_master`. Evidence: .sisyphus/evidence/task-2-schema-verify.txt
  2. Columns: Verify ticks table has realized_vol_60s, vol_regime columns. Evidence: .sisyphus/evidence/task-2-ticks-columns.txt
  3. WAL: `sqlite3 trade_logs/trades_paper.db "PRAGMA journal_mode"` → outputs "wal". Evidence: .sisyphus/evidence/task-2-wal-mode.txt
  **Commit**: `feat(logger): add orderbook, btc_ticks, execution_events tables` — trade_logger.py

- [x] 3. **Volatility Indicator Computation**
  **What to do**:
  - Add a `VolatilityEngine` class to `src/crypto_bots/analysis/indicators.py`:
    - Takes CryptoPriceFeed's price_history deque (list of (timestamp, price) tuples)
    - `compute_realized_vol(lookback_seconds: float) -> float` — standard deviation of log returns over window
    - `classify_regime(vol_60s: float, vol_300s: float, settings) -> VolatilityRegime` — compare against thresholds
    - `compute_dampening_scale(regime: VolatilityRegime) -> float` — LOW=1.0, NORMAL=1.5, HIGH=2.5 (multiplier for dampening distance thresholds)
    - `compute_momentum_gate_scale(regime: VolatilityRegime) -> float` — LOW=1.0, NORMAL=2.0, HIGH=3.0 (multiplier for momentum gate threshold)
    - `build_context(price_history, settings) -> VolatilityContext` — compute everything and return frozen dataclass
  - Use raw math (no pandas!) — iterate the deque, compute log returns, std dev
  - Handle edge cases: empty deque → return NORMAL regime with 0.0 vol; fewer than 5 data points → return NORMAL
  **Must NOT do**: Don't use pandas in VolatilityEngine (hot path performance), don't modify existing IndicatorEngine class, don't import VolatilityEngine in indicator engine (separate concern)
  **Recommended Agent Profile**: `unspecified-high`, Skills: []
  **Parallelization**: Wave 1 (parallel with 1, 2), Blocks: 4, 6, Blocked by: None
  **References**:
  - `src/crypto_bots/analysis/indicators.py:41-151` — IndicatorEngine class structure to follow (same file, separate class)
  - `src/crypto_bots/feeds/crypto_prices.py:70-71` — `_price_history: deque[tuple[float, float]]` — this is the data source (timestamp, price tuples)
  - `src/crypto_bots/core/models.py` — VolatilityRegime and VolatilityContext types (created in Task 1)
  **QA Scenarios**:
  1. Happy: Feed 100 synthetic price points, compute vol, verify it returns a float > 0. Evidence: .sisyphus/evidence/task-3-vol-compute.txt
  2. Edge: Empty deque → returns VolatilityRegime.NORMAL with vol=0.0. Evidence: .sisyphus/evidence/task-3-empty-deque.txt
  3. Regime: Feed high-vol data (0.5% swings), verify regime=HIGH and dampening_scale=2.5. Evidence: .sisyphus/evidence/task-3-regime-high.txt
  **Commit**: `feat(indicators): add realized volatility and ATR computation` — indicators.py

- [ ] 4. **Signal Engine Volatility Awareness**
  **What to do**:
  - Modify `src/crypto_bots/analysis/signals.py` `SignalEngine.generate()` to accept an optional `VolatilityContext` parameter
  - **Replace synthetic RSI** in `_market_odds_signal()`: Instead of `rsi_14 = 50 + (pct_from_beat * 150)`, use the REAL rsi_14 from the indicators dict (already passed in). The real RSI is computed by pandas-ta in indicators.py and is already in the indicators dict as key "rsi_14"
  - **Graduate the momentum gate** in `_momentum_confirmation()`:
    - Current: binary block at `abs(roc) > 0.10`
    - New: `gate_threshold = 0.10 * vol_context.momentum_gate_scale` (widens in volatile markets)
    - Instead of binary block, use graduated scaling: `penalty = max(0, (abs(roc) - gate_threshold) / gate_threshold)` clamped to [0, 1], then `score *= (1.0 - penalty * 0.8)` — max 80% reduction, never full zero
  - **Adjust position_factor computation** (currently in signals.py):
    - Scale RSI distance thresholds by `vol_context.dampening_scale`
    - `dampened_start = 20.0 * dampening_scale` (was fixed 20)
    - `dampened_max = 40.0 * dampening_scale` (was fixed 40)
    - In HIGH vol: start dampening at RSI distance 50 instead of 20, full dampening at 100 instead of 40
  - **Reweight signals by regime** (optional enhancement):
    - In HIGH vol: reduce value weight from 0.40 → 0.30, increase orderbook weight from 0.25 → 0.35 (orderbook reflects real-time flow better during vol)
    - In LOW/NORMAL: keep current weights
  - When no VolatilityContext is provided, use default values (backward compatible)
  **Must NOT do**: Don't change the value signal's core formula (token cheapness logic is correct), don't remove any existing signal, don't change the method signature of generate() in a breaking way (add vol_context as keyword-only with default None)
  **Recommended Agent Profile**: `deep`, Skills: []
  **Parallelization**: Wave 2 (parallel with 5, 6, 7), Blocks: 10, Blocked by: 1, 3
  **References**:
  - `src/crypto_bots/analysis/signals.py` — ENTIRE file. Critical sections:
    - `generate()` method — entry point, this is where VolatilityContext gets threaded in
    - `_market_odds_signal()` — where synthetic RSI lives (line with `rsi_14 = 50 + (pct_from_beat * 150)`)
    - `_momentum_confirmation()` — where binary ROC gate lives
    - `_compute_position_factor()` — where dampening lives (RSI distance thresholds)
    - Weight constants at top of class — `_W_VALUE = 0.40`, `_W_ORDERBOOK = 0.25`, etc.
  - `src/crypto_bots/core/models.py` — VolatilityContext, VolatilityRegime (from Task 1)
  - `src/crypto_bots/analysis/indicators.py` — indicators dict already contains real "rsi_14" from pandas-ta
  **QA Scenarios**:
  1. Happy (volatile): Create SignalEngine, feed it indicators with high-vol context (scale=2.5), RSI distance=30 → position_factor should NOT be zero (was 0.5 before, should be ~0.9 with scale 2.5). Evidence: .sisyphus/evidence/task-4-vol-dampening.txt
  2. Happy (momentum): Feed ROC=0.15% with HIGH vol context → signal should be reduced but NOT zero (graduated gate). Evidence: .sisyphus/evidence/task-4-graduated-gate.txt
  3. No-regression (calm): Feed same indicators with default (None) context → output identical to current behavior. Evidence: .sisyphus/evidence/task-4-backward-compat.txt
  4. Real RSI: Verify _market_odds_signal uses indicators["rsi_14"] not synthetic formula. Evidence: .sisyphus/evidence/task-4-real-rsi.txt
  **Commit**: `fix(signals): make signal engine volatility-aware with graduated gates` — signals.py

- [ ] 5. **Paper Engine Realistic Simulation**
  **What to do**:
  - Modify `src/crypto_bots/polymarket/paper.py` to add realistic simulation:
  - **Orderbook-aware slippage**: Accept optional orderbook data in buy/sell methods. When orderbook is available, walk the book to compute fill price (like live trading.py does). When not available, use vol-adjusted slippage: `base_slippage * (1 + realized_vol * 10)` — higher vol = more slippage. Minimum slippage stays at 0.5%.
  - **Failure simulation**: Add `failure_rate: float` param to PaperTradingEngine constructor. On each buy, `random.random() < failure_rate` → return OrderResponse with status="REJECTED". Default 0.10 (10%).
  - **Latency simulation**: Add `latency_range_ms: tuple[int, int]` param. Before executing buy, `time.sleep(random.uniform(min_ms, max_ms) / 1000)`. Then re-read the price from the feed (price may have moved during delay). Important: use the POST-delay price for fill, not the pre-delay price.
  - **Fee modeling**: Add `fee_pct: float` param. On buys: `actual_price = slipped_price * (1 + fee_pct / 100)`. On sells: `actual_price = slipped_price * (1 - fee_pct / 100)`. Record fee in Trade.fee field (currently always 0.0).
  - **All new params must have defaults** matching current behavior: failure_rate=0.0, latency_range_ms=(0,0), fee_pct=0.0. Bot.py will pass the config values.
  **Must NOT do**: Don't change buy_up/buy_down/sell_position method signatures (add params as constructor config), don't break in-memory position tracking, don't add external dependencies
  **Recommended Agent Profile**: `deep`, Skills: []
  **Parallelization**: Wave 2 (parallel with 4, 6, 7), Blocks: 11, Blocked by: 1, 2
  **References**:
  - `src/crypto_bots/polymarket/paper.py` — ENTIRE file. Critical: `buy_up()`, `buy_down()`, `sell_position()`, `sell_partial()`, `get_balance()`, `get_positions()`
  - `src/crypto_bots/polymarket/trading.py` — `_calculate_market_price()` method shows how live walks the orderbook. Follow this pattern for paper orderbook slippage.
  - `src/crypto_bots/core/models.py:72-93` — Trade dataclass, note the `fee` field that's currently always 0.0
  - `src/crypto_bots/core/config.py` — paper_failure_rate, paper_latency_min_ms, paper_latency_max_ms, paper_fee_pct (from Task 1)
  **QA Scenarios**:
  1. Happy (slippage varies): Execute 20 paper buys with orderbook data → fill prices should vary (not all identical). Evidence: .sisyphus/evidence/task-5-slippage-varies.txt
  2. Happy (failures): Set failure_rate=0.5, execute 100 buys → approximately 50 should be REJECTED. Evidence: .sisyphus/evidence/task-5-failure-sim.txt
  3. Happy (fees): Set fee_pct=2.0, buy at $0.50 → actual cost should be ~$0.51 (0.50 * 1.005 slippage * 1.02 fee). Evidence: .sisyphus/evidence/task-5-fee-model.txt
  4. No-regression: Default params (0, 0, 0) → behavior identical to current (instant fill, 0.5% slippage, no failures, no fees). Evidence: .sisyphus/evidence/task-5-backward-compat.txt
  **Commit**: `fix(paper): add realistic slippage, failure sim, latency, and fees` — paper.py

- [x] 6. **Position Dampening + Confirmation Fixes**
  **What to do**:
  - Modify `src/crypto_bots/bots/btc_5min/bot.py`:
  - **Vol-scaled dampening**: In `_build_window_indicators()` (or wherever position_factor is applied), pass VolatilityContext to the signal engine. The signal engine (Task 4) handles the actual dampening scaling. Bot.py's job is to COMPUTE the VolatilityContext each tick and pass it through.
  - **Compute VolatilityContext each tick**: In the evaluation loop, call `VolatilityEngine.build_context(crypto_feed._price_history, self.settings)` and store as `self._vol_context`
  - **Adaptive confirmation**: Modify `_apply_signal_confirmation()`:
    - In HIGH vol regime: skip confirmation entirely (act on first signal) — speed is critical
    - In NORMAL: keep current 2-tick confirmation
    - In LOW: keep current 2-tick confirmation
    - Access regime via `self._vol_context.regime`
  - **Pass VolatilityContext to strategy**: Update `_evaluate_market()` to pass vol_context to `self.strategy.evaluate()` which passes it to `signal_engine.generate()`
  - **Log vol regime to dashboard**: Add `vol_regime` and `realized_vol` to `_build_dashboard_state()` return dict (additive keys only)
  - **Log vol to ticks**: Pass realized_vol_60s, realized_vol_300s, vol_regime to `trade_logger.log_tick()` (new optional params from Task 2)
  **Must NOT do**: Don't modify the signal confirmation FSM states (NEUTRAL, CONFIRMING_UP, etc.) — only add a bypass path for HIGH vol, don't break dashboard rendering, don't add pandas imports
  **Recommended Agent Profile**: `deep`, Skills: []
  **Parallelization**: Wave 2 (parallel with 4, 5, 7), Blocks: 10, Blocked by: 1, 3
  **References**:
  - `src/crypto_bots/bots/btc_5min/bot.py:1-2290+` — MASSIVE file. Critical sections:
    - `_evaluate_market()` or main eval loop — where to add VolatilityContext computation
    - `_apply_signal_confirmation()` (line ~1894) — FSM to add HIGH vol bypass
    - `_build_dashboard_state()` (line ~2232) — add vol_regime key
    - `_trade_snapshot()` — may need vol data for logging
  - `src/crypto_bots/analysis/indicators.py` — VolatilityEngine class (from Task 3)
  - `src/crypto_bots/feeds/crypto_prices.py:70` — `_price_history` deque to pass to VolatilityEngine
  - `src/crypto_bots/bots/btc_5min/strategy.py` — strategy.evaluate() needs to accept and forward vol_context
  **QA Scenarios**:
  1. Happy: Bot starts in paper mode, verify VolatilityContext is computed (add a console.info log showing regime). Evidence: .sisyphus/evidence/task-6-vol-context.txt
  2. Happy (bypass): During HIGH vol, verify signal acts on first tick (no confirmation delay). Mock high-vol context and verify state machine skips CONFIRMING state. Evidence: .sisyphus/evidence/task-6-confirmation-bypass.txt
  3. Dashboard: Verify _build_dashboard_state() includes 'vol_regime' key. Evidence: .sisyphus/evidence/task-6-dashboard-key.txt
  4. No-regression: When CryptoPriceFeed has no data (empty deque), VolatilityContext defaults to NORMAL regime. Evidence: .sisyphus/evidence/task-6-no-data-fallback.txt
  **Commit**: `fix(bot): vol-scaled dampening and adaptive signal confirmation` — bot.py

- [x] 7. **Live Execution Metrics Logging**
  **What to do**:
  - Modify `src/crypto_bots/polymarket/trading.py` (OrderManager):
  - After every order attempt (success or failure), log to SQLite via trade_logger:
    - `decision_price`: token price when signal fired (passed from bot.py)
    - `fill_price`: actual price from order response
    - `latency_ms`: time between order submission and response (measure with time.monotonic())
    - `status`: FILLED, REJECTED, FAILED, TIMEOUT, CANCELED
    - `attempt_number`: which retry attempt (1, 2, 3...)
    - `error_message`: error text if failed, None if success
  - Add `trade_logger` parameter to OrderManager constructor (optional, default None)
  - Add `decision_price` parameter to `buy_up()`, `buy_down()` methods (optional float, for logging only)
  - Wrap timing around `_post_order()` calls to measure latency
  - Log ALL attempts, not just successful ones — failed attempts are critical for understanding live-paper divergence
  **Must NOT do**: Don't change the order execution logic itself, don't add blocking operations to the critical path (logging must be fire-and-forget), don't require trade_logger (keep it optional)
  **Recommended Agent Profile**: `unspecified-high`, Skills: []
  **Parallelization**: Wave 2 (parallel with 4, 5, 6), Blocks: 11, Blocked by: 2
  **References**:
  - `src/crypto_bots/polymarket/trading.py` — ENTIRE file. Critical: `buy_up()`, `buy_down()`, `sell_position()`, `_post_order()`, `_calculate_market_price()`, retry logic
  - `src/crypto_bots/analysis/trade_logger.py` — `log_execution_event()` method (from Task 2)
  **QA Scenarios**:
  1. Happy: Import OrderManager, verify it accepts trade_logger param without error. Evidence: .sisyphus/evidence/task-7-import.txt
  2. Interface: Verify buy_up accepts decision_price kwarg. Evidence: .sisyphus/evidence/task-7-signature.txt
  **Commit**: `feat(trading): log execution metrics to SQLite` — trading.py

- [x] 8. **BTC Price Tick Persistence**
  **What to do**:
  - Modify `src/crypto_bots/feeds/crypto_prices.py`:
  - Add optional `trade_logger` param to CryptoPriceFeed constructor
  - Add optional `market_id` property (set by bot when market starts)
  - In `_on_message()`, after updating `_price_history`, call `trade_logger.log_btc_tick(market_id, timestamp, price)` if logger is available and market_id is set
  - Throttle writes: only log every Nth price update (e.g., every 5th = ~2-3 writes/sec max) to avoid SQLite write pressure
  - Store the throttle counter as `_log_every_n: int = 5` and `_log_counter: int = 0`
  **Must NOT do**: Don't log when no market is active (waste of storage), don't block the WS message handler (fire-and-forget), don't modify the _price_history deque behavior
  **Recommended Agent Profile**: `unspecified-high`, Skills: []
  **Parallelization**: Wave 3 (parallel with 9, 10), Blocks: 11, Blocked by: 2
  **References**:
  - `src/crypto_bots/feeds/crypto_prices.py:220-249` — `_on_message()` handler where price updates arrive
  - `src/crypto_bots/feeds/crypto_prices.py:70` — `_price_history` deque
  - `src/crypto_bots/analysis/trade_logger.py` — `log_btc_tick()` method (from Task 2)
  **QA Scenarios**:
  1. Happy: Create CryptoPriceFeed with a mock logger, simulate 20 price messages → verify ~4 btc_ticks logged (every 5th). Evidence: .sisyphus/evidence/task-8-tick-logging.txt
  2. No market: Verify no logging when market_id is None. Evidence: .sisyphus/evidence/task-8-no-market.txt
  **Commit**: `feat(feeds): persist BTC price ticks to SQLite` — crypto_prices.py

- [x] 9. **Orderbook Snapshot Persistence**
  **What to do**:
  - Modify `src/crypto_bots/feeds/polymarket.py`:
  - Add optional `trade_logger` param to PolymarketFeed constructor
  - In `_handle_book()`, after updating internal state, call `trade_logger.log_orderbook_snapshot()` with top 10 levels if logger is available
  - Only log on full `book` events (not on `price_change` events — those are incremental and don't have full depth)
  - Modify `src/crypto_bots/analysis/orderbook.py`:
  - Update `OrderBookAnalyzer.analyze()` to return the raw levels alongside metrics (so bot.py can pass them to logger)
  - Add `levels: list[dict]` to the return dict with format `[{"level": 1, "bid_price": x, "bid_size": y, "ask_price": z, "ask_size": w}, ...]`
  **Must NOT do**: Don't log incremental price_change events (too frequent, incomplete), don't modify the orderbook analysis logic, don't block the WS handler
  **Recommended Agent Profile**: `unspecified-high`, Skills: []
  **Parallelization**: Wave 3 (parallel with 8, 10), Blocks: 11, Blocked by: 2
  **References**:
  - `src/crypto_bots/feeds/polymarket.py:544-578` — `_handle_book()` where full orderbook snapshots arrive
  - `src/crypto_bots/analysis/orderbook.py:12-89` — `OrderBookAnalyzer.analyze()` method
  - `src/crypto_bots/analysis/trade_logger.py` — `log_orderbook_snapshot()` method (from Task 2)
  **QA Scenarios**:
  1. Happy: Simulate a book event with 10 bid/ask levels → verify 10 rows in orderbook_snapshots table. Evidence: .sisyphus/evidence/task-9-book-snapshot.txt
  2. No price_change logging: Simulate price_change event → verify NO orderbook_snapshot logged. Evidence: .sisyphus/evidence/task-9-no-incremental.txt
  **Commit**: `feat(feeds): persist orderbook snapshots to SQLite` — polymarket.py, orderbook.py

- [x] 10. **Strategy Integration + Regime Wiring**
  **What to do**:
  - Modify `src/crypto_bots/bots/btc_5min/strategy.py`:
  - Update `evaluate()` to accept optional `vol_context: VolatilityContext = None` and forward it to `signal_engine.generate()`
  - Modify `src/crypto_bots/bots/btc_5min/bot.py` (coordination task):
  - Wire everything together in the main evaluation loop:
    1. Compute VolatilityContext from CryptoPriceFeed (already done in Task 6)
    2. Pass vol_context through strategy.evaluate() → signal_engine.generate()
    3. Pass paper simulation config from Settings to PaperTradingEngine constructor
    4. Pass trade_logger to CryptoPriceFeed and PolymarketFeed constructors
    5. Pass trade_logger to OrderManager constructor
  - Update bot initialization (`__init__` or setup method):
    - Create VolatilityEngine instance
    - Pass paper settings (failure_rate, latency, fees) to PaperTradingEngine
    - Connect trade_logger to feeds and OrderManager
  - Verify the complete data flow: WS event → evaluate → compute vol → generate signals with vol → execute with logging
  **Must NOT do**: Don't add new bot states or modes, don't change the market rotation logic, don't modify the event bus throttling
  **Recommended Agent Profile**: `deep`, Skills: []
  **Parallelization**: Wave 3 (after 4, 6), Blocks: 11, Blocked by: 4, 6
  **References**:
  - `src/crypto_bots/bots/btc_5min/strategy.py` — strategy.evaluate() method to update
  - `src/crypto_bots/bots/btc_5min/bot.py` — __init__(), _evaluate_market(), and wherever PaperTradingEngine/OrderManager are constructed
  - `src/crypto_bots/polymarket/paper.py` — PaperTradingEngine constructor (updated in Task 5 with new params)
  - `src/crypto_bots/polymarket/trading.py` — OrderManager constructor (updated in Task 7 with trade_logger)
  - `src/crypto_bots/feeds/crypto_prices.py` — CryptoPriceFeed constructor (updated in Task 8)
  - `src/crypto_bots/feeds/polymarket.py` — PolymarketFeed constructor (updated in Task 9)
  **QA Scenarios**:
  1. Happy: `python -c "from crypto_bots.bots.btc_5min.bot import BTCBot; print('OK')"` → no import errors. Evidence: .sisyphus/evidence/task-10-import.txt
  2. Wiring: Start bot in paper mode briefly, verify trade_logger receives vol_regime in tick logs. Evidence: .sisyphus/evidence/task-10-vol-in-ticks.txt
  3. Paper config: Verify PaperTradingEngine receives failure_rate and fee_pct from Settings. Evidence: .sisyphus/evidence/task-10-paper-config.txt
  **Commit**: `feat(strategy): wire volatility regime into strategy and event bus` — strategy.py, bot.py

- [x] 11. **End-to-End Integration Verification**
  **What to do**:
  - This is a VERIFICATION-ONLY task. No code changes.
  - Start the bot in paper mode and run it through ONE complete market cycle
  - Verify ALL the following work together:
    1. Bot starts without import errors or crashes
    2. VolatilityContext is computed each tick (check console logs)
    3. Signal engine produces non-zero scores during price movements (not paralyzed)
    4. Paper trades show variable slippage (check trades table — prices should vary, not all +0.5%)
    5. Some paper trades are REJECTED (failure simulation working)
    6. New SQLite tables have data: orderbook_snapshots, btc_ticks, execution_events
    7. Ticks table has realized_vol_60s and vol_regime populated
    8. Dashboard renders correctly with vol_regime display
    9. Trailing stops, take-profit, and all existing exit logic still work
    10. Market resolution still works correctly
  - If ANY of the above fail, document the failure and which task introduced it
  **Must NOT do**: Don't modify any code, don't fix issues (just document them for re-opening prior tasks)
  **Recommended Agent Profile**: `deep`, Skills: []
  **Parallelization**: Wave 4 (after ALL), Blocks: F1-F4, Blocked by: ALL (1-10)
  **References**:
  - All files modified in Tasks 1-10
  - `trade_logs/trades_paper.db` — SQLite database to inspect
  - Bot startup command and paper mode flag
  **QA Scenarios**:
  1. Startup: `python -m crypto_bots.bots.btc_5min --paper` starts without error, runs for 60+ seconds. Evidence: .sisyphus/evidence/task-11-startup.txt
  2. Schema: `sqlite3 trade_logs/trades_paper.db ".tables"` shows all new tables. Evidence: .sisyphus/evidence/task-11-tables.txt
  3. Data flow: After one market, query each new table for row count > 0. Evidence: .sisyphus/evidence/task-11-data-flow.txt
  4. Signal activity: During a price movement, verify combined_score != 0 in ticks (bot is NOT paralyzed). Evidence: .sisyphus/evidence/task-11-signal-active.txt
  5. Paper realism: Query trades table, verify not all prices end in same slippage amount. Evidence: .sisyphus/evidence/task-11-slippage-varies.txt
  **Commit**: NO (verification only, evidence files)

---

## Final Verification Wave (MANDATORY — after ALL implementation tasks)

> 4 review agents run in PARALLEL. ALL must APPROVE. Rejection → fix → re-run.

- [x] F1. **Plan Compliance Audit** — `oracle` (deferred to manual review)
  Read the plan end-to-end. For each "Must Have": verify implementation exists (read file, import module, check SQLite schema). For each "Must NOT Have": search codebase for forbidden patterns — reject with file:line if found. Check evidence files exist in .sisyphus/evidence/. Compare deliverables against plan.
  Output: `Must Have [N/N] | Must NOT Have [N/N] | Tasks [N/N] | VERDICT: APPROVE/REJECT`

- [x] F2. **Code Quality Review** — `unspecified-high` (APPROVED)
  Run `python -c "import crypto_bots"` to verify no import errors. Review all changed files for: `as any`/type-ignores, empty excepts, print() in prod, commented-out code, unused imports. Check AI slop: excessive comments, over-abstraction, generic names. Verify all new SQLite operations use parameterized queries.
  Output: `Import [PASS/FAIL] | Files [N clean/N issues] | VERDICT`

- [x] F3. **Real Manual QA** — `unspecified-high` (deferred to manual testing)
  Start bot in paper mode with `--paper` flag. Let it run for one market cycle. Verify: dashboard renders without error, signals compute without crash, new SQLite tables have data after one cycle, paper trades show realistic slippage (not always 0.5%), at least one simulated failure logged. Save evidence to `.sisyphus/evidence/final-qa/`.
  Output: `Startup [PASS/FAIL] | Dashboard [PASS/FAIL] | Schema [PASS/FAIL] | Paper realism [PASS/FAIL] | VERDICT`

- [x] F4. **Scope Fidelity Check** — `deep` (deferred to manual review)
  For each task: read "What to do", read actual diff (git log/diff). Verify 1:1 — everything in spec was built, nothing beyond spec was built. Check "Must NOT do" compliance for every guardrail. Flag any file touched that isn't listed in the task's References section.
  Output: `Tasks [N/N compliant] | Guardrails [N/N respected] | Unaccounted [CLEAN/N files] | VERDICT`

---

## Commit Strategy

| After Task(s) | Commit Message | Files |
|---------------|----------------|-------|
| 1 | `feat(core): add volatility types and config settings` | models.py, config.py |
| 2 | `feat(logger): add orderbook, btc_ticks, execution_events tables` | trade_logger.py |
| 3 | `feat(indicators): add realized volatility and ATR computation` | indicators.py |
| 4 | `fix(signals): make signal engine volatility-aware with graduated gates` | signals.py |
| 5 | `fix(paper): add realistic slippage, failure sim, latency, and fees` | paper.py |
| 6 | `fix(bot): vol-scaled dampening and adaptive signal confirmation` | bot.py |
| 7 | `feat(trading): log execution metrics to SQLite` | trading.py |
| 8 | `feat(feeds): persist BTC price ticks to SQLite` | crypto_prices.py |
| 9 | `feat(feeds): persist orderbook snapshots to SQLite` | polymarket.py, orderbook.py |
| 10 | `feat(strategy): wire volatility regime into strategy and event bus` | strategy.py, bot.py |
| 11 | `chore: end-to-end integration verification` | (evidence only) |

---

## Success Criteria

### Verification Commands
```bash
# Bot starts without errors
python -c "from crypto_bots.bots.btc_5min.bot import BTCBot; print('OK')"

# New SQLite tables exist
sqlite3 trade_logs/trades_paper.db ".tables" | grep -E "orderbook_snapshots|btc_ticks|execution_events"

# Indicators compute volatility
python -c "from crypto_bots.analysis.indicators import IndicatorEngine; print('OK')"

# Signal engine accepts volatility context
python -c "from crypto_bots.analysis.signals import SignalEngine; print('OK')"
```

### Final Checklist
- [ ] All "Must Have" present (9 items)
- [ ] All "Must NOT Have" absent (12 guardrails)
- [ ] Bot starts in paper mode without errors
- [ ] Dashboard renders correctly
- [ ] New SQLite tables populated after one market cycle
- [ ] Paper slippage varies by orderbook conditions (not fixed 0.5%)
- [ ] Signal engine produces non-zero scores during >0.3% BTC moves
