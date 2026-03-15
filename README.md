# crypto-p-bots

A Python trading bot that trades 5-minute Bitcoin up/down prediction markets on Polymarket. It discovers upcoming BTC 5-minute markets, analyzes momentum, orderbook, and odds signals, and places trades automatically. The bot supports paper trading for simulation and live trading via the Polymarket CLOB API. A real-time Rich terminal dashboard displays positions, trades, PnL, signals, and logs.

## Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) (Python package manager)
- A Polymarket account with a funded proxy wallet for live trading

## Installation

```bash
git clone <repo-url>
cd crypto-p-bots
uv sync
```

## Configuration

Copy `.env.example` to `.env`.

Paper trading requires no credentials. Set `PAPER_MODE=true`.

For live trading, set `PRIVATE_KEY` to your 64-character hex key without the `0x` prefix, set `FUNDER_ADDRESS` to your proxy wallet address, and set `PAPER_MODE=false`.

## Usage - CLI

The entry point is `crypto-bot start btc-5min`.

```bash
# Paper trading (safe, no real money)
uv run crypto-bot start btc-5min --paper

# Paper trading with custom risk
uv run crypto-bot start btc-5min --paper --risk 5 --max-position 50

# Live trading with take-profit and stop-loss enabled
uv run crypto-bot start btc-5min --take-profit --stop-loss

# Live trading with custom trailing percentages
uv run crypto-bot start btc-5min -t --trailing-tp 3 -s --trailing-sl 8
```

### CLI Flags

| Flag | Short | Default | Description |
| :--- | :--- | :--- | :--- |
| **General** | | | |
| `--paper` | `-p` | off (live) | Simulate trades without real money |
| `--verbose` | `-v` | off | Show detailed debug output |
| **Position Sizing** | | | |
| `--risk` | `-r` | `2.0` | Risk this % of account balance per trade |
| `--min-position` | `-m` | `1.0` | Minimum USD per trade (position floor) |
| `--max-position` | `-M` | `100.0` | Maximum total exposure per market |
| `--min-balance` | `-b` | `50.0` | Shut down if balance drops below this % of peak |
| **Take Profit** | | | |
| `--take-profit` | `-t` | off | Enable trailing take-profit |
| `--trailing-tp` | | `5.0` | Trailing TP pullback % from peak (when TP is on) |
| **Stop Loss** | | | |
| `--stop-loss` | `-s` | off | Enable trailing stop-loss |
| `--trailing-sl` | | `5.0` | Trailing SL % from peak (when SL is on) |

## Interactive Commands

Type these commands while the dashboard is active:

- `help`: Show available commands.
- `close <id>`: Close position by ID shown in the Positions table.
- `close all`: Close all open positions.
- `set <flag> <value>`: Change a setting live. Examples: `set risk 5`, `set tp 10`, `set tp off`, `set sl 8`, `set sl off`.
- `shutdown`: Close all positions and stop the bot.
- `status`: Show current settings summary.

Settable flags: `risk`, `min-position` (or `min-pos`), `max-position` (or `max-pos`), `min-balance`, `take-profit` (or `tp`), `trailing-tp`, `stop-loss` (or `sl`), `trailing-sl`, `edge` (or `min-edge`), `poll`, `stop-win`, `per-position-stop` (or `pp-stop`), `reinvest`, `tp-ceiling`, `tp-cooldown`.

## Dashboard Layout

The Rich terminal dashboard includes these sections:

- **Status bar**: Countdown timer, market status, BTC price, UP/DN token prices, and beat price.
- **Signals**: Momentum, orderbook, market odds, and mean reversion scores with confidence levels.
- **Summary**: PnL, win rate, trade count, and current balance.
- **Positions table**: Direction, shares, cost, and unrealized PnL.
- **Trades table**: Recent trades with time, direction, shares, price, and value.
- **Logs**: Tailed activity feed with the newest entries always visible.
- **Config**: Current bot settings.
- **Analysis**: Momentum notes, strategy reasoning, and trailing stop status.
- **Command input**: Area to type commands while the dashboard runs.

## Architecture

