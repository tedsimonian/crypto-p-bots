# Polymarket BTC 5-Minute Prediction Market Bot

## TL;DR

> **Quick Summary**: Build a multi-bot Python framework for trading Polymarket prediction markets, with the first bot targeting BTC 5-minute up/down markets using a combined multi-signal strategy (market odds analysis, order book imbalance, BTC momentum). Includes paper trading mode, beautiful CLI with color-coded Rich console output, and configurable trade sizing.
> 
> **Deliverables**:
> - Multi-bot Python framework with shared core (auth, trading, config, console)
> - BTC 5-minute prediction market bot (first bot plugin)
> - Paper trading mode with simulated execution
> - CLI with `start` and `status` commands, `--paper`/`--amount`/`--verbose` flags
> - Real-time color-coded dashboard (Rich Live) with plain English messages
> 
> **Estimated Effort**: Large
> **Parallel Execution**: YES - 5 waves
> **Critical Path**: Task 1 → Task 8 → Task 10 → Task 18 → Task 19 → Final Verification

---

## Context

### Original Request
Build Python-based trading bots for Polymarket prediction markets, starting with BTC 5-minute up/down markets. CLI tool with paper trading mode, verbose color-coded console output in plain English. Multi-bot framework from day one. Bot should access user's existing funded Polymarket account (MetaMask/Rabby → GNOSIS_SAFE).

### Interview Summary
**Key Discussions**:
- **Account type**: Browser wallet (MetaMask/Rabby) → GNOSIS_SAFE (signature_type=2) with proxy wallet as funder
- **Strategy**: Combined multi-signal — Polymarket odds analysis + order book imbalance + BTC momentum (Binance)
- **Risk management**: Configurable via `--amount` CLI flag (no hardcoded position sizes)
- **Project scope**: Multi-bot framework with shared core, not a single monolithic bot
- **Testing**: Paper trading mode as primary verification (no unit test framework)
- **Console**: Rich library with color-coded output, plain English (no financial jargon)

**Research Findings**:
- **py-clob-client SDK**: Complete REST API (no WebSocket). Key methods: `create_and_post_order`, `get_order_book`, `cancel_all`. Heartbeat required every 5s. Batch operations (up to 5 orders). Tick size cached 300s. Known: >500 items pagination fails, Cloudflare blocks aggressive bots.
- **BTC 5-min markets**: Slug `btc-updown-5m-{unix_timestamp}`. Resolves "Up" if end_price ≥ start_price via Chainlink BTC/USD. New market every 5 min. ~$116K volume/window.
- **Binance WebSocket**: python-binance `ThreadedWebsocketManager` — runs WS in background thread with callback. Best for 1-min candle data. Eliminates async/sync mismatch with py-clob-client.
- **pandas-ta**: NOT incremental — requires full DataFrame rebuild per candle close (~60s). Use rolling deque(maxlen=100) of closed candles.
- **Rate limits**: CLOB 3,500 orders/10s burst, 36,000/10min sustained. Gamma 500 req/10s for /events.

