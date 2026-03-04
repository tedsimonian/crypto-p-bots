from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Dict, Any, Tuple
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from crypto_bots.analysis.market_logger import MarketDataLogger, MarketRecord
import logging

logger = logging.getLogger(__name__)

class MLSignalModel:
    """Lightweight ML model for prediction market direction.
    
    Uses rolling retraining on the most recent market history.
    """
    WARM_UP_THRESHOLD = 200  # Minimum markets before predictions are used
    
    def __init__(self, market_logger: MarketDataLogger, window_size: int = 500):
        self._logger = market_logger
        self._window_size = window_size
        self._model: Optional[LogisticRegression] = None
        self._scaler = StandardScaler()
        self._is_warm = False
        self._trained_count = 0
        self._last_training_time: Optional[datetime] = None
        
        # Anomaly detection state
        self._means: Optional[np.ndarray] = None
        self._stds: Optional[np.ndarray] = None
        self._avg_spread: float = 0.05
        self._avg_roc: float = 0.10
        self._is_anomaly: bool = False

    def _extract_features(self, record: MarketRecord) -> List[float]:
        """Convert a MarketRecord into a feature vector."""
        # 6 core features for the model
        return [
            record.imbalance,
            record.pressure_ratio,
            record.spread,
            record.rsi_14,
            record.roc_5,
            record.odds_edge_up - record.odds_edge_down
        ]

    def retrain(self) -> bool:
        """Retrain the model on the most recent N markets.
        
        Returns:
            True if training succeeded, False otherwise.
        """
        records = self._logger.get_recent(self._window_size)
        if len(records) < self.WARM_UP_THRESHOLD:
            logger.info(f"ML: Skipping retrain, only {len(records)} markets collected (need {self.WARM_UP_THRESHOLD})")
            return False

        try:
            X = np.array([self._extract_features(r) for r in records])
            y = np.array([r.outcome_label for r in records])

            # Ensure we have both classes represented
            if len(np.unique(y)) < 2:
                logger.warning("ML: Skipping retrain, only one outcome class found in data")
                return False

            # Normalize features
            X_scaled = self._scaler.fit_transform(X)

            # Fit a simple logistic regression
            # L2 penalty to prevent overfitting on small/noisy datasets
            model = LogisticRegression(C=1.0, penalty='l2', solver='liblinear')
            model.fit(X_scaled, y)

            self._model = model
            self._is_warm = True
            self._trained_count = len(records)
            self._last_training_time = datetime.now()
            
            # Store stats for anomaly detection
            self._means = np.mean(X, axis=0)
            self._stds = np.std(X, axis=0)
            self._avg_spread = float(self._means[2]) # Spread is 3rd feature
            self._avg_roc = float(np.mean(np.abs(X[:, 4]))) # ROC is 5th feature
            
            logger.info(f"ML: Successfully retrained on {len(records)} markets")
            return True
        except Exception as exc:
            logger.error(f"ML: Retraining failed: {exc}")
            return False

    def predict(self, features: Dict[str, float]) -> float:
        """Predict the probability of an 'Up' outcome.
        
        Args:
            features: Current market features (imbalance, pressure_ratio, etc.)
            
        Returns:
            Signal score in [-1.0, 1.0]. 
            > 0 = bullish bias, < 0 = bearish bias, 0.0 = no opinion/cold.
        """
        if not self._is_warm or self._model is None:
            return 0.0

        try:
            # Map features dict to vector
            # The order must match _extract_features
            feat_vec = np.array([[
                features.get("imbalance", 0.5),
                features.get("pressure_ratio", 1.0),
                features.get("spread", 0.0),
                features.get("rsi_14", 50.0),
                features.get("roc_5", 0.0),
                features.get("odds_edge_up", 0.0) - features.get("odds_edge_down", 0.0)
            ]])

            X_scaled = self._scaler.transform(feat_vec)
            
            # P3.1/P3.2: Anomaly Detection
            self._is_anomaly = False
            
            # 1. Z-score check (Feature Outliers)
            if self._means is not None and self._stds is not None:
                z_scores = np.abs((feat_vec[0] - self._means) / (self._stds + 1e-6))
                if np.any(z_scores > 3.0):
                    logger.warning(f"ML: Anomaly detected (Z-score > 3). Features: {features}")
                    self._is_anomaly = True
            
            # 2. Volatility/Spread check (Regime Outliers)
            curr_spread = features.get("spread", 0.0)
            curr_roc = abs(features.get("roc_5", 0.0))
            if curr_spread > self._avg_spread * 2.5:
                logger.warning(f"ML: Regime anomaly (Spread {curr_spread:.3f} > 2.5x avg {self._avg_spread:.3f})")
                self._is_anomaly = True
            if curr_roc > self._avg_roc * 3.0:
                logger.warning(f"ML: Regime anomaly (ROC {curr_roc:.3f} > 3x avg {self._avg_roc:.3f})")
                self._is_anomaly = True

            if self._is_anomaly:
                return 0.0 # Force neutral

            # Predict probability of the positive class (Up / 1)
            prob_up = float(self._model.predict_proba(X_scaled)[0, 1])
            
            # Re-scale from [0, 1] probability to [-1, 1] signal score
            return (prob_up - 0.5) * 2.0
        except Exception as exc:
            logger.warning(f"ML: Prediction failed: {exc}")
            return 0.0

    @property
    def is_warm(self) -> bool:
        return self._is_warm

    @property
    def trained_count(self) -> int:
        return self._trained_count

    @property
    def is_anomaly(self) -> bool:
        return self._is_anomaly
