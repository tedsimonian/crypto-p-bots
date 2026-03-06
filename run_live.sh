#!/bin/bash

echo "⚠️  WARNING: You are about to start trading with REAL money!"
read -p "Are you sure you want to continue? (y/n): " confirm
if [[ "$confirm" != "y" && "$confirm" != "Y" ]]; then
  echo "Aborted."
  exit 0
fi

uv run crypto-bot start btc-5min \
  --risk-pct 2 --max-position 6 --min-edge 0.15 \
  --per-position-stop 20 --min-balance 22 \
  --take-profit 10 --take-profit-ceiling 0.78 \
  --hold-exit-loss 10 --tp-cooldown 30 \
  --ml --ml-warmup 150 --ml-anomaly-penalty 0.50 --ml-training-data-source single