### Metis Review
**Identified Gaps** (addressed):
- **Batch order limit**: Actual limit is 5 per batch (not 15). Plan uses single orders for simplicity.
- **pandas-ta non-incremental**: Signal recalculation is event-driven (on candle close, ~60s), not real-time tick-by-tick. Documented in indicator task.
- **Heartbeat opt-in**: System is opt-in. Once started, must maintain 5s interval. Plan includes heartbeat as thread in trading engine.
- **python-binance over raw websockets**: Uses `ThreadedWebsocketManager` — no asyncio needed, everything stays threaded.
- **Nonce issue (SDK #273)**: Timeout with status_code=None can still mean filled order. Plan includes idempotency check before retry.

---

## Work Objectives

### Core Objective
Build a production-ready Python framework for automated prediction market trading on Polymarket, with the first concrete bot targeting BTC 5-minute up/down markets using multi-signal analysis and both paper and live trading modes.

### Concrete Deliverables
- `src/crypto_bots/` — Multi-bot Python package installable via `pip install -e .`
- `crypto-bot start btc-5min --paper --amount 5 --verbose` — CLI to start BTC 5-min bot
- Paper trading mode: simulated execution with real market data, virtual wallet, PnL tracking
- Live trading mode: real orders on Polymarket via GNOSIS_SAFE auth
- Real-time Rich dashboard: market status, orderbook, positions, trade log, PnL
- `.env.example` with all required environment variables documented

### Definition of Done
- [ ] `crypto-bot start btc-5min --paper --amount 5 --verbose` runs without errors and prints color-coded dashboard
- [ ] Bot discovers active BTC 5-min markets, analyzes signals, makes paper trades
- [ ] Paper trades visible in console with green (buy), red (sell), yellow (warning) colors
- [ ] PnL tracking displays running total in plain English
- [ ] `crypto-bot start btc-5min --amount 5` connects to real Polymarket account (with PRIVATE_KEY set)
- [ ] Graceful shutdown on Ctrl+C (cancels open orders, prints final PnL summary)

### Must Have
- Paper trading mode (--paper flag)
- Live trading mode (real Polymarket orders)
- Configurable trade amount (--amount flag)
- Color-coded Rich console output in plain English
- Multi-signal strategy (market odds + orderbook + BTC momentum)
- Graceful shutdown (cancel orders, print summary)
- Rate limiting (respect Polymarket and Binance limits)
- Heartbeat management (5s interval when live trading)
- Market auto-discovery (find current/next 5-min BTC market)

### Must NOT Have (Guardrails)
- NO web UI or web server — CLI only
- NO asyncio — use threading (ThreadedWebsocketManager + threaded py-clob-client)
- NO financial jargon in console output — plain English only ("Buying shares that Bitcoin goes UP" not "Placing GTC BUY order on YES token")
- NO hardcoded trade amounts — always configurable
- NO backtesting engine — out of scope (future enhancement)
- NO unit test framework — paper trading is the verification method
- NO support for markets other than BTC 5-min up/down — framework supports it, but only BTC bot is implemented
- NO over-abstraction — keep strategy code in bot-specific directory, not over-generalized
- NO silent failures — every error must be printed to console with yellow/red color
- NO excessive comments or docstrings — code should be self-documenting, comments only for non-obvious logic
- NO generic variable names (data, result, item, temp) — use descriptive names (market_snapshot, order_response, signal_strength)

---

## Verification Strategy

> **ZERO HUMAN INTERVENTION** — ALL verification is agent-executed. No exceptions.

### Test Decision
- **Infrastructure exists**: NO (greenfield repo)
- **Automated tests**: None — paper trading mode IS the test
- **Framework**: None needed

### QA Policy
Every task MUST include agent-executed QA scenarios (see TODO template below).
Evidence saved to `.sisyphus/evidence/task-{N}-{scenario-slug}.{ext}`.

- **CLI/TUI**: Use interactive_bash (tmux) — Run command, validate output format and colors
- **API Integration**: Use Bash (curl) — Send requests to Gamma/CLOB APIs, assert responses
- **Module Logic**: Use Bash (python -c) — Import module, call functions, compare output

---

## Execution Strategy

### Project Structure
```
crypto-p-bots/
├── pyproject.toml                    # Package config, entry points, dependencies
├── .env.example                      # Environment variable template
├── .python-version                   # Python 3.12+
├── src/
│   └── crypto_bots/
│       ├── __init__.py
│       ├── cli.py                    # Main CLI entry (typer app)
│       ├── core/                     # Shared framework
│       │   ├── __init__.py
│       │   ├── models.py            # Data models (Market, Order, Position, Signal...)
│       │   ├── config.py            # Settings, env loading, validation
│       │   ├── console.py           # Rich logger, color formatters, trade printer
│       │   ├── rate_limiter.py      # Sliding window rate limiter
│       │   ├── constants.py         # Enums, API URLs, defaults
│       │   └── exceptions.py        # Custom exceptions
│       ├── polymarket/              # Polymarket integration
│       │   ├── __init__.py
│       │   ├── auth.py              # L1→L2 auth, GNOSIS_SAFE, credential cache
│       │   ├── markets.py           # Market discovery via Gamma API
│       │   ├── trading.py           # Order management, heartbeat, positions
│       │   └── paper.py             # Paper trading engine
│       ├── feeds/                   # Data feeds
│       │   ├── __init__.py
│       │   ├── base.py              # Base feed interface
│       │   └── binance.py           # Binance WebSocket (ThreadedWebsocketManager)
│       ├── analysis/                # Analysis & strategy
│       │   ├── __init__.py
│       │   ├── indicators.py        # Technical indicators (pandas-ta)
│       │   ├── orderbook.py         # Order book analysis
│       │   └── signals.py           # Multi-signal combination engine
│       └── bots/                    # Individual bots
│           ├── __init__.py
│           ├── base.py              # Base bot class
│           └── btc_5min/            # BTC 5-minute bot
│               ├── __init__.py
│               ├── bot.py           # Main loop (discover→analyze→trade→monitor)
│               ├── strategy.py      # BTC-specific signal weighting
│               └── dashboard.py     # Rich Live dashboard
└── tests/                           # Future tests (empty for now)
```

### Parallel Execution Waves

```
Wave 1 (Foundation — 7 tasks, all parallel, no dependencies):
├── Task 1:  Project scaffolding + pyproject.toml + uv setup [quick]
├── Task 2:  Data models (Market, Order, Position, Signal, etc.) [quick]
├── Task 3:  Configuration system (Settings, .env, validation) [quick]
├── Task 4:  Rich console module (BotLogger, colors, trade printer) [quick]
├── Task 5:  Rate limiter (sliding window, configurable) [quick]
├── Task 6:  Constants, enums & exceptions [quick]
└── Task 7:  Base bot class + base feed interface [quick]

Wave 2 (Core APIs — 5 tasks, all parallel, depends on Wave 1):
├── Task 8:  Polymarket auth (L1→L2, GNOSIS_SAFE, cred caching) [deep]
├── Task 9:  Market discovery (Gamma API, find BTC 5-min markets) [unspecified-high]
├── Task 10: Order manager (create/post/cancel, heartbeat, positions) [deep]
├── Task 11: Binance price feed (ThreadedWebsocketManager, candles) [unspecified-high]
└── Task 12: Paper trading engine (virtual wallet, sim execution, PnL) [unspecified-high]

Wave 3 (Strategy & UI — 5 tasks, all parallel, depends on Wave 2):
├── Task 13: Technical indicators (pandas-ta wrapper, RSI/EMA/VWAP) [unspecified-high]
├── Task 14: Order book analyzer (imbalance, spread, depth) [quick]
├── Task 15: Multi-signal strategy engine (combine, edge threshold) [deep]
├── Task 16: CLI interface (typer, start/status, flags) [quick]
└── Task 17: Dashboard renderer (Rich Live, panels, tables) [visual-engineering]

Wave 4 (Integration — 3 tasks, sequential deps):
├── Task 18: BTC 5-min bot main loop (lifecycle, market rotation) [deep]
├── Task 19: End-to-end wiring + paper trading test [deep]
└── Task 20: Polish (.env.example, help text, error messages) [quick]

Wave FINAL (Verification — 4 parallel):
├── Task F1: Plan compliance audit [oracle]
├── Task F2: Code quality review [unspecified-high]
├── Task F3: Paper trading QA [unspecified-high]
└── Task F4: Scope fidelity check [deep]

Critical Path: T1 → T8 → T10 → T18 → T19 → FINAL
Parallel Speedup: ~65% faster than sequential
Max Concurrent: 7 (Wave 1)
```

### Dependency Matrix

| Task | Depends On | Blocks | Wave |
|------|-----------|--------|------|
| 1-7 | — | 8-12 | 1 |
| 8 | 1,3,6 | 10,18 | 2 |
| 9 | 1,2,3,6 | 18 | 2 |
| 10 | 1,2,3,5,6,8 | 18,12 | 2 |
| 11 | 1,2,3,6,7 | 13,18 | 2 |
| 12 | 1,2,3,5,6 | 18,19 | 2 |
| 13 | 2,11 | 15 | 3 |
| 14 | 2,6 | 15 | 3 |
| 15 | 2,13,14 | 18 | 3 |
| 16 | 1,3,6 | 19 | 3 |
| 17 | 2,4 | 19 | 3 |
| 18 | 7,8,9,10,11,12,15 | 19 | 4 |
| 19 | 16,17,18 | F1-F4 | 4 |
| 20 | 3,16 | F1-F4 | 4 |
| F1-F4 | 18,19,20 | — | FINAL |

### Agent Dispatch Summary

- **Wave 1**: 7 tasks → all `quick`
- **Wave 2**: 5 tasks → T8 `deep`, T9 `unspecified-high`, T10 `deep`, T11 `unspecified-high`, T12 `unspecified-high`
- **Wave 3**: 5 tasks → T13 `unspecified-high`, T14 `quick`, T15 `deep`, T16 `quick`, T17 `visual-engineering`
- **Wave 4**: 3 tasks → T18 `deep`, T19 `deep`, T20 `quick`
- **FINAL**: 4 tasks → F1 `oracle`, F2 `unspecified-high`, F3 `unspecified-high`, F4 `deep`

---

## TODOs


### Wave 1 — Foundation (7 tasks, all parallel, no dependencies)

- [x] 1. Project Scaffolding & Package Setup

  **What to do**:
  - Create `pyproject.toml` with project metadata, dependencies (`py-clob-client`, `typer`, `rich`, `python-binance`, `pandas-ta`, `python-dotenv`, `requests`), and entry point: `crypto-bot = "crypto_bots.cli:app"`
  - Create `.python-version` with `3.12`
  - Create full directory structure as specified in Execution Strategy (all `__init__.py` files)
  - Initialize uv: `uv init` then configure `pyproject.toml`
  - Create `.gitignore` (Python template + `.env`, `__pycache__`, `.sisyphus/evidence/`)
  - Run `uv sync` to verify all dependencies install

  **Must NOT do**:
  - Do NOT add any extra dependencies not listed
  - Do NOT create a setup.py (pyproject.toml only)
  - Do NOT add asyncio-related packages

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 2-7)
  - **Blocks**: Tasks 8-12 (all Wave 2 tasks)
  - **Blocked By**: None

  **References**:
  - pyproject.toml format: https://packaging.python.org/en/latest/guides/writing-pyproject-toml/
  - uv docs: https://docs.astral.sh/uv/
  - Directory structure: See `Execution Strategy > Project Structure` section of this plan

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Package installs and CLI entry point works
    Tool: Bash
    Preconditions: Clean directory, uv installed
    Steps:
      1. Run `uv sync`
      2. Run `uv run crypto-bot --help`
    Expected Result: Shows typer help text with app name, no import errors
    Failure Indicators: ModuleNotFoundError, missing dependencies
    Evidence: .sisyphus/evidence/task-1-package-install.txt

  Scenario: All directories exist with __init__.py
    Tool: Bash
    Steps:
      1. Run `find src/crypto_bots -name '__init__.py' | sort`
    Expected Result: Lists __init__.py in: crypto_bots/, core/, polymarket/, feeds/, analysis/, bots/, bots/btc_5min/
    Evidence: .sisyphus/evidence/task-1-directory-structure.txt
  ```

  **Commit**: YES (group with Wave 1)
  - Message: `feat(core): add project scaffolding and shared foundation modules`
  - Files: pyproject.toml, .python-version, .gitignore, src/crypto_bots/**/__init__.py

- [x] 2. Data Models

  **What to do**:
  - Create `src/crypto_bots/core/models.py` with these dataclasses:
    - `MarketInfo`: condition_id, token_id_yes, token_id_no, question, slug, start_time, end_time, tick_size, neg_risk, is_active
    - `OrderRequest`: token_id, price, size, side (BUY/SELL), order_type, expiration (optional)
    - `OrderResponse`: order_id, status, error_msg, timestamp
    - `Position`: token_id, market_slug, side, size, entry_price, current_price, unrealized_pnl
    - `Trade`: order_id, market_slug, side, size, price, fee, timestamp, is_paper
    - `BalanceInfo`: usdc_balance, usdc_allowance
    - `OrderBookSnapshot`: bids (list of PriceLevel), asks (list of PriceLevel), spread, midpoint, imbalance, timestamp
    - `PriceLevel`: price, size
    - `Signal`: name, value (float -1.0 to 1.0), confidence (0.0 to 1.0), timestamp
    - `StrategyDecision`: action (BUY_UP/BUY_DOWN/HOLD), edge (float), signals (list of Signal), reason (str in plain English)
    - `CandleData`: open, high, low, close, volume, timestamp, is_closed
  - Use `@dataclass` with `frozen=True` where immutable makes sense (Signal, CandleData, PriceLevel)
  - Use `__post_init__` for validation where needed (e.g., price > 0, size > 0)

  **Must NOT do**:
  - Do NOT use Pydantic (stdlib dataclasses only — fewer deps)
  - Do NOT add methods beyond `__post_init__` validation — keep models as pure data containers

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 1, 3-7)
  - **Blocks**: Tasks 9, 10, 11, 12, 13, 14, 17
  - **Blocked By**: None

  **References**:
  - py-clob-client types: See `OrderArgs`, `MarketOrderArgs`, `OrderBookSummary` from SDK research
  - Polymarket market object fields: `condition_id`, `clobTokenIds`, `minimum_tick_size`, `neg_risk`, `question`

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: All models importable and constructable
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.core.models import MarketInfo, OrderRequest, Position, Trade, Signal, StrategyDecision, OrderBookSnapshot, CandleData, BalanceInfo; print('All models imported OK')"`
    Expected Result: Prints 'All models imported OK' with no errors
    Evidence: .sisyphus/evidence/task-2-models-import.txt

  Scenario: Validation rejects invalid data
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.core.models import OrderRequest; OrderRequest(token_id='x', price=-1, size=10, side='BUY', order_type='GTC')"` 
    Expected Result: Raises ValueError for negative price
    Evidence: .sisyphus/evidence/task-2-validation.txt
  ```

  **Commit**: YES (group with Wave 1)
  - Files: src/crypto_bots/core/models.py

- [x] 3. Configuration System

  **What to do**:
  - Create `src/crypto_bots/core/config.py` with:
    - `Settings` dataclass with all configurable values:
      - `private_key: str` (from PRIVATE_KEY env var, REQUIRED for live)
      - `funder_address: str` (from FUNDER_ADDRESS env var, REQUIRED for live)
      - `signature_type: int = 2` (GNOSIS_SAFE default)
      - `chain_id: int = 137` (Polygon mainnet)
      - `clob_host: str = "https://clob.polymarket.com"`
      - `gamma_host: str = "https://gamma-api.polymarket.com"`
      - `paper_mode: bool = True` (default to paper for safety)
      - `trade_amount: float = 5.0` (USDC per trade)
      - `min_edge: float = 0.10` (minimum 10% edge to trade)
      - `verbose: bool = False`
      - `heartbeat_interval: float = 5.0`
      - `poll_interval: float = 10.0` (market data polling interval)
      - `max_position_per_market: float = 50.0` (max USDC in one market)
    - `load_settings()` function: loads from .env file + environment variables
    - `validate_settings()`: checks required vars for live mode, warns for paper mode
    - Settings should be overridable by CLI flags (CLI takes precedence over env vars)

  **Must NOT do**:
  - Do NOT store private keys in any file — environment variables only
  - Do NOT print private key or API credentials in any log message

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 1, 2, 4-7)
  - **Blocks**: Tasks 8, 9, 10, 11, 12, 16
  - **Blocked By**: None

  **References**:
  - python-dotenv: https://pypi.org/project/python-dotenv/
  - Polymarket auth docs: signature_type 2 = GNOSIS_SAFE, funder = proxy wallet address

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Settings load from environment
    Tool: Bash
    Steps:
      1. Run `PAPER_MODE=true TRADE_AMOUNT=10 uv run python -c "from crypto_bots.core.config import load_settings; s = load_settings(); print(f'paper={s.paper_mode}, amount={s.trade_amount}')"`
    Expected Result: Prints 'paper=True, amount=10.0'
    Evidence: .sisyphus/evidence/task-3-config-load.txt

  Scenario: Validation fails without private key in live mode
    Tool: Bash
    Steps:
      1. Run `PAPER_MODE=false uv run python -c "from crypto_bots.core.config import load_settings, validate_settings; validate_settings(load_settings())"` (without PRIVATE_KEY set)
    Expected Result: Raises error about missing PRIVATE_KEY for live trading
    Evidence: .sisyphus/evidence/task-3-config-validation.txt
  ```

  **Commit**: YES (group with Wave 1)
  - Files: src/crypto_bots/core/config.py

