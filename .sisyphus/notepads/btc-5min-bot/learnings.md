# Learnings & Conventions

## [2026-03-02] Wave 1 Complete
- All foundation modules created successfully
- uv package manager working well (76 packages installed)
- Rich console integration verified with color-coded output
- Threading-based architecture confirmed (no asyncio)
- All models use stdlib dataclasses (no Pydantic)
- Rate limiter uses sliding window with thread-safe Lock
- Base classes use template method pattern for bot lifecycle

## [2026-03-02T00:32:32+09:00] Task 10 Trading Module
- Order wrappers should translate raw SDK errors into plain English `TradingError` messages for bot-facing UX.
- FOK execution path can be implemented with limit-order signing (`create_order`) and `post_order(..., OrderType.FOK)` for immediate fill-or-reject behavior.
- SDK timeout edge case (status_code=None) needs duplicate protection by checking `get_orders()` before retrying a failed order submission.
- Heartbeat should run in a daemon thread with `threading.Event.wait(interval)` for clean stop semantics and consistent 5s cadence.

## [2026-03-02T00:28:49+09:00] Task 8 Auth Integration
- Implemented Polymarket L1→L2 auth bootstrap with GNOSIS_SAFE-compatible `signature_type` and `funder` on the L2 client only.
- Credential cache at `~/.crypto-bots/credentials.json` now stores wallet-scoped encrypted payloads keyed by SHA-256(private key hash), and falls back to re-derivation when missing/invalid.
- Added 401 recovery path: if cached API creds are rejected, derive fresh creds, overwrite cache, and rebuild authenticated client.

## [2026-03-02] Task 11 BinanceFeed Implementation
- `ThreadedWebsocketManager` from python-binance: call `twm.start()` before `start_kline_socket()`, and `twm.stop()` to clean up. No asyncio needed.
- Kline WS message structure: `msg['k']` has `o/h/l/c/v/t/x` fields. All numeric values arrive as strings — must `float()` them.
- `kline['x']` is the closed flag — ONLY append to candle buffer when True. This is the critical gate for indicator accuracy.
- `kline['t']` is open timestamp in milliseconds — divide by 1000 for `datetime.fromtimestamp()`.
- Callback (`on_candle_close`) should be invoked OUTSIDE the lock to prevent deadlocks if callback accesses feed methods.
- `deque(maxlen=100)` auto-evicts oldest entries — no manual cleanup needed.
- Error messages from WS have `msg['e'] == 'error'` — handle gracefully, don't crash the feed.
- Console messages: "Connected to Bitcoin price feed" on start, "Bitcoin is at $84,521" on each closed candle.

## [2026-03-02] Task 12: PaperTradingEngine
- Position model `side` field is "BUY"/"SELL" (order side), NOT "YES"/"NO" (token side)
- Must track token side separately via dict key `(slug, "YES"|"NO")`
- Resolution logic must use token side from key, not `position.side`
- Slippage applied as multiplier: `price * (1 + 0.005)` — cap at 1.0 for binary markets
- Position averaging: weighted average entry price when adding to existing position
- `format_usd()` from console module handles negative amounts with "-$X.XX" format
- Paper trades use `uuid.uuid4().hex[:12]` for unique order IDs with "paper-" prefix

## [2026-03-02] Task 9: MarketDiscovery
- Gamma API `/events` endpoint returns events with nested `markets` array
- Event fields: `title`, `slug`, `markets[]`, `active`, `closed`
- Market fields: `conditionId`, `clobTokenIds` (JSON string array), `orderPriceMinTickSize`, `negRisk`, `question`, `endDate`, `acceptingOrders`
- `clobTokenIds` is always a JSON-encoded string array, e.g. `["abc123", "def456"]` — first element = yes token, second = no token
- BTC 5-minute up/down markets are ephemeral — they may not always be active in the API
- Gamma API does NOT support server-side title filtering — `?title=` param is ignored, must filter client-side
- `?tag=btc-5min` returns unrelated sports data (tags are unreliable for this use case)
- `?slug_contains=` is not a supported param — returns all events unfiltered
- `?neg_risk=true` filter works but BTC 5-min markets use neg_risk=false
- Cache empty results too (not just non-empty) to avoid hammering API
- basedpyright requires `dict[str, Any]` not `dict` for generic type args
- ET timezone: UTC-5 (EST) used as conservative default for time window conversion

