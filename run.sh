#!/bin/bash

uv run crypto-bot start btc-5min --paper \
  --risk-pct 2 --max-position 6 --min-edge 0.10 \
  --per-position-stop 20 --min-balance 22 \
  --take-profit 10 --tp-cooldown 0 --ml --ml-warmup 150 --ml-anomaly-penalty 0.50 --ml-training-data-source dual