- [x] 4. Rich Console Module

  **What to do**:
  - Create `src/crypto_bots/core/console.py` with:
    - `BotConsole` class wrapping `rich.console.Console`:
      - `info(msg)` — cyan text, prefixed with ℹ️
      - `success(msg)` — green text, prefixed with ✅
      - `warning(msg)` — yellow text, prefixed with ⚠️
      - `error(msg)` — red text, prefixed with ❌
      - `trade_buy(msg)` — bold green, prefixed with 🟢
      - `trade_sell(msg)` — bold red, prefixed with 🔴
      - `profit(msg)` — green, with dollar amount
      - `loss(msg)` — red, with dollar amount
      - `market_update(msg)` — blue text
      - `signal(msg)` — magenta text
    - `setup_logging(verbose: bool)` function that configures `RichHandler` for Python logging
    - All messages must be plain English. Examples:
      - ✅ "Bought 10 shares betting Bitcoin goes UP at $0.52 each"
      - ❌ "Placed GTC BUY on YES token 0x71321..."
      - ✅ "Made $2.30 profit on the last trade!"
      - ❌ "PnL: +2.3 USDC on position 0x71321..."
  - Include a `format_usd(amount: float) -> str` helper: "$5.00", "-$2.30"
  - Include a `format_probability(prob: float) -> str` helper: "52% chance" (not "0.52")

  **Must NOT do**:
  - Do NOT use bare `print()` anywhere — all output through BotConsole
  - Do NOT include technical identifiers (token IDs, condition IDs, hex addresses) in user-facing messages
  - Do NOT use financial abbreviations (GTC, FOK, CLOB, USDC.e) in user-facing messages

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1 (with Tasks 1-3, 5-7)
  - **Blocks**: Task 17 (Dashboard)
  - **Blocked By**: None

  **References**:
  - Rich Console: https://rich.readthedocs.io/en/stable/console.html
  - Rich Logging: https://rich.readthedocs.io/en/stable/logging.html
  - Rich markup: `[green]text[/green]`, `[bold red]text[/]`

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Color-coded messages render correctly
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.core.console import BotConsole; c = BotConsole(); c.info('Finding next market...'); c.trade_buy('Bought 10 shares betting Bitcoin goes UP at \$0.52 each'); c.profit('Made \$2.30 profit!'); c.error('Connection lost')"` 
    Expected Result: Four lines with different colors (cyan, green, green, red), emoji prefixes, plain English
    Evidence: .sisyphus/evidence/task-4-console-output.png (screenshot)

  Scenario: No jargon in format helpers
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.core.console import format_usd, format_probability; print(format_usd(5.0)); print(format_usd(-2.3)); print(format_probability(0.52))"`
    Expected Result: '$5.00', '-$2.30', '52% chance'
    Evidence: .sisyphus/evidence/task-4-format-helpers.txt
  ```

  **Commit**: YES (group with Wave 1)
  - Files: src/crypto_bots/core/console.py

- [x] 5. Rate Limiter

  **What to do**:
  - Create `src/crypto_bots/core/rate_limiter.py` with:
    - `RateLimiter` class with sliding window algorithm:
      - `__init__(max_requests: int, window_seconds: float)` — configurable per API
      - `wait_if_needed()` — blocks (sleeps) if at limit, returns immediately if under
      - `try_acquire() -> bool` — non-blocking: returns True if allowed, False if at limit
      - Uses `collections.deque` with timestamps
    - Pre-configured instances as module constants:
      - `CLOB_LIMITER = RateLimiter(max_requests=300, window_seconds=10)` (conservative: 300 of 3500 burst)
      - `GAMMA_LIMITER = RateLimiter(max_requests=40, window_seconds=10)` (conservative: 40 of 500)
      - `ORDER_LIMITER = RateLimiter(max_requests=200, window_seconds=10)` (conservative: 200 of 3500)
    - Thread-safe (use `threading.Lock`)

  **Must NOT do**:
  - Do NOT use asyncio primitives — use `threading.Lock` and `time.sleep`

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1
  - **Blocks**: Tasks 10, 12
  - **Blocked By**: None

  **References**:
  - Rate limits from Polymarket docs: CLOB general 9,000/10s, /order 3,500/10s, Gamma /events 500/10s

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Rate limiter throttles correctly
    Tool: Bash
    Steps:
      1. Run `uv run python -c "
import time
from crypto_bots.core.rate_limiter import RateLimiter
rl = RateLimiter(max_requests=3, window_seconds=1.0)
start = time.time()
for i in range(5):
    rl.wait_if_needed()
