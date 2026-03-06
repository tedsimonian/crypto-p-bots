#!/bin/bash

# Old defaults (pre-realism simulation):
# uv run crypto-bot start btc-5min --paper \
#   --risk-pct 2 --max-position 6 --min-edge 0.10 \
#   --per-position-stop 20 --min-balance 22 \
#   --take-profit 10 --tp-cooldown 0 --ml --ml-warmup 150 --ml-anomaly-penalty 0.50 --ml-training-data-source dual

# Tuned for realistic paper simulation (variable slippage, fill failures, latency):
uv run crypto-bot start btc-5min --paper \
  --risk-pct 2 --max-position 6 --min-edge 0.15 \
  --per-position-stop 20 --min-balance 22 \
  --take-profit 10 --take-profit-ceiling 0.78 \
  --hold-exit-loss 10 --tp-cooldown 30 \
  --ml --ml-warmup 150 --ml-anomaly-penalty 0.50 --ml-training-data-source single
