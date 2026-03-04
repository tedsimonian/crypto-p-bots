# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased] - 2026-03-04

### Added
- **Machine Learning Layer (Phase 2 & 3)**:
    - New `MLSignalModel` using `scikit-learn` LogisticRegression for market direction prediction.
    - Automated rolling retraining on the most recent 500 markets between every market rotation.
    - Persistent market feature and outcome logging via `MarketDataLogger` (SQLite).
    - Anomaly detection system (Z-scores + Regime filtering) to suppress signals during unusual market conditions.
    - Configurable ML influence via `--ml-weight` and `--ml-window` CLI options.
- **Enhanced Signal Features (Phase 1)**:
    - Real-time WebSocket market odds integration for lower latency edge detection.
    - Orderbook `pressure_ratio` and spread-based signal discounting.
    - Bollinger Band %B and VWAP-distance components added to momentum signals.
    - Configurable `DECISION_THRESHOLD` (default 0.30) for higher-conviction entries.
    - Adaptive signal confirmation (bypass 2-tick debounce for high-edge signals).

### Changed
- Improved dashboard Analysis panel with real-time ML status, warm-up progress, and anomaly warnings.
- Updated `pyproject.toml` with `scikit-learn` dependency.
- Refactored `SignalEngine` to support weighted signal blending.

### Fixed
- Flooding of dashboard logs by removing high-frequency debug price logging in `bot.py`.
- Synchronized Polymarket token subscriptions to prevent stale price bleed between markets.