```
src/crypto_bots/
├── cli.py                  # Typer CLI entry point
├── core/
│   ├── config.py           # Settings dataclass, env loading, validation
│   ├── console.py          # Rich console wrapper with log buffer
│   ├── models.py           # Data models (Position, Trade, MarketInfo, etc.)
│   └── rate_limiter.py     # API rate limiting
├── feeds/
│   ├── binance.py          # Binance WebSocket for BTC candles
│   ├── crypto_prices.py    # Real-time BTC price feed (Polymarket RTDS)
│   └── polymarket.py       # Polymarket CLOB WebSocket for token prices
├── analysis/
│   ├── indicators.py       # Technical indicators
│   ├── orderbook.py        # Orderbook analysis
│   └── signals.py          # Signal engine (momentum, orderbook, odds, mean reversion)
├── polymarket/
│   ├── auth.py             # Polymarket authentication
│   ├── markets.py          # Market discovery (finds upcoming BTC 5-min markets)
│   ├── paper.py            # Paper trading engine (simulated orders)
│   └── trading.py          # Live order management (CLOB API)
└── bots/
    ├── base.py             # Base bot class with lifecycle management
    └── btc_5min/
        ├── bot.py          # Main bot loop, market lifecycle, risk management
        ├── strategy.py     # BTC 5-min strategy (wraps signal engine)
        ├── dashboard.py    # Rich terminal dashboard
        └── commands.py     # Interactive command system
```

## How It Works

1. The bot discovers the next upcoming BTC 5-minute prediction market on Polymarket.
2. It subscribes to real-time price feeds (Polymarket WS for token prices, Binance/RTDS for BTC price).
3. It waits for the trading window to open.
4. Each tick: fetches the orderbook, builds indicators, evaluates signals, and applies signal confirmation (2-tick debounce).
5. Trades are placed based on signal strength with variable position sizing.
6. Risk is managed via trailing stops, per-position stops, take-profit with optional trailing, HOLD exits, and exit-window mode.
7. When the market closes, positions are resolved, PnL is tracked, and the bot rotates to the next market.

### Take-Profit System

The take-profit system uses trailing mode when enabled via `--take-profit`:

- **Trailing mode**: The bot tracks peak profit and sells when profit drops `--trailing-tp`% from the peak. For example, with `--trailing-tp 5`, if profit peaks at 15%, the bot sells when profit falls to 10%.
- **Threshold**: A built-in 15% profit threshold must be reached before trailing begins.
- **Time adjustment**: In the last 150 seconds of a market window, profit thresholds are halved to lock in smaller gains before the window closes.

## Environment Variables

### Credentials

| Variable | Default | Description |
| :--- | :--- | :--- |
| `PRIVATE_KEY` | | Ethereum private key (hex, 64 chars). Required for live trading. |
| `FUNDER_ADDRESS` | | Polymarket proxy wallet address. Required for live trading. |

### Env-Only Settings

| Variable | Default | Description |
| :--- | :--- | :--- |
| `POLL_INTERVAL` | `10.0` | Seconds between market checks. |
| `MIN_EDGE` | `0.10` | Minimum edge threshold (0.10 = 10%). |
| `MAX_ORDER_FAILURES` | `5` | Skip market after N failed orders. |

### Strategy Tuning (env-only)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `VOL_REGIME_LOOKBACK_SECONDS` | `120.0` | Volatility regime lookback window. |
| `VOL_HIGH_THRESHOLD` | `0.003` | High volatility threshold. |
| `VOL_LOW_THRESHOLD` | `0.001` | Low volatility threshold. |
| `DAMPENING_RSI_DISTANCE_BASE` | `20.0` | RSI dampening base. |
| `DAMPENING_RSI_DISTANCE_MAX` | `40.0` | RSI dampening max. |
| `MOMENTUM_GATE_BASE` | `0.10` | Momentum gate base threshold. |

### Paper Trading Simulation (env-only)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `PAPER_FAILURE_RATE` | `0.10` | Simulated order failure rate. |
| `PAPER_LATENCY_MIN_MS` | `200` | Simulated min order latency (ms). |
| `PAPER_LATENCY_MAX_MS` | `500` | Simulated max order latency (ms). |
| `PAPER_FEE_PCT` | `1.5` | Simulated trading fee %. |

### Infrastructure (env-only)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `HEARTBEAT_INTERVAL` | `5.0` | Heartbeat interval in seconds. |
| `CLOB_HOST` | `https://clob.polymarket.com` | Polymarket CLOB API host. |
| `GAMMA_HOST` | `https://gamma-api.polymarket.com` | Polymarket Gamma API host. |
| `CHAIN_ID` | `137` | Blockchain chain ID (Polygon). |
| `SIGNATURE_TYPE` | `2` | Signature type (2 = GNOSIS_SAFE). |
