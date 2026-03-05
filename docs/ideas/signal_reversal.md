# Idea: Signal Reversal & Direction Stickiness

## Observed Behavior
Once the bot picks a direction (UP or DOWN), it tends to stay in that position for the entire 5-minute market. It rarely flips to the opposite side, even when conditions change.

## Why This Happens
Three reinforcing mechanisms cause "directional stickiness":

1. **Signal Confirmation Debounce**: The `_apply_signal_confirmation` logic requires signals to flip convincingly before switching. Brief dips are filtered as noise.
2. **Value Signal Dominance** (`VALUE_WEIGHT = 0.40`): The heaviest signal is "buy the cheap side." If UP is priced at 0.45, it keeps saying "BUY UP" until the price crosses 0.50 — which rarely happens in 5 minutes.
3. **No Active Reversal Logic**: The bot doesn't have a "sell current position and flip to opposite side" action. It can only exit via stop-loss or take-profit, then potentially re-enter.

## Potential Solutions

### A. Reduce Debounce Sensitivity
Lower the confirmation threshold so direction reversals happen faster within a market.

### B. Add a "Reversal" Action
If the combined score flips sign by a large margin (e.g., +0.30 → -0.30), automatically sell the current position and enter the opposite side.

### C. Time-Decay the Signal State
As time passes within a market, gradually weaken the debounce lock so the bot becomes more open to reversals in the final minutes.

### D. Mid-Market Re-Evaluation
At the halfway point (~150s remaining), re-evaluate signals from scratch (ignoring the debounce state) to decide whether to hold, exit, or reverse.