## [2026-03-02] Task 15: SignalEngine
- Use explicit weighted class constants (`MOMENTUM_WEIGHT`, `ORDERBOOK_WEIGHT`, `ODDS_WEIGHT`) so strategy tuning is simple via subclass override.
- Keep each component output clamped to `[-1.0, 1.0]` before weighted sum to guarantee stable combined score bounds.
- Market-odds edge works cleanly by deriving technical UP probability from momentum/orderbook bias and comparing to implied market UP probability.
- Plain English reason strings should include all three components plus final score/action for easy console auditability.

## [2026-03-02] Task 14: OrderBook Analysis
- `OrderBookAnalyzer` computes 6 metrics: imbalance, spread, midpoint, bid_depth, ask_depth, pressure_ratio
- Imbalance calculated from top 5 levels: `bid_volume_top5 / (bid_volume_top5 + ask_volume_top5)`. Range 0-1. >0.6 = bullish, <0.4 = bearish
- Spread: `best_ask - best_bid`. Wide spread indicates market uncertainty
- Bid/Ask depth: sum of top 10 levels for each side
- Pressure ratio: `bid_depth / ask_depth`. >1.5 = strong buy pressure. Handle division by zero with default 1.0
- `snapshot_from_clob()` converts py-clob-client OrderBookSummary (with string price/size) to OrderBookSnapshot
- Console integration: verbose messages like "Order book leans toward UP (66% buying pressure)" when imbalance > 0.6
- All 6 metrics tested and verified with QA scenario

## [2026-03-02] Task 16: CLI Application
- Typer app created with Rich markup mode enabled
- `start` command accepts bot argument and all required flags (--paper, --amount, --verbose, --min-edge)
- All flags support environment variable overrides (PAPER_MODE, TRADE_AMOUNT, MIN_EDGE)
- Settings merge: load_settings() from env, then override with CLI flags
- Banner rendered with Rich Panel showing bot name, mode (PAPER/LIVE), amount, min edge
- Live mode warning uses input() prompt for confirmation before proceeding
- `status` command placeholder prints "Coming soon"
- Bot import wrapped in try-except to handle missing bot modules gracefully
- Entry point `crypto-bot = "crypto_bots.cli:app"` configured in pyproject.toml
- All CLI flags display correctly in --help output with proper defaults and env var references

## [2026-03-02] Task 13: IndicatorEngine
- pandas-ta v0.4.71b0 column naming: `RSI_14`, `EMA_9`, `EMA_21`, `ROC_5`, `BBL_20_2.0_2.0`, `BBM_20_2.0_2.0`, `BBU_20_2.0_2.0`, `VWAP_D`
- BBands naming includes both std AND ddof in name: `BB{type}_{length}_{std}_{ddof}` (both default 2.0)
- VWAP requires `pd.DatetimeIndex` — must set `df.index = pd.DatetimeIndex([c.timestamp for c in candles])` before calling `.ta.vwap()`
- VWAP without DatetimeIndex silently returns the original DataFrame (no error raised, just a warning printed)
- `import pandas_ta as ta` is needed to register the `.ta` accessor on DataFrames even though `ta` isn't called directly
- MIN_CANDLES = 21 (longest period indicator: EMA-21)
- All NaN values mapped to 0.0 in output dict for safe downstream consumption

## Dashboard Implementation (Task 17)

### Key Patterns
- **Rich Layout**: Use `Layout.split_column()` and `Layout.split_row()` for hierarchical panel arrangement
- **Panel Composition**: Combine Layout with Panel/Table for flexible dashboard structure
- **Color Coding**: Use style strings like "green", "red", "cyan", "yellow" for semantic coloring
- **Time Formatting**: Handle singular/plural forms ("1 second" vs "30 seconds")
- **Type Hints**: Always use `Dict[str, Any]` instead of bare `dict` for type safety

### Rich Component Usage
- `Layout`: Main container for arranging panels in grid
- `Panel`: Wraps content with title and border
- `Table`: Structured data display with columns
- `Text`: Colored text fragments with inline styling

### Dashboard Sections
1. **Market Panel** (3 lines): Market name, time remaining, status
2. **Price Panel** (3 lines): BTC price with trend arrow and 5-min change
3. **Signal Panel** (6 lines): Strategy signals with confidence-based coloring
4. **Position Table**: Open positions with entry/current/PnL columns
5. **Trade Log**: Last 10 trades with time, side, size, price, fee
6. **Summary Bar** (3 lines): Total PnL, win rate, trades, balance