elapsed = time.time() - start
print(f'5 requests with limit 3/1s took {elapsed:.1f}s')
assert elapsed > 0.9, 'Should have waited'
print('PASS')"` 
    Expected Result: Takes ~1+ seconds (first 3 instant, 4th and 5th wait), prints 'PASS'
    Evidence: .sisyphus/evidence/task-5-rate-limiter.txt
  ```

  **Commit**: YES (group with Wave 1)
  - Files: src/crypto_bots/core/rate_limiter.py

- [x] 6. Constants, Enums & Exceptions

  **What to do**:
  - Create `src/crypto_bots/core/constants.py` with:
    - `class OrderSide(str, Enum): BUY = "BUY"; SELL = "SELL"`
    - `class OrderType(str, Enum): GTC = "GTC"; GTD = "GTD"; FOK = "FOK"; FAK = "FAK"`
    - `class SignatureType(int, Enum): EOA = 0; POLY_PROXY = 1; GNOSIS_SAFE = 2`
    - `class TradingMode(str, Enum): PAPER = "paper"; LIVE = "live"`
    - `class SignalDirection(str, Enum): UP = "UP"; DOWN = "DOWN"; HOLD = "HOLD"`
    - API URL constants: `CLOB_HOST`, `GAMMA_HOST`, `DATA_HOST`
    - Market pattern constants: `BTC_5MIN_SLUG_PREFIX = "btc-updown-5m-"`
    - Default values: `DEFAULT_TRADE_AMOUNT`, `DEFAULT_MIN_EDGE`, `DEFAULT_HEARTBEAT_INTERVAL`
  - Create `src/crypto_bots/core/exceptions.py` with:
    - `BotError(Exception)` — base for all bot errors
    - `ConfigError(BotError)` — missing/invalid configuration
    - `AuthError(BotError)` — authentication failures
    - `TradingError(BotError)` — order placement/cancellation failures
    - `MarketNotFoundError(BotError)` — no active market found
    - `InsufficientBalanceError(TradingError)` — not enough funds
    - `RateLimitError(BotError)` — rate limit exceeded
    - Each exception should have a `user_message` property returning plain English

  **Must NOT do**:
  - Do NOT include implementation logic in constants/exceptions modules

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1
  - **Blocks**: All Wave 2+ tasks
  - **Blocked By**: None

  **References**:
  - py-clob-client OrderType: `from py_clob_client.clob_types import OrderType`
  - py-clob-client constants: `from py_clob_client.order_builder.constants import BUY, SELL`

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: All enums and exceptions importable
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.core.constants import OrderSide, OrderType, SignatureType, TradingMode, SignalDirection, CLOB_HOST, BTC_5MIN_SLUG_PREFIX; from crypto_bots.core.exceptions import BotError, ConfigError, AuthError, TradingError, MarketNotFoundError, InsufficientBalanceError, RateLimitError; print('All constants and exceptions OK')"`
    Expected Result: Prints 'All constants and exceptions OK'
    Evidence: .sisyphus/evidence/task-6-enums-exceptions.txt

  Scenario: Exception user_message returns plain English
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.core.exceptions import InsufficientBalanceError; e = InsufficientBalanceError('Not enough funds'); print(e.user_message)"`
    Expected Result: A plain English message like 'Not enough funds to place this trade'
    Evidence: .sisyphus/evidence/task-6-exception-message.txt
  ```

  **Commit**: YES (group with Wave 1)
  - Files: src/crypto_bots/core/constants.py, src/crypto_bots/core/exceptions.py

- [x] 7. Base Bot Class & Base Feed Interface

  **What to do**:
  - Create `src/crypto_bots/bots/base.py` with:
    - `BaseBot(ABC)` abstract class:
      - `__init__(settings: Settings, console: BotConsole)` — stores config, console, sets up shutdown flag
      - `start()` — template method: calls `setup()`, then `run_loop()`, then `shutdown()`
      - `setup()` (abstract) — subclass initializes connections
      - `run_loop()` (abstract) — subclass implements main loop
      - `shutdown()` (abstract) — subclass cleans up (cancel orders, close connections)
      - `_handle_interrupt()` — sets shutdown flag on SIGINT/SIGTERM, prints "Shutting down gracefully..."
      - `is_running: bool` property — checks shutdown flag
    - Signal handler registration in `start()` for Ctrl+C graceful shutdown
  - Create `src/crypto_bots/feeds/base.py` with:
    - `BaseFeed(ABC)` abstract class:
      - `start()` (abstract) — begin receiving data
      - `stop()` (abstract) — stop receiving data
      - `get_latest() -> Optional[CandleData]` (abstract) — get most recent candle
      - `get_history(count: int) -> list[CandleData]` (abstract) — get last N candles
      - `on_candle_close: Optional[Callable]` — callback for closed candle events

  **Must NOT do**:
  - Do NOT add any Polymarket-specific or Binance-specific logic here — keep generic
  - Do NOT use asyncio — use threading primitives (Event, Lock)

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 1
  - **Blocks**: Tasks 11, 18
  - **Blocked By**: None

  **References**:
  - Python ABC: `from abc import ABC, abstractmethod`
  - Signal handling: `import signal; signal.signal(signal.SIGINT, handler)`
  - Threading Event: `threading.Event()` for shutdown flag

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Base classes are importable and properly abstract
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.bots.base import BaseBot; from crypto_bots.feeds.base import BaseFeed; print('Base classes OK')"`
      2. Run `uv run python -c "from crypto_bots.bots.base import BaseBot; BaseBot(None, None)"` (should fail — can't instantiate abstract)
    Expected Result: First succeeds, second raises TypeError about abstract methods
    Evidence: .sisyphus/evidence/task-7-base-classes.txt
  ```

  **Commit**: YES (group with Wave 1)
  - Files: src/crypto_bots/bots/base.py, src/crypto_bots/feeds/base.py

### Wave 2 — Core APIs (5 tasks, all parallel, depends on Wave 1)

- [x] 8. Polymarket Authentication Module

  **What to do**:
  - Create `src/crypto_bots/polymarket/auth.py` with:
    - `PolymarketAuth` class:
      - `__init__(settings: Settings)` — stores private key, funder address, signature type
      - `get_client() -> ClobClient` — returns fully authenticated ClobClient (L2)
      - `_derive_credentials() -> ApiCreds` — calls `create_or_derive_api_creds()` on temp L1 client
      - `_save_credentials(creds)` — caches to `~/.crypto-bots/credentials.json` (encrypted with private key hash)
      - `_load_credentials() -> Optional[ApiCreds]` — loads cached creds to avoid re-deriving
      - Credential caching: derive once, reuse. Re-derive if API returns 401.
    - Client initialization pattern:
      ```python
      # Step 1: L1 client (no creds)
      temp_client = ClobClient(host, key=private_key, chain_id=137)
      # Step 2: Derive/load creds
      creds = self._load_credentials() or temp_client.create_or_derive_api_creds()
      # Step 3: Full L2 client
      client = ClobClient(host, key=private_key, chain_id=137, creds=creds,
                          signature_type=2, funder=funder_address)
      ```
    - Console messages: "Connecting to your Polymarket account...", "Connected! Your wallet is ready."

  **Must NOT do**:
  - Do NOT log or print the private key, API secret, or passphrase
  - Do NOT store credentials in plain text — use a hash of the private key as encryption key

  **Recommended Agent Profile**:
  - **Category**: `deep`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 2 (with Tasks 9-12)
  - **Blocks**: Tasks 10, 18
  - **Blocked By**: Tasks 1, 3, 6

  **References**:
  - py-clob-client auth: `from py_clob_client.client import ClobClient`
  - Auth flow: see Polymarket Authentication docs — L1 derives L2 credentials, GNOSIS_SAFE needs funder=proxy_wallet_address
  - ApiCreds: `from py_clob_client.clob_types import ApiCreds` (api_key, api_secret, api_passphrase)

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Auth module importable, handles missing credentials gracefully
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.polymarket.auth import PolymarketAuth; print('Auth module OK')"`
      2. Run `PAPER_MODE=true uv run python -c "from crypto_bots.polymarket.auth import PolymarketAuth; from crypto_bots.core.config import load_settings; a = PolymarketAuth(load_settings()); print('Auth init OK in paper mode')"` (should succeed in paper mode without real creds)
    Expected Result: Both succeed
    Evidence: .sisyphus/evidence/task-8-auth-import.txt

  Scenario: Auth rejects live mode without private key
    Tool: Bash
    Steps:
      1. Run without PRIVATE_KEY: `uv run python -c "from crypto_bots.polymarket.auth import PolymarketAuth; from crypto_bots.core.config import Settings; a = PolymarketAuth(Settings(paper_mode=False)); a.get_client()"`
    Expected Result: Raises ConfigError with plain English message about needing a private key
    Evidence: .sisyphus/evidence/task-8-auth-no-key.txt
  ```

  **Commit**: YES (group with Wave 2)
  - Message: `feat(polymarket): add auth, market discovery, trading, and price feed`
  - Files: src/crypto_bots/polymarket/auth.py

- [x] 9. Market Discovery Module

  **What to do**:
  - Create `src/crypto_bots/polymarket/markets.py` with:
    - `MarketDiscovery` class:
      - `__init__(settings: Settings, console: BotConsole)` — stores gamma_host, rate limiter
      - `find_active_btc_5min_markets() -> list[MarketInfo]` — queries Gamma API for active BTC 5-min events
      - `find_current_market() -> Optional[MarketInfo]` — returns the market whose window is currently open
      - `find_next_market() -> Optional[MarketInfo]` — returns the next upcoming market
      - `get_market_details(condition_id: str) -> MarketInfo` — fetches full market info from CLOB API
      - `wait_for_next_market() -> MarketInfo` — polls until a new tradable market is available
    - Discovery algorithm:
      1. GET `gamma_host/events?slug=btc-updown-5m-{timestamp_estimate}&active=true&closed=false`
      2. Also try: GET `gamma_host/events?active=true&closed=false&limit=100` and filter by title containing "Bitcoin" + "5 Minutes" + "Up or Down"
      3. Parse market time window from title ("March 1, 4:05-4:10AM ET")
      4. Extract `condition_id`, `clobTokenIds` (Yes=Up, No=Down), `minimum_tick_size`, `neg_risk`
      5. Convert to `MarketInfo` model
    - Console messages: "Looking for the next 5-minute Bitcoin market...", "Found market: Bitcoin Up or Down 4:05-4:10 PM"

  **Must NOT do**:
  - Do NOT hardcode any specific market IDs or token IDs
  - Do NOT cache market data for longer than 30 seconds (markets change frequently)

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 2 (with Tasks 8, 10-12)
  - **Blocks**: Task 18
  - **Blocked By**: Tasks 1, 2, 3, 6

  **References**:
  - Gamma API: `GET https://gamma-api.polymarket.com/events?active=true&closed=false`
  - Event slug pattern: `btc-updown-5m-{unix_timestamp}`
  - Market response fields: `condition_id`, `clobTokenIds` (array: [yes_token, no_token]), `minimum_tick_size`, `neg_risk`, `question`, `end_date_iso`
  - Rate limit: Gamma /events is 500 req/10s

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Can query Gamma API for active events
    Tool: Bash
    Steps:
      1. Run `curl -s 'https://gamma-api.polymarket.com/events?active=true&closed=false&limit=5' | python3 -c "import sys,json; data=json.load(sys.stdin); print(f'Found {len(data)} events'); print(data[0].get('title','no title')[:80] if data else 'none')"`
    Expected Result: Prints event count and first event title
    Evidence: .sisyphus/evidence/task-9-gamma-api.txt

  Scenario: MarketDiscovery module importable and constructable
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.polymarket.markets import MarketDiscovery; print('Market discovery OK')"`
    Expected Result: Prints 'Market discovery OK'
    Evidence: .sisyphus/evidence/task-9-discovery-import.txt
  ```

  **Commit**: YES (group with Wave 2)
  - Files: src/crypto_bots/polymarket/markets.py

- [x] 10. Order Manager & Heartbeat

  **What to do**:
  - Create `src/crypto_bots/polymarket/trading.py` with:
    - `OrderManager` class:
      - `__init__(client: ClobClient, console: BotConsole, rate_limiter: RateLimiter)` — stores CLOB client
      - `buy_up(market: MarketInfo, amount: float) -> OrderResponse` — buy YES token (plain English wrapper)
      - `buy_down(market: MarketInfo, amount: float) -> OrderResponse` — buy NO token
      - `sell_position(position: Position) -> OrderResponse` — sell existing position
      - `cancel_all_orders() -> None` — cancels all open orders
      - `cancel_market_orders(market: MarketInfo) -> None` — cancel orders for specific market
      - `get_open_orders() -> list[OrderResponse]` — list open orders
      - `get_balance() -> BalanceInfo` — get USDC balance and allowance
      - `get_positions(market: MarketInfo) -> list[Position]` — get positions for a market
    - `HeartbeatManager` class:
      - `__init__(client: ClobClient, interval: float = 5.0)` — interval in seconds
      - `start()` — starts background thread sending heartbeats
      - `stop()` — stops heartbeat thread
      - Uses `threading.Thread(daemon=True)` with heartbeat_id tracking
      - Console: "Keeping connection alive..." (only in verbose mode)
    - Order creation pattern:
      ```python
      order_args = OrderArgs(token_id=token_id, price=price, size=size, side=BUY)
      signed = client.create_order(order_args, options={"tick_size": tick_size, "neg_risk": neg_risk})
      response = client.post_order(signed, OrderType.FOK)  # FOK for immediate execution
      ```
    - Error handling: catch `PolyApiException`, translate to `TradingError` with plain English
    - Idempotency: before retrying failed orders, check `get_orders()` to avoid duplicate fills (SDK issue #273)

  **Must NOT do**:
  - Do NOT expose raw py-clob-client types to callers — always convert to our models
  - Do NOT use GTC orders for the bot (use FOK for immediate fill or reject)

  **Recommended Agent Profile**:
  - **Category**: `deep`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 2 (with Tasks 8, 9, 11, 12)
  - **Blocks**: Tasks 18, 19
  - **Blocked By**: Tasks 1, 2, 3, 5, 6, 8

  **References**:
  - py-clob-client order creation: `client.create_order(OrderArgs(...))` then `client.post_order(signed, OrderType.FOK)`
  - Heartbeat: `client.post_heartbeat(heartbeat_id)` — returns new heartbeat_id
  - Balance: `client.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))`
  - Error: `from py_clob_client.exceptions import PolyApiException`
  - SDK issue #273: timeout with status_code=None can still be a filled order

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: OrderManager importable and methods exist
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.polymarket.trading import OrderManager, HeartbeatManager; print([m for m in dir(OrderManager) if not m.startswith('_')])"`
    Expected Result: Lists buy_up, buy_down, sell_position, cancel_all_orders, get_balance, get_positions, etc.
    Evidence: .sisyphus/evidence/task-10-order-manager.txt

  Scenario: HeartbeatManager runs as daemon thread
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.polymarket.trading import HeartbeatManager; import threading; print(f'Active threads before: {threading.active_count()}'); # Cannot test real heartbeat without auth, but verify class exists"`
    Expected Result: Class exists, can be imported
    Evidence: .sisyphus/evidence/task-10-heartbeat.txt
  ```

  **Commit**: YES (group with Wave 2)
  - Files: src/crypto_bots/polymarket/trading.py

- [x] 11. Binance Price Feed

  **What to do**:
  - Create `src/crypto_bots/feeds/binance.py` with:
    - `BinanceFeed(BaseFeed)` class:
      - `__init__(symbol: str = "BTCUSDT", interval: str = "1m")` — BTC/USDT 1-minute candles
      - `start()` — starts `ThreadedWebsocketManager`, subscribes to kline stream
      - `stop()` — stops the WebSocket manager
      - `get_latest() -> Optional[CandleData]` — returns most recent closed candle
      - `get_history(count: int = 100) -> list[CandleData]` — returns last N closed candles from rolling buffer
      - `on_candle_close: Optional[Callable]` — callback invoked when a 1-min candle closes
    - Internal state:
      - `_candles: deque[CandleData]` with `maxlen=100` — rolling buffer of closed candles
      - `_current_candle: Optional[CandleData]` — in-progress candle (NOT in buffer)
      - `_lock: threading.Lock` — thread safety for candle buffer access
    - Candle handling:
      - On each WebSocket message: update `_current_candle`
      - When `kline['x'] == True` (candle closed): append to `_candles`, invoke callback
      - CRITICAL: Only use closed candles for indicator calculation (not in-progress)
    - Console messages: "Connected to Bitcoin price feed", "Bitcoin is at $84,521"

  **Must NOT do**:
  - Do NOT use raw `websocket` library — use `python-binance` `ThreadedWebsocketManager`
  - Do NOT process in-progress (unclosed) candles for indicators
  - Do NOT use asyncio — ThreadedWebsocketManager handles threading internally

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 2 (with Tasks 8-10, 12)
  - **Blocks**: Tasks 13, 18
  - **Blocked By**: Tasks 1, 2, 3, 6, 7

  **References**:
  - python-binance: `from binance import ThreadedWebsocketManager`
  - Kline stream: `twm.start_kline_socket(callback=handler, symbol='BTCUSDT', interval='1m')`
  - Kline data: `data['k']` contains `o` (open), `h` (high), `l` (low), `c` (close), `v` (volume), `x` (is_closed), `t` (timestamp)

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: BinanceFeed importable and has correct interface
    Tool: Bash
    Steps:
      1. Run `uv run python -c "from crypto_bots.feeds.binance import BinanceFeed; from crypto_bots.feeds.base import BaseFeed; assert issubclass(BinanceFeed, BaseFeed); print('BinanceFeed OK')"`
    Expected Result: Prints 'BinanceFeed OK'
    Evidence: .sisyphus/evidence/task-11-binance-feed.txt

  Scenario: Can connect to Binance WebSocket briefly
    Tool: Bash
    Preconditions: Internet access
    Steps:
      1. Run `uv run python -c "
