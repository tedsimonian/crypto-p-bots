# Paper vs Live Execution Gap

## Problem

Win rates in live trading are materially lower than in paper trading, despite using
the same strategy, signals, and configuration. The gap is caused by structural
differences between the simulated paper engine and real Polymarket execution.

## Root Causes

### 1. Paper Fills Are Guaranteed — Live Fills Are Not

`PaperTradingEngine._execute_buy` always returns `FILLED` (unless out of balance).
Live orders use FOK (Fill-Or-Kill) via `OrderManager._post_fok_order` — if the
orderbook can't fill at the computed price, the order is killed entirely. The
highest-edge trades tend to sit on the thinnest liquidity, so the best
opportunities are the most likely to be missed in live.

### 2. Slippage Is Underestimated

Paper applies a fixed 0.5% slippage (`_SLIPPAGE_PCT = 0.005`). Real slippage
depends on order size vs book depth, market impact from our own order, and price
movement between signal and execution. A flat 0.5% is likely too generous for many
trades.

### 3. Latency & Execution Timing

Paper executes instantaneously in the same tick. Live orders go through rate-limit
waits, price calculation API calls, order signing, and `post_order` round-trips.
In fast-moving 5-minute BTC markets, the signal price can be stale by the time the
order lands.

### 4. Asymmetric Exit Quality

Paper `sell_position` always fills at `current_price * (1 - 0.5%)`. Live sells can
fail entirely (FOK rejected) or fill at a worse price, making stop losses and
take-profits less reliable and leaving us stuck in losing positions longer.

### 5. ML Training Bias

When using `--ml-training-data-source dual`, the model learns from paper data where
every order fills, slippage is constant, and execution is instant. It may overfit
to patterns that only work under idealized conditions.

## Proposed Improvements

| Change | Effect |
|--------|--------|
| Increase `_SLIPPAGE_PCT` to 1–2% | Makes paper results more conservative |
| Add random fill failures to paper (5–10% rejection rate) | Simulates real orderbook rejections |
| Add latency simulation (delay price by 1–2 ticks) | Accounts for stale signals |
| Track and log FOK rejection rate in live | Quantifies missed opportunities |
| Widen `min_edge` for live mode | Only takes trades with enough buffer for real friction |
| Use `--ml-training-data-source single` when live | Avoids paper bias in model training |

## Recommended Configuration Tuning

With realistic slippage (0.5–2.0%), fill failures (7.5%), and latency (1–4 tick delay)
now active, paper win rate will drop. These CLI flag adjustments compensate for the
added friction. Test in paper mode before applying to live.

### Selectivity (biggest impact)

| Flag | Default | Suggested | Why |
|------|---------|-----------|-----|
| `--min-edge` | `0.10` | `0.15`–`0.20` | A 10% edge gets eaten by 1–2% entry + exit slippage. Wider edge survives friction. |
| `--decision-threshold` | `0.20` | `0.25`–`0.30` | Higher bar = fewer but higher-conviction entries. |
| `--take-profit-pct` | `15.0` | `10.0`–`12.0` | Net profit on winners is smaller after slippage on both sides. Take gains earlier. |

### Risk management

| Flag | Default | Suggested | Why |
|------|---------|-----------|-----|
| `--per-position-stop-loss` | `20.0` | `15.0` | Entry is worse by 1–2%, so -20% at exit is really -22%. Cut earlier. |
| `--hold-exit-loss-pct` | `12.0` | `10.0` | Same logic — exit slippage stacks on top of displayed loss. |
| `--tp-cooldown` | `0` | `30`–`60` | After TP, wait before re-entering. Re-entry at a worse price is more punishing now. |
| `--take-profit-price-ceiling` | `0.85` | `0.75`–`0.80` | Cash out sooner when tokens get expensive. Asymmetric risk is worse with exit slippage. |

### Don't change

| Flag | Why leave it |
|------|-------------|
| `--amount` / `--risk-pct` | Increasing size to chase losses amplifies variance. |
| `--max-order-failures` | Simulated rejections count as failures now. Lowering this skips markets too fast. |