### Color Scheme
- **Green**: Profit, UP trends, high confidence (≥80%)
- **Red**: Loss, DOWN trends, low confidence (<40%)
- **Cyan**: Info, neutral, medium-high confidence (60-80%)
- **Yellow**: Warning, medium confidence (40-60%)

### Time Formatting
Format: "X minute(s) Y second(s) left"
- Handle edge cases: 0 seconds, 1 second (singular), 60+ seconds
- Always include "left" suffix for clarity

### State Dictionary Keys
Required keys in state dict passed to `render()`:
- market_name, time_remaining_seconds, market_status
- btc_price, price_change_5min
- signals (list of dicts with name, value, confidence)
- positions (list of Position objects)
- trades (list of Trade objects)
- total_pnl, win_rate, trades_today, balance

### Lessons Learned
- Rich Layout is powerful for complex dashboard layouts
- Panel titles use markup: `[bold cyan]Title[/bold cyan]`
- Table styling applies to entire rows via `style=` parameter
- Empty data should show "—" placeholder, not crash
- Always validate hasattr() before accessing object attributes

## [2026-03-02] Task 18: BTC5MinBot Main Loop
- `BTC5MinBot` lifecycle wired through `BaseBot` with `setup()`, `run_loop()`, and `shutdown()` including heartbeat/feed cleanup and final paper PnL summary.
- `setup()` initializes all required components: MarketDiscovery, paper/live execution engine, BinanceFeed, IndicatorEngine, OrderBookAnalyzer, BTC5MinStrategy (SignalEngine wrapper), and BotDashboard.
- The loop runs full market lifecycle orchestration: discover current market, wait for start window, fetch orderbook and candles, generate indicators + orderbook metrics + market odds, evaluate strategy, execute trades, update Rich Live dashboard, detect close, resolve paper positions, rotate to next market.
- Guardrails implemented: no trading when less than 30 seconds remain, market exposure capped by `max_position_per_market`, and failed orders capped at 2 retries before skipping market.
- In paper mode, synthetic orderbook fallback keeps strategy loop operational without live CLOB dependency while still exercising the full decision/execution path.

## [2026-03-02] Task 20: Polish & Configuration

### Environment Variables (.env.example)
- Created `.env.example` with all 8 required variables documented:
  - PRIVATE_KEY, FUNDER_ADDRESS, PAPER_MODE, TRADE_AMOUNT, MIN_EDGE, POLL_INTERVAL, HEARTBEAT_INTERVAL, MAX_POSITION_PER_MARKET
- Added 5 advanced variables for completeness: CLOB_HOST, GAMMA_HOST, CHAIN_ID, SIGNATURE_TYPE, VERBOSE
- Each variable has helpful comments explaining purpose, defaults, and whether required for live vs paper mode
- No actual credentials in .env.example (only placeholders)

### Console Messages Review
- All console messages verified for plain English (no financial jargon)
- Color coding consistent across all modules:
  - info() = cyan ℹ️, success() = green ✅, warning() = yellow ⚠️, error() = red ❌
  - trade_buy() = bold green 🟢, trade_sell() = bold red 🔴
  - profit() = green, loss() = red
- Error messages are actionable with specific guidance:
  - "No internet connection detected. Please check your network and try again."
  - "Missing PRIVATE_KEY. Add it to your environment before running live mode."
  - "Missing FUNDER_ADDRESS. Add your funded wallet/proxy address for live mode."

### CLI Help Text
- Main help: "Prediction market trading bots" with clear command list
- Start command help is comprehensive:
  - BOT argument: "Bot type to start (e.g., 'btc-5min') [required]"
  - --paper flag: "Enable paper trading mode (no real money)"
  - --amount flag: "Trade amount in dollars [default: 5.0]"
  - --verbose flag: "Enable verbose logging"
  - --min-edge flag: "Minimum edge threshold for trades [default: 0.1]"
  - All flags show environment variable mappings and defaults

### Internet Connectivity Check
- Added `_check_internet_connectivity()` method to BTC5MinBot.setup()
- Attempts connection to Google's DNS server (8.8.8.8:53) with 3-second timeout
- On success: prints "Internet connection verified" (green)
- On failure: prints actionable error message and raises RuntimeError to prevent startup
- Prevents bot from starting without internet access (critical for live trading)

### Key Patterns
- `.env.example` should be committed to repo; users copy to `.env` and fill in credentials
- All user-facing messages go through BotConsole methods (never bare print())
- Error messages should be actionable, not just technical details
- CLI help text should show environment variable mappings for all configurable options
- Startup checks (like connectivity) should fail fast with clear error messages