from crypto_bots.feeds.binance import BinanceFeed
import time
feed = BinanceFeed()
feed.start()
time.sleep(5)
latest = feed.get_latest()
feed.stop()
print(f'Got candle: close={latest.close if latest else None}')
print('PASS' if latest else 'No data yet (may need longer)')"` 
    Expected Result: Either gets a candle with close price, or reports needing more time (both acceptable for 5s test)
    Evidence: .sisyphus/evidence/task-11-binance-connect.txt
  ```

  **Commit**: YES (group with Wave 2)
  - Files: src/crypto_bots/feeds/binance.py

- [x] 12. Paper Trading Engine

  **What to do**:
  - Create `src/crypto_bots/polymarket/paper.py` with:
    - `PaperTradingEngine` class:
      - `__init__(initial_balance: float = 1000.0, console: BotConsole = None)` — virtual USDC wallet
      - `buy_up(market: MarketInfo, amount: float, current_price: float) -> OrderResponse` — simulates buying UP
      - `buy_down(market: MarketInfo, amount: float, current_price: float) -> OrderResponse` — simulates buying DOWN
      - `resolve_market(market: MarketInfo, outcome: str) -> float` — resolves paper positions, returns PnL
      - `get_balance() -> BalanceInfo` — returns virtual balance
      - `get_positions() -> list[Position]` — returns all open paper positions
      - `get_trade_history() -> list[Trade]` — returns all paper trades
      - `get_total_pnl() -> float` — total profit/loss since start
      - `get_win_rate() -> float` — wins / total resolved trades
    - Simulation logic:
      - "Buying" deducts from virtual balance, creates Position with entry_price = market price
      - Add small slippage simulation: actual_price = price * (1 + 0.005) for buys
      - Track fees: 0 for paper (Polymarket has no maker fees)
      - Resolution: if outcome matches position side, position worth $1/share. Otherwise $0.
      - All trades marked with `is_paper=True`
    - Console messages: "[PAPER] Bought 10 shares betting Bitcoin goes UP at $0.52", "[PAPER] Made $4.80 profit!"
    - Same interface as OrderManager so bot code doesn't care about mode

  **Must NOT do**:
  - Do NOT make any real API calls or real transactions
  - Do NOT allow paper trading engine to accidentally use real credentials
  - Do NOT make slippage configurable (keep it simple: fixed 0.5%)

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 2 (with Tasks 8-11)
  - **Blocks**: Tasks 18, 19
  - **Blocked By**: Tasks 1, 2, 3, 5, 6

  **References**:
  - Paper trading pattern: virtual balance + simulated execution + PnL tracking
  - Must share interface with OrderManager (buy_up, buy_down, get_balance, get_positions)

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Paper trading simulates trades correctly
    Tool: Bash
    Steps:
      1. Run `uv run python -c "
from crypto_bots.polymarket.paper import PaperTradingEngine
from crypto_bots.core.models import MarketInfo
engine = PaperTradingEngine(initial_balance=100.0)
# Create a fake market for testing
market = MarketInfo(condition_id='test', token_id_yes='yes1', token_id_no='no1',
    question='Test', slug='test-market', start_time=0, end_time=300,
    tick_size='0.01', neg_risk=False, is_active=True)
