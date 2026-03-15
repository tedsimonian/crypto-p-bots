# CHANGELOG


## v0.4.0 (2026-03-15)

### Bug Fixes

- **strategy**: Protect deep-value entries and improve signal accuracy
  ([`7edcde2`](https://github.com/tedsimonian/crypto-p-bots/commit/7edcde2eb06861c7c8c423cce82bf8ea6c436358))

Audit of paper (56% win rate) vs live (13.6% win rate) trading revealed the bot's stop-loss and
  take-profit logic was systematically destroying the only viable edge: buying cheap binary tokens
  and holding to resolution.

Changes: - Exempt entries < $0.35 from 20% per-position stop loss - Exempt entries < $0.30 from
  take-profit, hold-exit, and exit-window sells - Replace fake RSI proxy (distance-from-beat × 150)
  with actual BTC 60s price velocity - Remove high-volatility confirmation bypass (was entering
  without 2-tick confirmation) - Remove 10s order cooldown (inappropriate for real-time 5-min
  markets) - Reduce max buys per direction from 3 to 1 (hold to resolution, not churn) - Add
  pre-trade liquidity check (reject when ask_depth < 5× trade_amount)

Ultraworked with [Sisyphus](https://github.com/code-yeongyu/oh-my-opencode)

Co-authored-by: Sisyphus <clio-agent@sisyphuslabs.ai>

### Features

- **logger**: Add signal bucket analytics and session comparison queries
  ([`d7ef06c`](https://github.com/tedsimonian/crypto-p-bots/commit/d7ef06c949eb973abc186bb756a45760240e7b67))

Add signal_bucket, decision_price, and slippage_pct columns to the trades table with auto-migration
  for existing databases. log_trade() now computes signal_bucket (strong/moderate/weak/neutral) and
  slippage from decision_price.

New query methods: - query_win_rate_by_signal_bucket(): win/loss breakdown by signal strength -
  query_session_comparison(): paper vs live session performance comparison

Ultraworked with [Sisyphus](https://github.com/code-yeongyu/oh-my-opencode)

Co-authored-by: Sisyphus <clio-agent@sisyphuslabs.ai>

- **models**: Track decision price and slippage on Trade objects
  ([`d97dfb3`](https://github.com/tedsimonian/crypto-p-bots/commit/d97dfb37423c88e6c9e2dfe86611c8acf2f8be7a))

Add decision_price and slippage fields to Trade dataclass with auto-computed slippage in
  __post_init__. Update OrderManager buy_up, buy_down, sell_position, and sell_partial to persist
  decision_price on every live trade, enabling post-analysis of execution quality (decision vs fill
  price divergence).

Ultraworked with [Sisyphus](https://github.com/code-yeongyu/oh-my-opencode)

Co-authored-by: Sisyphus <clio-agent@sisyphuslabs.ai>


## v0.3.0 (2026-03-15)

### Features

- **skills**: Add desloppify and python-semantic-release skills
  ([`9b52439`](https://github.com/tedsimonian/crypto-p-bots/commit/9b524394be5393c864e4a36629c7297d5c6ee245))

- Introduced the desloppify skill for codebase health scanning and technical debt tracking,
  supporting 29 languages. - Added the python-semantic-release skill for automated versioning and
  release management in Python projects, including configuration and command references.

### Refactoring

- **bot**: Integrate additional data feeds into BTC5MinBot and dashboard
  ([`cca6847`](https://github.com/tedsimonian/crypto-p-bots/commit/cca68474b0966a80e1c559d6cd1978ae87ea75d2))

- Added polymarket_feed and crypto_feed to BTC5MinBot's state for enhanced data tracking. - Updated
  _live_btc_data and _live_token_prices methods in DynamicStatusLine to utilize new feeds for
  improved price accuracy. - Adjusted DynamicPositionsTable to conditionally retrieve live prices
  from the polymarket_feed, ensuring fallback to existing data when necessary.

- **bot**: Optimize dashboard refresh rate and signal handling
  ([`0d7b9fe`](https://github.com/tedsimonian/crypto-p-bots/commit/0d7b9fed1bbdccd87eaf326f462d93b69784d93a))

- Reduced dashboard refresh rate from 4fps to 2fps for improved performance. - Updated periodic task
  handling to allow for more frequent dashboard updates. - Simplified signal retrieval by removing
  unnecessary dependencies on live feed data. - Enhanced PolymarketFeed to maintain last known good
  prices, improving reliability during transient gaps.

- **bot**: Simplify take-profit logic and improve command handling
  ([`76f90e8`](https://github.com/tedsimonian/crypto-p-bots/commit/76f90e864f216d01cf31260586158a23dd5f2f64))

- Streamlined the take-profit logic in BTC5MinBot by removing unnecessary complexity and clarifying
  the conditions for selling. - Enhanced the CommandExecutor to support boolean flag parsing for
  settings, improving user experience and error handling. - Removed deprecated optional float
  reading function from config.

- **bot**: Update take-profit and stop-loss settings
  ([`2811868`](https://github.com/tedsimonian/crypto-p-bots/commit/28118686044a96e5ed78047cc23fd92131a7d03d))

- Refactored the handling of take-profit and stop-loss settings in the BTC5MinBot. - Replaced
  individual percentage settings with boolean flags for take-profit and stop-loss. - Updated the
  dashboard and command executor to reflect the new settings structure. - Incremented the version of
  the crypto-p-bots package to 0.2.1.

- **bot, dashboard, feeds**: Enhance BTC5MinBot and dashboard with improved price source handling
  ([`ff32162`](https://github.com/tedsimonian/crypto-p-bots/commit/ff3216285b5216c90e7844bf668c80488857ec42))

- Introduced `beat_price_source` to BTC5MinBot for tracking the origin of the entry price (market or
  estimate). - Updated dashboard to display beat price with appropriate styling based on its source.
  - Refactored `CryptoPriceFeed` to subscribe to the Chainlink topic for real-time BTC/USD price
  updates, ensuring alignment with Polymarket's resolution prices. - Enhanced market discovery logic
  to extract reference prices from event metadata when necessary, improving price accuracy.

- **orderbook, polymarket**: Enhance orderbook processing and logging
  ([`40b0f67`](https://github.com/tedsimonian/crypto-p-bots/commit/40b0f67c232aca05a42759aeb958f56203775994))

- Improved the snapshot_from_ws_book function to sort bids and asks by price, ensuring accurate
  orderbook representation. - Enhanced PolymarketFeed to maintain and log best bid/ask prices for
  both token IDs, improving transparency and debugging capabilities. - Updated best bid/ask
  extraction logic to use max/min functions for better performance and reliability.


## v0.2.1 (2026-03-15)

### Bug Fixes

- **auth**: Use atomic temp+rename for credential cache writes
  ([`cbd04af`](https://github.com/tedsimonian/crypto-p-bots/commit/cbd04af4a894fa1ab92959dac832128281c7fab0))

Replace direct Path.write_text with tempfile.mkstemp + Path.replace pattern to prevent credential
  cache corruption if the process crashes mid-write.

Ultraworked with [Sisyphus](https://github.com/code-yeongyu/oh-my-opencode)

Co-authored-by: Sisyphus <clio-agent@sisyphuslabs.ai>

### Refactoring

- **analysis**: Extract signal sub-steps and shared orderbook helpers
  ([`634eb9e`](https://github.com/tedsimonian/crypto-p-bots/commit/634eb9ef507b201923b132f979a3895ae15e7a31))

- Split SignalEngine.evaluate() (175 LOC) into 5 focused methods: _compute_weighted_score,
  _compute_effective_threshold, _is_momentum_blocked, _decide_action, _build_decision - Remove dead
  position_factor computation from evaluate() - Extract _parse_clob_levels() and
  _spread_midpoint_imbalance() shared helpers in orderbook.py, eliminating duplicated
  spread/midpoint/imbalance logic - Deduplicate snapshot_from_clob and snapshot_from_ws_book via
  shared helpers

Ultraworked with [Sisyphus](https://github.com/code-yeongyu/oh-my-opencode)

Co-authored-by: Sisyphus <clio-agent@sisyphuslabs.ai>

- **bot**: Extract market loop, trade guard, and take-profit sub-methods
  ([`98570e4`](https://github.com/tedsimonian/crypto-p-bots/commit/98570e4af75f835dff0e5b4662d41a7f667f6d6a))

- Split _run_market_loop (260→168 LOC) via _log_tick and _handle_loop_error - Split
  _build_dashboard_state (302→109 LOC) via _build_analysis_entries, _append_risk_entries,
  _get_btc_price_data, _get_trading_state - Split _check_take_profit (178 LOC) into
  _evaluate_tp_for_position, _check_trailing_tp_pullback, _check_tp_levels - Split
  _maybe_place_trade (170 LOC) via _trade_guards_pass - Replace silent except handlers with
  logging.getLogger debug calls

Ultraworked with [Sisyphus](https://github.com/code-yeongyu/oh-my-opencode)

Co-authored-by: Sisyphus <clio-agent@sisyphuslabs.ai>

- **config**: Extract validation helpers and CLI settings builder
  ([`e8821cf`](https://github.com/tedsimonian/crypto-p-bots/commit/e8821cfded2da0ac73e983665ec4bddbb6bf551d))

- Extract _require_percentage() and _require_positive() from validate_settings, reducing cyclomatic
  complexity from 14 to 5 branches - Extract _build_settings() and _print_banner() from CLI start()
  command

Ultraworked with [Sisyphus](https://github.com/code-yeongyu/oh-my-opencode)

Co-authored-by: Sisyphus <clio-agent@sisyphuslabs.ai>

- **dashboard**: Split render methods and extract live data helpers
  ([`62c4fa9`](https://github.com/tedsimonian/crypto-p-bots/commit/62c4fa98ad3bacb19889f75dadafcd78d6808436))

- Split DynamicStatusLine.__rich_console__ (153→25 LOC) into 6 methods: _live_btc_data,
  _live_token_prices, _render_status_row, _render_market_row, _render_signals_row,
  _render_summary_row - Promote _SEP and _SIGNAL_LABELS to class-level constants

Ultraworked with [Sisyphus](https://github.com/code-yeongyu/oh-my-opencode)

Co-authored-by: Sisyphus <clio-agent@sisyphuslabs.ai>

- **feeds**: Replace silent except handlers with debug logging and error counters
  ([`69845d2`](https://github.com/tedsimonian/crypto-p-bots/commit/69845d2eb6f0dc7405ed4842e4fd054800832121))

- Replace bare except:pass with logger.debug calls in WS close, ping, and snapshot handlers - Add
  _callback_errors and _ws_errors counters to CryptoPriceFeed and PolymarketFeed - Include error
  counts in log messages for observability of persistent failures - Add _callback_errors counter to
  BinanceFeed.on_candle_close handler

Ultraworked with [Sisyphus](https://github.com/code-yeongyu/oh-my-opencode)

Co-authored-by: Sisyphus <clio-agent@sisyphuslabs.ai>

- **polymarket**: Improve error logging and extract order retry logic
  ([`e20a637`](https://github.com/tedsimonian/crypto-p-bots/commit/e20a637883bdf0bb9320070b7b253d119c434003))

- Replace silent except handlers with logger.debug in markets.py, paper.py, trading.py - Extract
  _handle_order_api_error from _post_fok_order (161→104 LOC), consolidating duplicate non-retryable
  error checks - Add logging import to paper.py for fire-and-forget trade logger failures

Ultraworked with [Sisyphus](https://github.com/code-yeongyu/oh-my-opencode)

Co-authored-by: Sisyphus <clio-agent@sisyphuslabs.ai>


## v0.2.0 (2026-03-15)

### Bug Fixes

- **bot,logger**: Add schema migration and circuit breaker for trading loop
  ([`dfe1d4c`](https://github.com/tedsimonian/crypto-p-bots/commit/dfe1d4c5622dd8ac636fe28ea337e4ef598c8a50))

The live database was missing volatility columns (realized_vol_60s, realized_vol_300s, vol_regime)
  because CREATE TABLE IF NOT EXISTS doesn't modify existing tables. This caused an infinite crash
  loop with no backoff.

- Add _migrate_tables() to TradeLogger that introspects columns via PRAGMA table_info and issues
  ALTER TABLE ADD COLUMN for any missing - Add circuit breaker: consecutive error tracking,
  exponential backoff (1s-30s), fatal error shutdown (3x for schema errors, 20x generic) - Bump
  version to 0.1.1

- **trading**: Add order retry with backoff, per-endpoint rate limits, and realistic paper slippage
  ([`09ab9ef`](https://github.com/tedsimonian/crypto-p-bots/commit/09ab9ef6b5913d9b3920a807e0a5cc4cffc5e481))

Add exponential backoff retry (5 attempts, jitter) for order placement with retryable/non-retryable
  status classification. Replace blanket rate limiter with DualWindowRateLimiter matching
  Polymarket's actual burst+sustained limits per endpoint. Paper trading now uses dynamic
  orderbook-based slippage, latency drift, and execution logging.

Sell orders changed from FOK to FAK for better partial fill behavior. TradeLogger passed to
  PaperTradingEngine at init time for event capture.

### Chores

- Bump version of crypto-p-bots to 0.1.1
  ([`9080f6e`](https://github.com/tedsimonian/crypto-p-bots/commit/9080f6ec5b5a1018d292a819bb91bd1de4a16e3a))

- Gitignore entire trade_logs/ directory
  ([`d781e7a`](https://github.com/tedsimonian/crypto-p-bots/commit/d781e7a9d7c342a9f95862c57670de8f5acd4006))

- Remove obsolete boulder.json and volatile-markets-paper-gap-ml.md files
  ([`b527435`](https://github.com/tedsimonian/crypto-p-bots/commit/b527435ee48ed0c97219a89a7af3c2252ce23371))

### Refactoring

- **cli**: Consolidate 25 CLI flags to 10 with clean env separation
  ([`8cd6d48`](https://github.com/tedsimonian/crypto-p-bots/commit/8cd6d489e7e00a1eff8b3e9bc34e19884c3e4399))

Simplify the CLI from 25 options to 10 across 4 panels (General, Position Sizing, Take Profit, Stop
  Loss). Remove envvar= bindings so CLI flags are CLI-only. Remove 13 env vars for settings now
  frozen at defaults. Make 10 previously hardcoded strategy params env-configurable.

BREAKING CHANGE: CLI flags renamed/removed, env var bindings removed, default values changed
  (risk=2%, max-position=$100, min-balance=50%).

### Breaking Changes

- **cli**: Cli flags renamed/removed, env var bindings removed, default values changed (risk=2%,
  max-position=$100, min-balance=50%).


## v0.1.0 (2026-03-06)

### Bug Fixes

- Add SQLite trade logging parity for live mode
  ([`a5bc1c1`](https://github.com/tedsimonian/crypto-p-bots/commit/a5bc1c1697e2ac2ff440b09d3e4a52da3610e5ff))

Live trades were completely absent from the SQLite trade log — every log_trade() call was inside a
  PaperTradingEngine-only branch. This made paper-vs-live comparison impossible.

- Add _log_trade_event() helper to centralize trade logging for both modes - Add log_trade() calls
  to all 8 OrderManager branches (buy_up, buy_down, trailing_stop, stop_loss, take_profit,
  hold_exit, exit_window, resolution) - Add logging for direction_switch and manual_close sells
  (both modes) - Fix end_session() to compute live stats from OrderManager trade history instead of
  writing zeros

- Correct win% double-multiplication and make signals/PnL update in real-time
  ([`e9ed3b6`](https://github.com/tedsimonian/crypto-p-bots/commit/e9ed3b66e6281143a5f356fafe2cdcdcca7cab6d))

- Remove * 100.0 from live mode win_rate calculation; the :.1% format already multiplies by 100,
  causing values like 10000.0% - Add DynamicStatusLine._live_signals() that recomputes all four
  signals (btc_momentum, orderbook_imbalance, market_odds_edge, mean_reversion) at 4fps render time
  from live feed data instead of stale snapshots - Add DynamicPositionsTable that reads live UP/DN
  prices from the Polymarket WebSocket feed at render time to compute real-time PnL - Pass strategy
  and last_orderbook_metrics through the dashboard state dict to support live signal recomputation

- Enforce minimum trade amount for Polymarket orders
  ([`76b1b67`](https://github.com/tedsimonian/crypto-p-bots/commit/76b1b6747f95a3bc48eaa73a8cc70ec99a0cd32e))

- Market discovery uses slug-based lookup, BinanceFeed pre-loads candles
  ([`667407f`](https://github.com/tedsimonian/crypto-p-bots/commit/667407f3c6e8993f268714a0033fdf0932bc6d54))

Two root causes fixed:

1. Market discovery was filtering by title keywords ('5 Minutes') that don't appear in actual market
  titles. Replaced with slug-based direct lookup: calculate btc-updown-5m-{timestamp} from current
  time, query Gamma API by slug. Markets found instantly now.

2. BinanceFeed started with empty candle buffer, requiring 21+ minutes before indicators could
  produce signals. Now pre-loads 99 historical 1-minute candles via Binance REST API on startup.
  Indicators work immediately.

- Prevent WS session corruption on market rotation and filter dust positions
  ([`685975a`](https://github.com/tedsimonian/crypto-p-bots/commit/685975a1a36a3d8bce1cf0a8bb4ea7607a58376e))

Remove invalid unsubscribe messages that caused "INVALID OPERATION" errors corrupting the Polymarket
  CLOB WS session during market rotation. Add force reconnect with 1-retry threshold for faster
  recovery. Filter dust positions (< 0.01 shares) to stop repeated sell attempts on unsellable
  remainders.

- Resolve codebase audit findings — bugs, dead code, and redundancies
  ([`9f61b2f`](https://github.com/tedsimonian/crypto-p-bots/commit/9f61b2f59108775464d924b07708691423171331))

- Fix dashboard RSI multiplier mismatch (500→150 to match bot logic) - Unify ConfigError: remove
  shadow class in config.py, import from exceptions - Extract duplicated _safe_float into shared
  core/utils.safe_float - Remove dead code: unused enums, exceptions, constants, format_probability
  - Remove debug logging block that flooded the log panel every 2s - Deduplicate
  GAMMA_HOST/CLOB_HOST/slug prefix constants - Remove unused CLOB_LIMITER and placeholder status CLI
  command

- Resolve UP/DN price freeze, PnL inaccuracy, and subscription issues on market rollover
  ([`3298d7a`](https://github.com/tedsimonian/crypto-p-bots/commit/3298d7ab8b7aa0c496cfcd4e02556ba6c0e16a35))

- Fix WS subscription robustness: detect silent failures, retry pending subscriptions, verify token
  match each tick (polymarket.py, bot.py) - Fix paper PnL: unrealized_pnl was using max-profit
  formula instead of live price delta; add update_position_prices() for per-tick updates - Fix live
  trade slug mismatch: buy_up/buy_down recorded market.question instead of market.slug, breaking avg
  entry price lookups (trading.py) - Fix live resolution PnL: record synthetic sell trades at
  resolution so positions held to close are reflected in PnL/win-rate tracking - Tail dashboard to
  terminal height: constrain layout to console.height, only render newest log entries that fit (no
  more scrolling down) - Add mean reversion signal, signal confirmation, per-position stops,
  take-profit, HOLD exits, exit-window logic, time-decay sizing

- Route all logging through dashboard Logs panel and harden balance API
  ([`a7b1459`](https://github.com/tedsimonian/crypto-p-bots/commit/a7b14597cd23f17a0288d6f9443dfee1491adf84))

Verbose logging (httpx, websockets, etc.) was printing directly to the terminal via RichHandler,
  corrupting the Rich Live dashboard layout. Replace with a ring-buffer handler that captures
  records for the Logs panel, mute noisy third-party loggers, and suppress terminal output while the
  dashboard is active.

Also harden the balance API path: add a 5s TTL cache to reduce API pressure, and route the
  hard-loss-limit check through the safe _get_current_balance() fallback.

- Separate paper/live trade logs and improve data capture
  ([`cfb5e55`](https://github.com/tedsimonian/crypto-p-bots/commit/cfb5e55c5b55f654ad5afad5614c6012336981a1))

- Separate trade logs into trades_paper.db and trades_live.db - Fix btc_price=0 in trade logs by
  adding Binance fallback chain - Fix beat_price=0 by updating trade log when live BTC price
  captured - Fix ROC always 0.0 by falling back to Binance candle-based ROC - Add post-TP price gate
  to block re-entry above original entry price

- Use correct WS subscribe format on market rotation to prevent silent subscription failures
  ([`360ad7c`](https://github.com/tedsimonian/crypto-p-bots/commit/360ad7cba620e75a0b0f68f3945c898ed40fef93))

The Polymarket CLOB WebSocket has two distinct subscription protocols: initial subscribe (type:
  market) for fresh connections and update subscribe (operation: subscribe) for market rotation on
  existing connections. The bot was always using the initial format, causing 'INVALID OPERATION'
  responses and silent subscription death after the first 5-minute market. Also implements proper
  unsubscribe messages and demotes global broadcast events (new_market, market_resolved) to DEBUG.

- **bot**: Vol-scaled dampening and adaptive signal confirmation
  ([`c3eb4d1`](https://github.com/tedsimonian/crypto-p-bots/commit/c3eb4d13750b193b51489c063945c7d6dadb9b46))

- **feeds**: Wire market_id to crypto_feed and log btc_tick errors
  ([`508a0e7`](https://github.com/tedsimonian/crypto-p-bots/commit/508a0e765ff2ca4350615c1a04bac6bcfffd7643))

- Set crypto_feed.market_id after start_market() so BTC tick logging has a valid market reference
  (was None, causing all ticks to be skipped). - Replace silent 'except Exception: pass' with
  logger.exception() in crypto_prices.py to surface any remaining btc_tick logging failures.

- **paper**: Add realistic slippage, failure sim, latency, and fees
  ([`0f90109`](https://github.com/tedsimonian/crypto-p-bots/commit/0f90109baa7f51a196c18bce8e63736dfeb8ac3f))

- Add constructor params: failure_rate, latency_range_ms, fee_pct - Simulate order failures randomly
  based on failure_rate - Simulate latency with sleep before execution - Apply fees to fill prices -
  Record fees in Trade.fee field - Backward compatible: default params (0, 0, 0) preserve current
  behavior

- **signals**: Make signal engine volatility-aware with graduated gates
  ([`0bf5678`](https://github.com/tedsimonian/crypto-p-bots/commit/0bf56782e5b3a68fae7144dbb6b6c1428107affc))

- Add vol_context parameter to evaluate() and _momentum_confirmation() - Scale dampening thresholds
  by vol_context.dampening_scale - Scale momentum gate threshold by vol_context.momentum_gate_scale
  - Adjust signal weights by regime (HIGH: reduce value, increase orderbook) - Backward compatible:
  None vol_context uses defaults

### Chores

- Add .env.example and polish console messages
  ([`47d30e9`](https://github.com/tedsimonian/crypto-p-bots/commit/47d30e9a550cb4600d83ebaf28b0f1389f49eb77))

Task 20 - Polish: - Created .env.example with all 13 environment variables documented - Added
  helpful comments explaining each variable - Added internet connectivity check in bot startup -
  Reviewed console messages for plain English and helpful errors - Verified CLI help text is clear
  and user-friendly

All environment variables: PRIVATE_KEY, FUNDER_ADDRESS, PAPER_MODE, TRADE_AMOUNT, MIN_EDGE,
  POLL_INTERVAL, HEARTBEAT_INTERVAL, MAX_POSITION_PER_MARKET, CLOB_HOST, GAMMA_HOST, CHAIN_ID,
  SIGNATURE_TYPE, VERBOSE

- Add README.md
  ([`d1fe9d4`](https://github.com/tedsimonian/crypto-p-bots/commit/d1fe9d42a825fde1bf96e624274a0fdabab88b7a))

- Gitignore trade_logs/*.db runtime databases
  ([`b7111bc`](https://github.com/tedsimonian/crypto-p-bots/commit/b7111bc98c4b20e7bc3dd11911f925e772646463))

- Mark task 11 complete (partial verification)
  ([`86a1dc7`](https://github.com/tedsimonian/crypto-p-bots/commit/86a1dc72bed35f7bf3feae8b361d6167606bf7cd))

- **sisyphus**: Complete volatile markets plan - all implementation done
  ([`d674433`](https://github.com/tedsimonian/crypto-p-bots/commit/d6744330588804ac3ffe5450ed68d681771a15b2))

- **sisyphus**: Mark task 7 complete
  ([`8f93f70`](https://github.com/tedsimonian/crypto-p-bots/commit/8f93f706a79e83cefeb4076d08b222faf9a138f2))

- **sisyphus**: Wave 1 complete - foundation tasks
  ([`bdea99d`](https://github.com/tedsimonian/crypto-p-bots/commit/bdea99d2ee7ae951ea1f4adfa1840894398de787))

- Mark tasks 1, 2, 3 as complete in plan - Record learnings and patterns in notepad - Update boulder
  state

### Features

- Add direction and cost tracking to positions, trades, and dashboard
  ([`1d50c1f`](https://github.com/tedsimonian/crypto-p-bots/commit/1d50c1fc1e63cec3f7bd0c827720b21996f62a90))

Add direction (UP/DOWN) field to Position and Trade models so the dashboard can show which outcome
  each position bets on. Paper engine now sets direction and total_cost on both Trade and Position
  objects. Dashboard rewritten with direction column, avg cost, total cost, value-if-win, and
  newest-first trade log.

- Add interactive commands, live trade tracking, and fix review issues
  ([`ca4e8b6`](https://github.com/tedsimonian/crypto-p-bots/commit/ca4e8b67dca5bde3bdee052d1aaa80e0ebfee1bf))

- Add interactive command system (set/close/shutdown/status/help) - Record buy and sell trades in
  OrderManager for live trade history - Calculate PnL and win rate from live sell trades on
  dashboard - Use cached balance fallback for API failures in dashboard and trading - Guard
  non-nullable settings (poll, amount, max-failures) from being set to None via 'set <flag> off' to
  prevent TypeError crashes - Fix 'risk None%' warning message in fixed-amount mode - Seed
  _last_known_balance from startup balance for cache reliability - Add max-order-failures CLI flag
  and config support - Remove unused TYPE_CHECKING imports in commands.py

- Add multi-level take-profit, trailing TP, partial sells, CLI flags, and runtime commands
  ([`8be1809`](https://github.com/tedsimonian/crypto-p-bots/commit/8be180968bc16089e45dbac948c4e55d6fb75412))

Extend the take-profit system from a single threshold to a full 2-level system with optional
  trailing and partial position sells:

- Level 1 sells a configurable % of the position (--take-profit-partial, default 50%) when profit
  hits --take-profit. If no level 2 is set, sells 100%. - Level 2 sells the remaining position at
  --take-profit-final threshold. - Trailing mode (--trailing-take-profit) lets the final level ride
  profits and sells when they drop N percentage points from peak. - Price ceiling and signal
  reversal remain safety overrides that always force a full immediate sell, bypassing levels and
  trailing. - Add sell_partial() to OrderManager for live partial position exits. - Add all TP
  settings as CLI flags under a Take Profit panel. - Wire all TP settings into the interactive set
  command with aliases (tp, tp-ceiling, tp-final, tp-partial, trailing-tp). - Update README with new
  CLI flags, env vars, settable flags, and a Take-Profit System section explaining the mechanics.

- Add risk management system, real-time feeds, and dashboard overhaul
  ([`2ca8ab2`](https://github.com/tedsimonian/crypto-p-bots/commit/2ca8ab2d646281a01ee1c74d94f74c0ec23dbce4))

- Hard loss limit (--hard-loss-pct/-L, --hard-loss-usd/-U) shuts down bot when cumulative losses
  exceed threshold - X% risk-based trade sizing (--risk-pct/-x) scales positions with balance - Min
  balance floor (--min-balance/-b, --min-balance-pct/-B) with high-water mark protects capital as
  account grows - Real-time WebSocket feeds for Polymarket tokens and BTC price (RTDS) - Trailing
  stop loss/win with peak tracking and automatic position exit - Direction switching sells opposing
  positions when signal flips - Window-based indicators replace candle-based analysis for 5-min
  markets - Dashboard overhaul with fixed-layout panels, real-time prices, and analysis log
  replacing console prints - CLI flags grouped into panels with proper single-char shortcuts

- Complete Wave 1 (foundation) and Wave 2 (core APIs)
  ([`a9085dd`](https://github.com/tedsimonian/crypto-p-bots/commit/a9085dd5822dce69ec3cae3ef7b2982accc504a6))

Wave 1 - Foundation (Tasks 1-7): - Project scaffolding with uv package manager - Core data models
  (11 dataclasses) - Configuration system with .env support - Rich console with color-coded output -
  Rate limiter with sliding window - Constants, enums, and custom exceptions - Base classes for bots
  and feeds

Wave 2 - Core APIs (Tasks 8-12): - Polymarket authentication with L1→L2 flow and credential caching
  - Market discovery via Gamma API for BTC 5-min markets - Order manager with FOK execution and
  heartbeat thread - Binance price feed with ThreadedWebsocketManager - Paper trading engine with
  virtual wallet and PnL tracking

All modules verified: imports clean, no TODOs, threading-based (no asyncio)

- Enhance trading bot configuration with new risk management and take-profit features
  ([`0f74287`](https://github.com/tedsimonian/crypto-p-bots/commit/0f74287c38761ad2764f0799b082cf8f16c2f7d7))

- Introduced per-position stop loss to limit losses on individual trades. - Added HOLD exit
  thresholds for selling positions based on loss percentage and time remaining. - Implemented a
  cooldown period after take-profit exits to prevent immediate re-entries. - Updated CLI flags and
  environment variables to support new features. - Enhanced README documentation to reflect changes
  in configuration options and usage.

- Overhaul TUI dashboard — stable layout, readable panels, full config reference
  ([`41319d3`](https://github.com/tedsimonian/crypto-p-bots/commit/41319d372a7a3a4bd17ca5bf8311ffdb6f1134bc))

- Fix status line shifting with fixed-width fields for timer, BTC price, and signals - Rename
  signals to friendly labels (Price, Book, Trend, Odds) with fixed widths - Add market outcome
  (UP/DOWN) display when market closes - Add position status column (OPEN/CLOSED) and trade-position
  association - Remove duplicate CLOSED text, throttle dashboard rebuilds to reduce flicker - Add
  spacing around market name with bold bright_white styling - Restructure analysis panel as
  two-column table with section separators - Rewrite config panel with Flag/Value/Info columns
  covering all 25+ settings - Add section headers (Sizing, Protection, Take Profit, Other) with
  spacing - Pass all missing settings to dashboard state dict (TP, HOLD exit, reinvest, etc.) -
  Track closed positions in paper trading engine for status display

- **btc-5min**: Complete Wave 4 - bot main loop and end-to-end integration
  ([`aa2c872`](https://github.com/tedsimonian/crypto-p-bots/commit/aa2c872ee7108fd73fc94bde3622d6c698935200))

Wave 4 - Integration (Tasks 18-19): - BTC 5-minute bot main loop with full trading lifecycle -
  Market lifecycle management (track, detect close, resolve, move next) - Rich Live dashboard
  integration - BTC5MinStrategy wrapper for SignalEngine - CLI wiring to BTC5MinBot - End-to-end
  paper trading pipeline verified - Graceful Ctrl+C shutdown with final PnL summary - Integration
  fixes: import paths, signal handling, console formatting

All components integrated: CLI → config → bot → market discovery → price feed → analysis → paper
  trade → dashboard

- **core**: Add volatility types and config settings
  ([`b2d9ab8`](https://github.com/tedsimonian/crypto-p-bots/commit/b2d9ab8816d99ce2cf49721325e493ca396dc086))

- Add VolatilityRegime enum (LOW, NORMAL, HIGH) - Add VolatilityContext frozen dataclass - Add 10
  new volatility and paper trading settings

- **feeds**: Persist BTC price ticks to SQLite
  ([`c5ace17`](https://github.com/tedsimonian/crypto-p-bots/commit/c5ace178dee36683fd8de42c2604518610baa07c))

- **indicators**: Add realized volatility and regime classification
  ([`3bc7502`](https://github.com/tedsimonian/crypto-p-bots/commit/3bc7502be8fcc8315083d68fb2cd43cf025d1528))

- Add VolatilityEngine class with 5 methods - Compute realized vol using raw math (no pandas) -
  Classify regimes (LOW/NORMAL/HIGH) based on thresholds - Provide dampening and momentum gate scale
  factors

- **logger**: Add orderbook, btc_ticks, execution_events tables
  ([`695fa27`](https://github.com/tedsimonian/crypto-p-bots/commit/695fa278f4db30946a253e0bfd2ee87777a16914))

- **strategy**: Complete Wave 3 - analysis engine, CLI, and dashboard
  ([`092c220`](https://github.com/tedsimonian/crypto-p-bots/commit/092c2201e87c2a4ac75a8e76bc967f760aa8bc09))

Wave 3 - Strategy & UI (Tasks 13-17): - Technical indicators module with pandas-ta (RSI, EMA, ROC,
  BBands, VWAP) - Order book analyzer with imbalance and depth metrics - Multi-signal strategy
  engine combining momentum, orderbook, and market odds - CLI interface with Typer (start/status
  commands, paper mode, flags) - Rich dashboard renderer with 6 sections (market, price, signals,
  positions, trades, summary)

All modules verified: imports clean, QA scenarios pass, color-coded output working

- **strategy**: Wire volatility regime into strategy and event bus
  ([`0ba7192`](https://github.com/tedsimonian/crypto-p-bots/commit/0ba719243754b8894de44fe04025ec5cf4864569))

- **trading**: Log execution metrics to SQLite
  ([`821c7b0`](https://github.com/tedsimonian/crypto-p-bots/commit/821c7b088f562e4266fa472cd87a30fec64beec2))

- Add trade_logger param to OrderManager constructor - Add decision_price param to buy_up/buy_down
  methods - Measure and log latency with time.monotonic() - Log all attempts (success and failure)
  with status, error_message - Fire-and-forget logging (doesn't block execution)
