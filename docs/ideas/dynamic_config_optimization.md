# Idea: Dynamic ML Config Optimization & Regime Tuning

## 1. Objective
Currently, ML configurations (weights, Z-score gates, window sizes) are static CLI flags. This idea proposes a system that **automatically adjusts these parameters** based on real-time win rates and detected market regimes (e.g., "Trending Range", "Low Volatility Chop", "Flash Crash Recovery").

## 2. Proposed Components

### A. Performance Scoreboard
Track a rolling 20-market performance score for the current configuration:
- **Accuracy**: (Correct Direction / Total Signals)
- **Profit Factor**: (Gross Profit / Gross Loss)
- **Sharpness**: (Average conviction on winning trades vs losing trades)

### B. Regime Detector
Extract "Meta-Features" to identify the current market state:
- **Volatility (ATR)**: Is the market moving fast or slow?
- **Trend Strength (ADX)**: Is there a clear direction?
- **Liquidity Ratio**: Average spread over the last 30 minutes.

### C. The "Optimizer" (Multi-Armed Bandit)
Instead of one static configuration, the bot occasionally "experiments" with slightly different gates:
1. **The Champion**: The current best-performing config.
2. **The Challenger**: A variant with slightly tighter/looser Z-score gates.
3. **Execution**: The bot runs the Champion for 80% of trades and the Challenger for 20% (Explore vs Exploit).

## 3. Implementation Steps

### Phase 1: Meta-Logging
- Log the `Settings` used for **every trade** into the `trades` table in SQLite.
- This creates a dataset of `Config -> Outcome`.

### Phase 2: Dynamic Weight Adjustment
- If the ML win rate over the last 20 markets is < 45%, automatically reduce `--ml-weight` to zero (Safety Switch).
- If the win rate is > 65%, increase `--ml-weight` to let the model drive more trades.

### Phase 3: Regime-Specific Gates
- Create a "Config Profile" for each regime:
    - **High-Vol Profile**: Looser ROC gates, higher anomaly penalty.
    - **Stable Profile**: Tighter spread gates, lower warmup requirements.
- The bot switches profiles automatically as `btc_volatilty` crosses certain thresholds.

## 4. Consequences & Insights
- **Insight**: We can query the database to see: *"Which Z-score gate actually resulted in the highest win rate during high-volatility sessions?"*
- **Auto-Correction**: The bot becomes self-healing, reducing its own influence during regimes where the training data is no longer relevant.