# Buy UP at 50 cents, spending $10
result = engine.buy_up(market, amount=10.0, current_price=0.50)
print(f'Balance after buy: {engine.get_balance().usdc_balance}')
print(f'Positions: {len(engine.get_positions())}')
# Resolve as UP (win!)
pnl = engine.resolve_market(market, 'UP')
print(f'PnL from this trade: {pnl}')
print(f'Balance after resolve: {engine.get_balance().usdc_balance}')
print('PASS')"` 
    Expected Result: Balance decreases after buy, position created, PnL positive after winning resolution, final balance > initial
    Evidence: .sisyphus/evidence/task-12-paper-trading.txt
  ```

  **Commit**: YES (group with Wave 2)
  - Files: src/crypto_bots/polymarket/paper.py

### Wave 3 — Strategy & UI (5 tasks, all parallel, depends on Wave 2)

- [x] 13. Technical Indicators Module

  **What to do**:
  - Create `src/crypto_bots/analysis/indicators.py` with:
    - `IndicatorEngine` class:
      - `__init__(console: BotConsole)` — stores console for signal logging
      - `calculate(candles: list[CandleData]) -> dict[str, float]` — computes all indicators from candle history
    - Indicators to calculate (using pandas-ta on DataFrame built from candles):
      - `rsi_14`: RSI with period 14 — values 0-100
      - `ema_9`: 9-period exponential moving average
      - `ema_21`: 21-period exponential moving average
      - `roc_5`: Rate of Change over 5 periods
      - `bb_upper`, `bb_lower`, `bb_mid`: Bollinger Bands (20 period, 2 std dev)
      - `vwap`: Volume Weighted Average Price
    - Pattern: rebuild full DataFrame from candle list on each call (pandas-ta is NOT incremental)
      ```python
      import pandas as pd
      import pandas_ta as ta
      df = pd.DataFrame([{'open': c.open, 'high': c.high, 'low': c.low, 
                          'close': c.close, 'volume': c.volume} for c in candles])
      df.ta.rsi(length=14, append=True)
      df.ta.ema(length=9, append=True)
      # etc.
      # Return latest row values
      ```
    - Returns dict with all indicator values for the most recent candle
    - Console: in verbose mode, print "Bitcoin momentum: Strong upward (RSI 62, price above average)"

  **Must NOT do**:
  - Do NOT try to compute indicators incrementally — always rebuild DataFrame
  - Do NOT compute on in-progress candles — only closed candles
  - Do NOT use ta-lib (requires C compilation) — use pandas-ta (pure Python)

  **Recommended Agent Profile**:
  - **Category**: `unspecified-high`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 3 (with Tasks 14-17)
  - **Blocks**: Task 15
  - **Blocked By**: Tasks 2, 11

  **References**:
  - pandas-ta: `import pandas_ta as ta; df.ta.rsi(length=14, append=True)`
  - Must import all of pandas, pandas_ta
  - CandleData model from Task 2

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Indicators calculate correctly from candle data
    Tool: Bash
    Steps:
      1. Run `uv run python -c "
from crypto_bots.analysis.indicators import IndicatorEngine
from crypto_bots.core.models import CandleData
import random, time
# Generate 50 fake candles
candles = []
price = 84000
for i in range(50):
    change = random.uniform(-100, 100)
    o = price; h = price + abs(change); l = price - abs(change); c = price + change
    candles.append(CandleData(open=o, high=h, low=l, close=c, volume=random.uniform(1,10), timestamp=i*60, is_closed=True))
    price = c
engine = IndicatorEngine(None)
result = engine.calculate(candles)
print(f'RSI: {result.get(chr(114)+chr(115)+chr(105)+chr(95)+chr(49)+chr(52))}')
print(f'Keys: {sorted(result.keys())}')
print('PASS' if len(result) >= 5 else 'FAIL')"` 
    Expected Result: RSI value between 0-100, at least 5 indicator keys, prints PASS
    Evidence: .sisyphus/evidence/task-13-indicators.txt
  ```

  **Commit**: YES (group with Wave 3)
  - Message: `feat(strategy): add analysis engine, CLI, and dashboard`
  - Files: src/crypto_bots/analysis/indicators.py

- [x] 14. Order Book Analyzer

  **What to do**:
  - Create `src/crypto_bots/analysis/orderbook.py` with:
    - `OrderBookAnalyzer` class:
      - `__init__(console: BotConsole)` — stores console
      - `analyze(book: OrderBookSummary) -> dict[str, float]` — computes orderbook metrics:
        - `imbalance`: bid_volume / (bid_volume + ask_volume) for top 5 levels. Range 0-1. >0.6 = bullish, <0.4 = bearish.
        - `spread`: best_ask - best_bid. Wide spread = uncertainty.
        - `midpoint`: (best_bid + best_ask) / 2
        - `bid_depth`: total volume in top 10 bid levels
        - `ask_depth`: total volume in top 10 ask levels
        - `pressure_ratio`: bid_depth / ask_depth. >1.5 = strong buy pressure.
    - Helper: `snapshot_from_clob(raw_book) -> OrderBookSnapshot` — converts py-clob-client OrderBookSummary to our model
    - Console: in verbose, "Order book leans toward UP (62% buying pressure)"

  **Must NOT do**:
  - Do NOT make any API calls — this module only processes data passed to it

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 3 (with Tasks 13, 15-17)
  - **Blocks**: Task 15
  - **Blocked By**: Tasks 2, 6

  **References**:
  - py-clob-client OrderBookSummary: bids and asks are lists of OrderSummary (price, size as strings)
  - Our OrderBookSnapshot model from Task 2

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Orderbook analysis computes correct imbalance
    Tool: Bash
    Steps:
      1. Run `uv run python -c "
from crypto_bots.analysis.orderbook import OrderBookAnalyzer
from crypto_bots.core.models import OrderBookSnapshot, PriceLevel
bids = [PriceLevel(price=0.50+i*0.01, size=100-i*10) for i in range(5)]
asks = [PriceLevel(price=0.55+i*0.01, size=50+i*5) for i in range(5)]
snapshot = OrderBookSnapshot(bids=bids, asks=asks, spread=0.05, midpoint=0.525, imbalance=0, timestamp=0)
analyzer = OrderBookAnalyzer(None)
result = analyzer.analyze(snapshot)
print(f'Imbalance: {result[chr(105)+chr(109)+chr(98)+chr(97)+chr(108)+chr(97)+chr(110)+chr(99)+chr(101)]:.2f}')
print(f'Spread: {result[chr(115)+chr(112)+chr(114)+chr(101)+chr(97)+chr(100)]:.4f}')
print('PASS')"` 
    Expected Result: Imbalance > 0.5 (more bid volume), spread printed, PASS
    Evidence: .sisyphus/evidence/task-14-orderbook.txt
  ```

  **Commit**: YES (group with Wave 3)
  - Files: src/crypto_bots/analysis/orderbook.py

- [x] 15. Multi-Signal Strategy Engine

  **What to do**:
  - Create `src/crypto_bots/analysis/signals.py` with:
    - `SignalEngine` class:
      - `__init__(console: BotConsole, min_edge: float = 0.10)` — minimum edge to recommend a trade
      - `evaluate(indicators: dict, orderbook_metrics: dict, market_odds: dict) -> StrategyDecision`
    - Signal combination algorithm:
      1. **BTC Momentum Signal** (weight: 0.35):
         - RSI < 30 → +1.0 (oversold, likely UP)
         - RSI > 70 → -1.0 (overbought, likely DOWN)
         - RSI 30-45 → +0.3, RSI 55-70 → -0.3, RSI 45-55 → 0.0
         - EMA crossover: close > EMA9 > EMA21 → +0.5, opposite → -0.5
         - ROC > 0.3% → +0.3, ROC < -0.3% → -0.3
      2. **Order Book Imbalance Signal** (weight: 0.35):
         - Imbalance > 0.65 → +1.0 (heavy buying)
         - Imbalance < 0.35 → -1.0 (heavy selling)
         - Linear interpolation between
      3. **Market Odds Signal** (weight: 0.30):
         - Compare our technical probability vs Polymarket implied probability
         - Edge = our_probability - market_price
         - If UP edge > min_edge: buy UP
         - If DOWN edge > min_edge: buy DOWN
      4. **Combined Score**: weighted sum of all signals. Range: -1.0 to +1.0
         - Score > +threshold → BUY_UP
         - Score < -threshold → BUY_DOWN
         - Otherwise → HOLD
    - Returns `StrategyDecision` with:
      - action: BUY_UP, BUY_DOWN, or HOLD
      - edge: how far above threshold ("confidence margin")
      - signals: list of individual Signal values
      - reason: plain English explanation ("Bitcoin is trending up with strong buying pressure, and the market seems to underestimate this move")

  **Must NOT do**:
  - Do NOT make any API calls — pure computation
  - Do NOT use machine learning or neural networks — keep it simple weighted signals
  - Do NOT hardcode the weights — define as class constants that can be overridden

  **Recommended Agent Profile**:
  - **Category**: `deep`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES (but logically depends on 13, 14 being designed)
  - **Parallel Group**: Wave 3
  - **Blocks**: Task 18
  - **Blocked By**: Tasks 2, 13, 14

  **References**:
  - Signal model and StrategyDecision model from Task 2
  - Indicator output format from Task 13
  - OrderBook metrics from Task 14

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Strategy engine produces correct decisions
    Tool: Bash
    Steps:
      1. Run `uv run python -c "
