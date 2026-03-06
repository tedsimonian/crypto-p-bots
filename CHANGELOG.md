# Changelog — `feat/corpus` branch

All changes since branching from `main` (`a7b1459`).

---

## Uncommitted — Paper Trading Realism & Live Trade Logging
_2026-03-05_

### Realistic Paper Trading Simulation
Overhauled the `PaperTradingEngine` to close the gap between paper and live trading results.

**Files changed:** `paper.py`, `trading.py`, `bot.py`, `run.sh`, `paper_vs_live_execution_gap.md`

- **Variable slippage** — Replaced fixed 0.5% slippage with random 0.5–2.0% per trade (`paper.py`)
- **Random fill failures** — 7.5% rejection rate for buy/sell orders; rejected orders return `REJECTED` status and propagate as `RuntimeError` in the bot (`paper.py`, `bot.py`)
- **Latency simulation** — Price buffer delays paper engine prices by 1–4 ticks to simulate real-world execution lag (`paper.py`)
- **FOK rejection tracking** — Added `fok_attempts` / `fok_rejections` counters and `get_fok_stats()` to `OrderManager` for live mode rejection monitoring (`trading.py`)
- **Dashboard integration** — Rejection stats displayed on the TUI dashboard for both paper and live modes (`bot.py`)
- **Configuration tuning** — Updated `run.sh` with friction-compensated flags: `--min-edge 0.15`, `--per-position-stop 20`, `--tp-cooldown 30`, `--ml-training-data-source single`
- **Documentation** — Added "Recommended Configuration Tuning" section to `paper_vs_live_execution_gap.md`

### Live Trade Logging Fix
Fixed a bug where **no live trades were recorded** to the database. The `log_trade()` call only existed in `PaperTradingEngine` branches, leaving `trades_live.db` with 0 trade rows.

**Files changed:** `bot.py`

- Added `log_trade()` to all 8 `OrderManager` code paths:
  - `_place_buy_up` / `_place_buy_down` — BUY records
  - `_execute_trailing_stop_sell` — trailing_stop exits
  - `_check_per_position_stops` — stop_loss exits
  - `_execute_tp_sell` — take_profit exits
  - `_evaluate_hold_exits` — hold_exit exits
  - `_sell_exit_window_losers` — exit_window exits
  - Market resolution — market_resolution exits

### Tests
- **New:** `test_paper_realism.py` — 14 tests covering variable slippage, fill failures, latency simulation, FOK tracking, and rejection propagation

### New Files
- `run_live.sh` — Live trading launch script with confirmation prompt
- `src/crypto_bots/tests/test_paper_realism.py` — Realism test suite
- `trade_logs/historical/` — Archived pre-realism databases for comparison

---

## `85943f2` — Paper vs Live Execution Gap Doc
_2026-03-04_

- **New:** `docs/ideas/paper_vs_live_execution_gap.md` — Analysis of root causes for paper/live result divergence (guaranteed fills, underestimated slippage, latency, asymmetric exits, ML training bias) with proposed solutions

---

## `8753792` — Dual-Source ML Training
_2026-03-04_

**Files changed:** `ml_model.py`, `bot.py`, `dashboard.py`, `cli.py`, `config.py`, `run.sh`

- Added `--ml-training-data-source` CLI flag (`single` | `dual`) to control whether the ML model trains on paper-only or paper+live data
- Modified `MLModelTrainer` to load and merge data from both `trades_paper.db` and `trades_live.db` when `dual` is selected
- Dashboard now shows the active ML training data source
- Updated `run.sh` to default to `dual` mode

---

## `db9ad67` — Signal Reversal Idea Doc
_2026-03-04_

- **New:** `docs/ideas/signal_reversal.md` — Exploration of using signal reversal detection to improve exit timing

---

## `aa491f1` — ML Auto-Heal Feature
_2026-03-04_

**Files changed:** `ml_model.py`, `signals.py`, `bot.py`, `dashboard.py`, `strategy.py`

- Added auto-heal mechanism to the ML model: monitors recent prediction accuracy over a rolling window and automatically triggers retraining when performance degrades
- Integrated auto-heal status into the signal evaluation pipeline
- Dashboard displays auto-heal state (armed/triggered/cooldown)

---

## `f15b52b` — Documentation & ML Smoke Tests
_2026-03-04_

- **New:** `docs/ideas/dynamic_config_optimization.md` — Ideas for runtime parameter auto-tuning
- **New:** `docs/ml-model-explainer.md` — Detailed explanation of the ML anomaly detection model
- **New:** `docs/ml-smoke-tests.md` — Guide for running ML smoke tests
- **New:** `src/crypto_bots/tests/ml/test_anomalioes.py` — 5 smoke tests for ML anomaly detection (data loading, retraining, prediction verification)

---

## `73d3454` — README & ML Docs
_2026-03-04_

- Added ML model documentation link to `README.md`
- **New:** `docs/ml_model_explainer.md` (later moved in next commit)

---

## `7aa31ac` — Configurable ML Model
_2026-03-04_

**Files changed:** `ml_model.py`, `signals.py`, `bot.py`, `dashboard.py`, `strategy.py`, `cli.py`, `config.py`, `run.sh`, `README.md`

- **New:** `src/crypto_bots/analysis/ml_model.py` — ML anomaly detection model using Isolation Forest, trained on historical trade data to flag unusual market conditions
- Integrated ML predictions into `SignalEngine` with configurable `--ml-anomaly-penalty` weight
- Added CLI flags: `--ml`, `--ml-warmup`, `--ml-anomaly-penalty`
- Dashboard displays ML model status, prediction, and anomaly scores
- Updated `run.sh` with ML-enabled defaults
- Added ML section to `README.md`
