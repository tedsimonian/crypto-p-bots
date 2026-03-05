# ML Model Strategy & Configuration Guide

This document explains how the "Brain" of your trading bot works, what it looks at to make decisions, and how your configuration changes its behavior—without the math-heavy jargon.

---

## 1. How the Bot "Learns" (The Database Memory)
Unlike some AI that requires months of pre-training, your bot is a **Fast Learner**.
- **The Library**: It reads from your `trades_paper.db` (or `trades_live.db`).
- **Persistence**: Every time you start the bot, it re-reads its entire history. If you have 158 resolved markets in your database, the bot "remembers" all 158 immediately.
- **Auto-Retrain**: Every time a new market finishes, the bot adds that result to its "memory" and retrains itself asynchronously. It never stops getting smarter.

---

## 2. What the Bot Looks At (The Features)
The bot doesn't just look at price; it looks at "Market Temperature" using 6 main indicators:

| Feature | What it measures | Why it matters |
| :--- | :--- | :--- |
| **Imbalance** | Buying vs Selling volume at the top of the book. | 0.80 means 80% of current orders are from Buyers. |
| **Pressure** | Total depth of Bids vs Asks (Top 10 levels). | Tells the bot if there are "walls" hiding behind the top price. |
| **Spread** | The gap between the best Buy and Sell price. | 0.01 is healthy. 0.50 means the market is "thin" and risky. |
| **RSI (14m)** | Overbought vs Oversold momentum. | Helps the bot identify if Bitcoin is being "stretched" too far. |
| **ROC (5m)** | Speed of price movement. | Measures how fast the price is moving over 5 minutes. |
| **Odds Diff** | Our price vs Polymarket's price. | If we think "UP" is 60% likely but the market says 50%, the bot sees an edge. |

---

## 3. Configuration & Consequences
Your configuration flags act as the **"Filters"** for the model's conviction.

### `--ml-warmup` (Default: 50)
- **What it does**: The minimum number of resolved markets needed before the bot trusts the ML signal.
- **Consequence**:
    - **Too Low (e.g., 10)**: The bot acts on very little data and might be "jittery" or overconfident.
    - **Higher (e.g., 200)**: The bot stays inactive for longer but only starts trading once it has a statistically significant "track record".

### `--ml-anomaly-penalty` (Default: 0.50)
- **What it does**: If the bot sees something it HAS NEVER SEEN BEFORE (an Anomaly), it cuts its signal strength by this factor.
- **Consequence**:
    - **Set to 1.0**: The bot completely stops trading during anomalies.
    - **Set to 0.20**: The bot reduces its conviction by 20%. It still trades if the other signals are very strong, but it's more cautious.

### `--ml-spr-low` / `--ml-spr-high` (Z-score Gates)
- **What it does**: Defines the "Magnitude" of what the bot considers weird for the **Spread**.
- **Example**:
    - Normally, your spread is $0.01. If the spread hits $0.20, that's a "High Anomaly". 
    - If you set `--ml-spr-high 5.0`, the bot will flag $0.20 as an anomaly.
    - If the spread is $0.00, it's a "Low Anomaly" (it's too good!). We set `--ml-spr-low -20.0` to ignore these "good" anomalies.

---

## 4. Practical Examples

### Scenario A: The "Flash Crash" Protection
**State**: BTC drops 2% in 1 minute. Spread jumps to $0.40. Imbalance hits 0.05 (mega-selling).
- **Model Result**: It's a huge anomaly (Spread Z-score = 8.5).
- **If `--ml-anomaly-penalty 1.0`**: The bot is Gated. NO TRADES.
- **If `--ml-anomaly-penalty 0.5`**: The bot's score is cut in half. It likely stays on "HOLD" unless the value gap is massive.

### Scenario B: The "Perfect Market"
**State**: BTC is flat. Spread is $0.00. Liquidity is massive.
- **Model Result**: Spread Z-score is -12.0 (Lower than normal).
- **Consequence**: Because our `--ml-spr-low` is set to `-20.0`, the bot does **NOT** flag this as an anomaly. It trades normally because "Zero spread" is a good thing for us!

### Scenario C: The "Loud" Market
**State**: High volatility but nothing extreme. ROC Z-score is 3.5.
- **If threshold is 3.0**: Anomaly! (Penalty applied).
- **If threshold is 4.5 (Our Default)**: Normal volatility. Bot trades with full conviction.

---

## Summary for Configuration
- **Start Cautious**: Use `--ml-warmup 200` and `--ml-anomaly-penalty 0.8`.
- **Trust the Model More**: Once you have 500+ markets, you can lower `--ml-warmup` and reduce the `--ml-anomaly-penalty` to `0.3` to let the AI be more aggressive.