from crypto_bots.analysis.signals import SignalEngine
engine = SignalEngine(None, min_edge=0.10)
# Bullish scenario: RSI=62, positive ROC, high buy imbalance, UP underpriced
indicators = {'rsi_14': 62, 'ema_9': 84500, 'ema_21': 84200, 'roc_5': 0.5, 'bb_upper': 85000, 'bb_lower': 83000, 'bb_mid': 84000, 'vwap': 84300}
orderbook = {'imbalance': 0.72, 'spread': 0.03, 'midpoint': 0.55, 'bid_depth': 500, 'ask_depth': 200, 'pressure_ratio': 2.5}
market_odds = {'up_price': 0.50, 'down_price': 0.50}
decision = engine.evaluate(indicators, orderbook, market_odds)
print(f'Action: {decision.action}')
print(f'Reason: {decision.reason}')
print('PASS' if 'UP' in str(decision.action) else 'Unexpected action')"` 
    Expected Result: Action is BUY_UP, reason is plain English, PASS
    Evidence: .sisyphus/evidence/task-15-strategy.txt
  ```

  **Commit**: YES (group with Wave 3)
  - Files: src/crypto_bots/analysis/signals.py

- [x] 16. CLI Interface

  **What to do**:
  - Create `src/crypto_bots/cli.py` with:
    - Typer app with Rich markup mode:
      ```python
      import typer
      app = typer.Typer(name="crypto-bot", help="Prediction market trading bots", rich_markup_mode="rich")
      ```
    - `start` command with subcommand for bot type:
      ```python
      @app.command()
      def start(
          bot: str = typer.Argument(help="Bot to run: btc-5min"),
          paper: bool = typer.Option(False, "--paper", "-p", help="Run in paper trading mode (no real money)", envvar="PAPER_MODE"),
          amount: float = typer.Option(5.0, "--amount", "-a", help="Amount in dollars per trade", envvar="TRADE_AMOUNT"),
          verbose: bool = typer.Option(False, "--verbose", "-v", help="Show detailed analysis messages"),
          min_edge: float = typer.Option(0.10, "--min-edge", help="Minimum edge to place a trade (0.0-1.0)", envvar="MIN_EDGE"),
      ):
      ```
    - `status` command (future — just print "Coming soon" for now)
    - On start:
      1. Load settings (merge CLI flags with env vars)
      2. Print banner: bot name, mode (PAPER/LIVE), amount, min edge
      3. If live mode: show warning "This will use REAL money. Press Enter to continue or Ctrl+C to cancel"
      4. Initialize and start the requested bot
    - Banner example:
      ```
      ┌────────────────────────────────────────┐
      │  Bitcoin 5-Minute Prediction Bot     │
      │  Mode: PAPER TRADING                 │
      │  Trade Amount: $5.00                  │
      │  Minimum Edge: 10%                    │
      └────────────────────────────────────────┘
      ```

  **Must NOT do**:
  - Do NOT implement async — Typer handles sync functions
  - Do NOT add bots other than btc-5min (framework ready, but only one bot implemented)

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 3
  - **Blocks**: Task 19
  - **Blocked By**: Tasks 1, 3, 6

  **References**:
  - Typer: `import typer; app = typer.Typer()`
  - Typer env vars: `typer.Option(..., envvar="VAR_NAME")`
  - Rich Panel: `from rich.panel import Panel; console.print(Panel(text))`

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: CLI help displays correctly
    Tool: Bash
    Steps:
      1. Run `uv run crypto-bot --help`
      2. Run `uv run crypto-bot start --help`
    Expected Result: Shows app name, start command with all flags (--paper, --amount, --verbose, --min-edge)
    Evidence: .sisyphus/evidence/task-16-cli-help.txt
  ```

  **Commit**: YES (group with Wave 3)
  - Files: src/crypto_bots/cli.py

- [x] 17. Dashboard Renderer

  **What to do**:
  - Create `src/crypto_bots/bots/btc_5min/dashboard.py` with:
    - `BotDashboard` class:
      - `__init__(console: BotConsole)` — stores console, initializes Rich components
      - `render(state: dict) -> RenderableType` — generates the full dashboard layout
      - Dashboard sections:
        1. **Market Panel**: Current market name, time remaining, status
        2. **Price Panel**: Current BTC price, 5-min change, trend arrow (↑/↓)
        3. **Signal Panel**: Latest strategy signals with color-coded strength
        4. **Position Table**: Open positions with entry price, current value, PnL
        5. **Trade Log**: Last 10 trades with timestamps, direction, amount, result
        6. **Summary Bar**: Total PnL, win rate, trades today, balance
    - Use `rich.layout.Layout` for arranging panels
    - Use `rich.table.Table` for positions and trade log
    - Use `rich.panel.Panel` for market info and signals
    - Color scheme:
      - Profit/UP: green
      - Loss/DOWN: red
      - Neutral/Info: cyan
      - Warning: yellow
      - Signal strength: gradient (red → yellow → green)
    - Time remaining format: "2 minutes 30 seconds left" (not "150s" or "2:30")

  **Must NOT do**:
  - Do NOT use `rich.live.Live` here — that's handled by the bot main loop
  - Do NOT make any API calls — pure rendering from state dict

  **Recommended Agent Profile**:
  - **Category**: `visual-engineering`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES
  - **Parallel Group**: Wave 3
  - **Blocks**: Task 19
  - **Blocked By**: Tasks 2, 4

  **References**:
  - Rich Layout: `from rich.layout import Layout`
  - Rich Table: `from rich.table import Table`
  - Rich Panel: `from rich.panel import Panel`
  - Rich Text: `from rich.text import Text` for colored text fragments

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Dashboard renders without errors
    Tool: Bash
    Steps:
      1. Run `uv run python -c "
from crypto_bots.bots.btc_5min.dashboard import BotDashboard
from crypto_bots.core.console import BotConsole
dashboard = BotDashboard(BotConsole())
# Render with sample state
state = {
    'market_name': 'Bitcoin Up or Down 4:05-4:10 PM',
    'time_remaining': 150,
    'btc_price': 84521.0,
    'positions': [],
    'trades': [],
    'total_pnl': 0.0,
    'win_rate': 0.0,
    'balance': 1000.0,
    'signals': {},
}
renderable = dashboard.render(state)
print(type(renderable).__name__)
print('PASS')"` 
    Expected Result: Returns a Rich renderable (Layout or Panel), PASS
    Evidence: .sisyphus/evidence/task-17-dashboard.txt
  ```

  **Commit**: YES (group with Wave 3)
  - Files: src/crypto_bots/bots/btc_5min/dashboard.py

### Wave 4 — Integration (3 tasks, sequential dependencies)

- [x] 18. BTC 5-Minute Bot Main Loop

  **What to do**:
  - Create `src/crypto_bots/bots/btc_5min/bot.py` with:
    - `BTC5MinBot(BaseBot)` class:
      - `setup()` — initialize all components:
        - MarketDiscovery, OrderManager or PaperTradingEngine (based on mode), BinanceFeed
        - IndicatorEngine, OrderBookAnalyzer, SignalEngine
        - BotDashboard
        - HeartbeatManager (if live mode)
      - `run_loop()` — main trading loop:
        ```
        while self.is_running:
            1. Find current or next active BTC 5-min market
            2. Wait until market window is open (if necessary)
            3. Start Binance price feed (if not running)
            4. Fetch Polymarket orderbook for this market
            5. Get latest candles from Binance feed
            6. Calculate technical indicators
            7. Analyze orderbook
            8. Get current market odds (Up price, Down price)
            9. Run strategy engine to get decision
            10. If decision is BUY_UP or BUY_DOWN: place trade
            11. Update dashboard with current state
            12. Sleep for poll_interval (default 10s)
            13. When market window closes: check resolution, update PnL
            14. Move to next market window
        ```
      - `shutdown()` — cleanup:
        - Cancel all open orders (if live)
        - Stop heartbeat (if live)
        - Stop Binance feed
        - Print final PnL summary: "Session complete! You made $X.XX across Y trades (Z% win rate)"
    - Market lifecycle management:
      - Track which market we're currently in
      - Detect when market closes (current_time > market.end_time)
      - After close: wait for resolution, resolve paper positions, move to next
    - Rich Live display integration:
      ```python
      with Live(dashboard.render(state), refresh_per_second=2) as live:
          while self.is_running:
              # ... trading logic ...
              live.update(dashboard.render(state))
      ```
  - Create `src/crypto_bots/bots/btc_5min/strategy.py` with:
    - `BTC5MinStrategy` class:
      - Wraps SignalEngine with BTC-specific signal weights
      - `decide(candles, orderbook_snapshot, market_info) -> StrategyDecision`
      - Handles the full analysis pipeline: indicators → orderbook → combine → decision

  **Must NOT do**:
  - Do NOT trade in a market that's about to close (< 30 seconds remaining)
  - Do NOT hold more than max_position_per_market in a single market
  - Do NOT retry orders indefinitely — max 2 retries, then skip this market
  - Do NOT use asyncio — all threading

  **Recommended Agent Profile**:
  - **Category**: `deep`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO (depends on all Wave 2 + Wave 3)
  - **Parallel Group**: Wave 4 (sequential)
  - **Blocks**: Task 19
  - **Blocked By**: Tasks 7, 8, 9, 10, 11, 12, 15, 17

  **References**:
  - BaseBot from Task 7: template method pattern (setup → run_loop → shutdown)
  - Rich Live: `from rich.live import Live`
  - All Wave 2 modules: auth, markets, trading, binance, paper
  - All Wave 3 modules: indicators, orderbook, signals, dashboard
  - Market resolution: check if market is closed, then determine outcome (UP/DOWN)

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Bot class is importable and has correct structure
    Tool: Bash
    Steps:
      1. Run `uv run python -c "
