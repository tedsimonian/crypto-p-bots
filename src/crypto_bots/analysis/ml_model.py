import sqlite3
import time
from datetime import datetime
from typing import List, Optional, Dict, Any, Tuple
import numpy as np
from pathlib import Path
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
import logging

logger = logging.getLogger(__name__)

class MLSignalModel:
    """ML model for prediction market direction using TradeLogger data.
    
    Uses rolling retraining on the most recent market history extracted
    from the existing TradeLogger SQLite database.
    """
    def __init__(self, db_path: str, bot_prefix: str = "btc5min", window_size: int = 500, warmup_threshold: int = 50, thresholds: Optional[Dict[str, Tuple[float, float]]] = None):
        self.db_path = db_path
        self._prefix = bot_prefix
        self._window_size = window_size
        self._warmup_threshold = warmup_threshold
        # Per-feature Z-score limits: (low_limit, high_limit)
        self._thresholds = thresholds or {
            "imbalance": (-6.0, 6.0),
            "pressure": (-5.0, 15.0),
            "spread": (-20.0, 5.0),
            "rsi": (-5.0, 5.0),
            "roc": (-5.0, 5.0),
            "odds_diff": (-5.0, 5.0),
        }
        self._model: Optional[LogisticRegression] = None
        self._scaler = StandardScaler()
        self._is_warm = False
        self._trained_count = 0
        self._sample_count = 0
        
        # Anomaly/Benchmarking state
        self._means: Optional[np.ndarray] = None
        self._stds: Optional[np.ndarray] = None
        self._is_anomaly: bool = False
        self._last_train_duration: float = 0.0
        self._last_predict_latency: float = 0.0

    def _t(self, name: str) -> str:
        return f"{self._prefix}_{name}"

    def retrain(self) -> bool:
        """Fetch historical mid-market ticks and resolution outcomes to retrain."""
        start_time = time.perf_counter()
        if not Path(self.db_path).exists():
            return False

        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                # Select one "stable" mid-market tick (~150s remaining) for each resolved market
                # This ensures we train on data that reflects the "typical" state used for prediction.
                cursor = conn.execute(f"""
                    SELECT t.*, m.outcome_val FROM (
                        SELECT *, ROW_NUMBER() OVER (PARTITION BY market_id ORDER BY ABS(seconds_remaining - 150)) as rn
                        FROM {self._t("ticks")}
                    ) t
                    JOIN (
                        SELECT id, CASE WHEN outcome = 'Up' THEN 1 ELSE 0 END as outcome_val
                        FROM {self._t("markets")}
                        WHERE outcome IS NOT NULL
                    ) m ON t.market_id = m.id
                    WHERE t.rn = 1
                    ORDER BY t.timestamp DESC
                    LIMIT ?
                """, (self._window_size,))
                rows = cursor.fetchall()

            self._sample_count = len(rows)
            if len(rows) < self._warmup_threshold:
                return False

            X = np.array([[
                r["ob_imbalance"], r["pressure_ratio"], r["ob_spread"],
                r["btc_rsi"], r["btc_roc"], r["up_price"] - 0.5
            ] for r in rows])
            y = np.array([r["outcome_val"] for r in rows])

            if len(np.unique(y)) < 2:
                return False

            X_scaled = self._scaler.fit_transform(X)
            model = LogisticRegression(C=1.0, penalty='l2', solver='liblinear')
            model.fit(X_scaled, y)

            self._model = model
            self._is_warm = True
            self._trained_count = len(rows)
            self._means = np.mean(X, axis=0)
            
            # Use feature-specific floors for std dev to prevent hyper-sensitivity
            # [imb, pressure, spread, rsi, roc, odds_diff]
            raw_stds = np.std(X, axis=0)
            floors = np.array([0.10, 0.50, 0.10, 5.0, 0.05, 0.10])
            self._stds = np.maximum(raw_stds, floors)
            
            self._last_train_duration = time.perf_counter() - start_time
            logger.info(f"ML: Retrained on {len(rows)} markets in {self._last_train_duration:.3f}s")
            return True
        except Exception as exc:
            logger.error(f"ML: Retrain failed: {exc}")
            return False

    def predict(self, features: Dict[str, float]) -> float:
        """Signal score in [-1.0, 1.0]."""
        start_time = time.perf_counter()
        if not self._is_warm or self._model is None:
            return 0.0

        try:
            feat_vec = np.array([[
                features.get("imbalance", 0.5),
                features.get("pressure_ratio", 1.0),
                features.get("spread", 0.0),
                features.get("rsi_14", 50.0),
                features.get("roc_5", 0.0),
                features.get("odds_diff", 0.0)
            ]])

            # Anomaly Check
            self._is_anomaly = False
            if self._means is not None and self._stds is not None:
                z_scores = (feat_vec[0] - self._means) / (self._stds + 1e-6)
                feature_names = ["imbalance", "pressure", "spread", "rsi", "roc", "odds_diff"]
                
                for i, name in enumerate(feature_names):
                    low, high = self._thresholds.get(name, (-4.5, 4.5))
                    if z_scores[i] < low or z_scores[i] > high:
                        self._is_anomaly = True
                        logger.warning(
                            f"ML Anomaly! {name} Z-score={z_scores[i]:.2f} "
                            f"(val={feat_vec[0][i]:.3f}, mean={self._means[i]:.3f}, std={self._stds[i]:.3f}) "
                            f"Limits: ({low}, {high})"
                        )
                        return 0.0

            X_scaled = self._scaler.transform(feat_vec)
            prob_up = float(self._model.predict_proba(X_scaled)[0, 1])
            
            self._last_predict_latency = time.perf_counter() - start_time
            return (prob_up - 0.5) * 2.0
        except Exception:
            return 0.0

    def benchmark(self) -> Dict[str, Any]:
        """Return performance stats."""
        return {
            "train_duration_ms": self._last_train_duration * 1000,
            "predict_latency_ms": self._last_predict_latency * 1000,
            "trained_count": self._trained_count,
            "sample_count": self._sample_count,
            "warmup_threshold": self._warmup_threshold,
            "is_warm": self._is_warm
        }

    @property
    def is_warm(self) -> bool:
        return self._is_warm

    @property
    def is_anomaly(self) -> bool:
        return self._is_anomaly
