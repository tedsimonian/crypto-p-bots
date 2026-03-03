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

Environment variables from `.env.example`:

- `PRIVATE_KEY`: Ethereum private key. Required for live trading.
- `FUNDER_ADDRESS`: Polymarket proxy wallet address. Required for live trading.
- `PAPER_MODE`: Enable paper trading mode. Default: `true`.
- `TRADE_AMOUNT`: USDC amount per trade. Default: `5.0`.
- `MIN_EDGE`: Minimum edge threshold as a decimal. Default: `0.10`.
- `POLL_INTERVAL`: Seconds between market and price checks. Default: `10.0`.
- `HEARTBEAT_INTERVAL`: Seconds between heartbeats for live connections. Default: `5.0`.
- `MAX_POSITION_PER_MARKET`: Maximum USDC exposure per market. Default: `50.0`.
- `CLOB_HOST`: Polymarket CLOB API host. Default: `https://clob.polymarket.com`.
- `GAMMA_HOST`: Polymarket Gamma API host. Default: `https://gamma-api.polymarket.com`.
- `CHAIN_ID`: Blockchain chain ID. Default: `137`.
- `SIGNATURE_TYPE`: Authentication signature type. Default: `2`.
- `VERBOSE`: Enable detailed debug logging. Default: `false`.

## Usage - CLI

The entry point is `crypto-bot start btc-5min`.

```bash
# Paper trading (safe, no real money)
uv run crypto-bot start btc-5min --paper

# Paper trading with custom sizing
uv run crypto-bot start btc-5min --paper --amount 10 --max-position 50

# Live trading (REAL MONEY - requires credentials in .env)
uv run crypto-bot start btc-5min --amount 5 --max-position 25
```

### CLI Flags

| Flag | Short | Description |
| :--- | :--- | :--- |
| **General** | | |
| `--paper` | `-p` | Simulate trades without real money |
| `--verbose` | `-v` | Show detailed debug output |
| **Trade Sizing** | | |
| `--amount` | `-a` | Fixed USD per trade (default: 1.0). Ignored when --risk-pct is set |
| `--max-position` | `-m` | Max total exposure per market (default: 5.0) |
| `--risk-pct` | `-x` | Risk X% of account balance per trade. Overrides --amount |
| `--reinvest-pct` | `-r` | % of net profits to reinvest above max position cap (default: 70) |
| `--min-edge` | `-e` | Minimum edge to trade (default: 0.10 = 10%) |
| **Risk Management** | | |
| `--trailing-stop-loss` | `-l` | Sell all if position value drops X% from peak |
| `--trailing-stop-win` | `-w` | Sell if profit pulls back X% of cost from peak |
| `--hard-loss-pct` | `-L` | Shut down after losing X% of starting capital |
| `--hard-loss-usd` | `-U` | Shut down after losing $X total |
| `--min-balance` | `-b` | Shut down if balance falls to $X |
| `--min-balance-pct` | `-B` | Shut down if balance falls to X% of peak (high-water mark) |
| `--max-order-failures` | `-F` | Skip market after N consecutive failed orders (default: 5) |

## Interactive Commands

Type these commands while the dashboard is active:

- `help`: Show available commands.
- `close <id>`: Close position by ID shown in the Positions table.
- `close all`: Close all open positions.
- `set <flag> <value>`: Change a setting live. Examples: `set amount 10`, `set risk 3`, `set stop-loss 15`, `set stop-loss off`.
- `shutdown`: Close all positions and stop the bot.
- `status`: Show current settings summary.

Settable flags include: `amount`, `risk`, `risk-pct`, `min-edge`, `edge`, `max-position`, `max-pos`, `stop-loss`, `stop-win`, `poll`, `min-balance`, `min-balance-pct`, `max-failures`, and `reinvest`.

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
6. Risk is managed via trailing stops, per-position stops, take-profit, HOLD exits, and exit-window mode.
7. When the market closes, positions are resolved, PnL is tracked, and the bot rotates to the next market.
## Environment Variables Table

| Variable | Default | Description |
| :--- | :--- | :--- |
| `PRIVATE_KEY` | | Ethereum private key (hex, 64 chars). Required for live trading. |
| `FUNDER_ADDRESS` | | Polymarket proxy wallet address. Required for live trading. |
| `PAPER_MODE` | `true` | Enable paper trading mode. |
| `TRADE_AMOUNT` | `5.0` | Fixed USD amount per trade. |
| `MIN_EDGE` | `0.10` | Minimum edge threshold (0.10 = 10%). |
| `POLL_INTERVAL` | `10.0` | Polling interval in seconds. |
| `HEARTBEAT_INTERVAL` | `5.0` | Heartbeat interval in seconds. |
| `MAX_POSITION_PER_MARKET` | `50.0` | Max total exposure per market in USD. |
| `CLOB_HOST` | `https://clob.polymarket.com` | Polymarket CLOB API host. |
| `GAMMA_HOST` | `https://gamma-api.polymarket.com` | Polymarket Gamma API host. |
| `CHAIN_ID` | `137` | Blockchain chain ID (Polygon). |
| `SIGNATURE_TYPE` | `2` | Signature type (2 = GNOSIS_SAFE). |
| `VERBOSE` | `false` | Enable verbose logging. |
| `TRAILING_STOP_LOSS_PCT` | | Sell all if position value drops X% from peak. |
| `TRAILING_STOP_WIN_PCT` | | Sell if profit pulls back X% of cost from peak. |
| `HARD_LOSS_LIMIT_PCT` | | Shut down after losing X% of starting capital. |
| `HARD_LOSS_LIMIT_USD` | | Shut down after losing $X total. |
| `RISK_PCT` | | Risk X% of account balance per trade. |
| `MIN_BALANCE` | | Shut down if balance falls to $X. |
| `MIN_BALANCE_PCT` | | Shut down if balance falls to X% of peak. |
| `MAX_ORDER_FAILURES` | `5` | Skip market after N consecutive failed orders. |
| `PER_POSITION_STOP_LOSS_PCT` | | Sell position if it loses X% from entry. |
| `HOLD_EXIT_LOSS_PCT` | `5.0` | Exit loss threshold for HOLD signals. |
| `HOLD_EXIT_TIME_THRESHOLD` | `120` | Exit time threshold (seconds) for HOLD signals. |
| `TAKE_PROFIT_PCT` | | Profit percentage to trigger exit. |
| `TAKE_PROFIT_PRICE_CEILING` | `0.85` | Token price ceiling to trigger exit. |