from crypto_bots.bots.btc_5min.bot import BTC5MinBot
from crypto_bots.bots.base import BaseBot
assert issubclass(BTC5MinBot, BaseBot)
print('BTC5MinBot OK')"` 
    Expected Result: Prints 'BTC5MinBot OK'
    Evidence: .sisyphus/evidence/task-18-bot-class.txt

  Scenario: Bot initializes in paper mode without real credentials
    Tool: Bash
    Steps:
      1. Run `PAPER_MODE=true uv run python -c "
from crypto_bots.bots.btc_5min.bot import BTC5MinBot
from crypto_bots.core.config import load_settings
from crypto_bots.core.console import BotConsole
settings = load_settings()
settings.paper_mode = True
bot = BTC5MinBot(settings, BotConsole())
print('Bot initialized in paper mode OK')"` 
    Expected Result: Prints success message without errors
    Evidence: .sisyphus/evidence/task-18-bot-init.txt
  ```

  **Commit**: YES (group with Wave 4)
  - Message: `feat(btc-5min): add bot main loop and end-to-end integration`
  - Files: src/crypto_bots/bots/btc_5min/bot.py, src/crypto_bots/bots/btc_5min/strategy.py

- [x] 19. End-to-End Wiring & Paper Trading Test

  **What to do**:
  - Wire the CLI to the bot:
    - In `cli.py` `start` command: import and instantiate `BTC5MinBot`
    - Validate bot name (only "btc-5min" supported for now, print error for others)
    - Create Settings from CLI flags + env vars
    - Create BotConsole with verbose setting
    - Instantiate BTC5MinBot and call `start()`
  - Run end-to-end test:
    - `crypto-bot start btc-5min --paper --amount 5 --verbose`
    - Verify the full pipeline works: CLI → config → bot init → market discovery → price feed → analysis → paper trade → dashboard
  - Fix any integration issues found during testing:
    - Import paths
    - Model mismatches between modules
    - Thread safety issues
    - Console output formatting
  - Ensure graceful Ctrl+C shutdown works end-to-end

  **Must NOT do**:
  - Do NOT add new features during integration — only fix wiring issues
  - Do NOT refactor existing module APIs — adapt the wiring layer to existing interfaces

  **Recommended Agent Profile**:
  - **Category**: `deep`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: NO (depends on Task 18)
  - **Parallel Group**: Wave 4 (after Task 18)
  - **Blocks**: F1-F4
  - **Blocked By**: Tasks 16, 17, 18

  **References**:
  - cli.py from Task 16
  - BTC5MinBot from Task 18
  - All modules across the project

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: Full paper trading pipeline runs
    Tool: interactive_bash (tmux)
    Preconditions: Internet access (for Gamma API and Binance WS)
    Steps:
      1. Start tmux session: `new-session -d -s bot-test`
      2. Send command: `send-keys -t bot-test 'uv run crypto-bot start btc-5min --paper --amount 5 --verbose' Enter`
      3. Wait 30 seconds for bot to start and process
      4. Capture output: `capture-pane -t bot-test -p`
      5. Send Ctrl+C: `send-keys -t bot-test C-c`
      6. Wait 5 seconds for shutdown
      7. Capture final output: `capture-pane -t bot-test -p`
    Expected Result: 
      - Banner displays with mode, amount, edge
      - Market discovery messages appear
      - Price feed connection message appears
      - Strategy analysis messages appear (if market is active)
      - Ctrl+C triggers graceful shutdown with summary
    Failure Indicators: Traceback, ModuleNotFoundError, hung process
    Evidence: .sisyphus/evidence/task-19-e2e-run.txt, .sisyphus/evidence/task-19-e2e-shutdown.txt

  Scenario: CLI rejects unknown bot name
    Tool: Bash
    Steps:
      1. Run `uv run crypto-bot start unknown-bot --paper 2>&1`
    Expected Result: Error message: "Unknown bot: unknown-bot. Available bots: btc-5min"
    Evidence: .sisyphus/evidence/task-19-unknown-bot.txt
  ```

  **Commit**: YES (group with Wave 4)
  - Files: src/crypto_bots/cli.py (updated), any fixes across modules

- [ ] 20. Polish: .env.example, Help Text, Error Messages

  **What to do**:
  - Create `.env.example` with all environment variables documented:
    ```
    # Polymarket Account (required for live trading, not needed for paper mode)
    # PRIVATE_KEY=0x...  # Your wallet's private key (never share this!)
    # FUNDER_ADDRESS=0x...  # Your proxy wallet address (find at polymarket.com/settings)
    
    # Trading Settings
    PAPER_MODE=true  # Set to false for real trading
    TRADE_AMOUNT=5.0  # Dollars per trade
    MIN_EDGE=0.10  # Minimum edge to trade (0.0-1.0, 0.10 = 10%)
    
    # Bot Settings
    POLL_INTERVAL=10  # Seconds between market checks
    HEARTBEAT_INTERVAL=5  # Seconds between heartbeats (live mode)
    MAX_POSITION_PER_MARKET=50  # Max dollars in one market
    ```
  - Review all console messages across all modules for:
    - Plain English (no jargon)
    - Consistent color coding
    - Helpful error messages with actionable advice
  - Ensure `--help` text for all CLI commands is clear and helpful
  - Add a startup check: verify internet connectivity before starting

  **Must NOT do**:
  - Do NOT include actual private keys or credentials in .env.example
  - Do NOT create README.md or other documentation files (not requested)

  **Recommended Agent Profile**:
  - **Category**: `quick`
  - **Skills**: []

  **Parallelization**:
  - **Can Run In Parallel**: YES (with Task 19, mostly independent)
  - **Parallel Group**: Wave 4
  - **Blocks**: F1-F4
  - **Blocked By**: Tasks 3, 16

  **References**:
  - Settings from Task 3: all configurable environment variables
  - Console from Task 4: BotConsole message formats

  **Acceptance Criteria**:

  **QA Scenarios:**
  ```
  Scenario: .env.example contains all expected variables
    Tool: Bash
    Steps:
      1. Run `cat .env.example`
    Expected Result: Contains PRIVATE_KEY, FUNDER_ADDRESS, PAPER_MODE, TRADE_AMOUNT, MIN_EDGE, POLL_INTERVAL, HEARTBEAT_INTERVAL, MAX_POSITION_PER_MARKET (all commented out or with defaults)
    Evidence: .sisyphus/evidence/task-20-env-example.txt
  ```

  **Commit**: YES (group with Wave 4)
  - Files: .env.example, any console message fixes across modules

## Final Verification Wave (MANDATORY — after ALL implementation tasks)

> 4 review agents run in PARALLEL. ALL must APPROVE. Rejection → fix → re-run.

- [ ] F1. **Plan Compliance Audit** — `oracle`
  Read the plan end-to-end. For each "Must Have": verify implementation exists (read file, run command). For each "Must NOT Have": search codebase for forbidden patterns (asyncio imports, hardcoded amounts, financial jargon in console output, web server code) — reject with file:line if found. Check evidence files exist in `.sisyphus/evidence/`. Compare deliverables against plan.
  Output: `Must Have [N/N] | Must NOT Have [N/N] | Tasks [N/N] | VERDICT: APPROVE/REJECT`

- [ ] F2. **Code Quality Review** — `unspecified-high`
  Run linter (ruff check src/). Review all files for: `as any`, empty except blocks, bare `print()` (should use BotLogger), hardcoded API URLs (should use constants), unused imports. Check AI slop: excessive comments, over-abstraction, generic names (data/result/item/temp). Verify all imports resolve.
  Output: `Lint [PASS/FAIL] | Files [N clean/N issues] | VERDICT`

- [ ] F3. **Paper Trading QA** — `unspecified-high`
  Start from clean state. Run `crypto-bot start btc-5min --paper --amount 5 --verbose` via tmux. Verify: (1) Color-coded output appears (2) Market discovery messages print (3) Strategy analysis messages print (4) Paper trades execute with green/red colors (5) PnL displays in plain English (6) Ctrl+C gracefully shuts down. Save terminal screenshots.
  Output: `Scenarios [N/N pass] | VERDICT`

- [ ] F4. **Scope Fidelity Check** — `deep`
  For each task: read "What to do", read actual file. Verify 1:1 match. Check "Must NOT do" compliance. Detect scope creep: extra features not in plan, over-engineered abstractions, unnecessary files. Flag unaccounted changes.
  Output: `Tasks [N/N compliant] | VERDICT`

---

## Commit Strategy

| After Wave | Commit Message | Key Files |
|-----------|---------------|-----------|
| Wave 1 | `feat(core): add project scaffolding and shared foundation modules` | pyproject.toml, core/*.py, bots/base.py, feeds/base.py |
| Wave 2 | `feat(polymarket): add auth, market discovery, trading, and price feed` | polymarket/*.py, feeds/binance.py |
| Wave 3 | `feat(strategy): add analysis engine, CLI, and dashboard` | analysis/*.py, cli.py, dashboard.py |
| Wave 4 | `feat(btc-5min): add bot main loop and end-to-end integration` | bots/btc_5min/*.py, .env.example |
| Final | `chore: final polish after verification` | Any fixes from F1-F4 |

---

## Success Criteria

### Verification Commands
```bash
# Install and verify package
pip install -e .
crypto-bot --help  # Expected: shows start/status subcommands with descriptions

# Paper trading (runs for ~30 seconds to verify)
crypto-bot start btc-5min --paper --amount 5 --verbose
# Expected: Color-coded Rich output, market discovery, strategy signals, paper trades, PnL

# Verify no asyncio usage
grep -r "asyncio\|async def\|await " src/crypto_bots/ | wc -l  # Expected: 0

# Verify no hardcoded amounts
grep -rn "amount.*=.*[0-9]" src/crypto_bots/ --include="*.py" | grep -v "default\|example\|test\|max_amount\|min_amount"  # Expected: 0 hardcoded trade amounts

# Verify plain English (no jargon like GTC, FOK, CLOB in user-facing output)
grep -rn "GTC\|FOK\|CLOB\|EIP-712\|HMAC" src/crypto_bots/core/console.py  # Expected: 0 matches in user-facing strings
```

### Final Checklist
- [ ] All "Must Have" present (paper mode, live mode, configurable amount, Rich output, multi-signal, graceful shutdown, rate limiting, heartbeat, market discovery)
- [ ] All "Must NOT Have" absent (no web UI, no asyncio, no jargon in output, no hardcoded amounts, no backtesting, no unit tests, no non-BTC markets implemented)
- [ ] `crypto-bot start btc-5min --paper --amount 5 --verbose` runs successfully
- [ ] Color-coded output with green/red/yellow/cyan visible in terminal
- [ ] Graceful Ctrl+C shutdown prints PnL summary
