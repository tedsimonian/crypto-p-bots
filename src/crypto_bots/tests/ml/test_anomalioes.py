import os
import sys
import numpy as np
from typing import Dict

# Add src to path for imports
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../")))

from crypto_bots.analysis.ml_model import MLSignalModel
from crypto_bots.core.config import Settings

def run_smoke_tests():
    print("🚀 Starting ML Anomaly Smoke Tests...")
    
    db_path = "trade_logs/trades_paper.db"
    if not os.path.exists(db_path):
        print(f"❌ Error: Database not found at {db_path}")
        return

    settings = Settings()
    # Ensure we use the granular thresholds from settings
    thresholds = settings.ml_anomaly_thresholds
    
    model = MLSignalModel(
        db_paths=[db_path],
        bot_prefix="btc5min",
        warmup_threshold=10, # Lower for testing
        thresholds=thresholds
    )

    print(f"--- Training on {db_path} ---")
    if not model.retrain():
        print("❌ Failed to train model (not enough data?)")
        return

    print(f"✅ Model trained on {model._trained_count} samples.")
    means = model._means
    stds = model._stds
    
    feature_names = ["imbalance", "pressure", "spread", "rsi", "roc", "odds_diff"]
    
    test_cases = [
        {
            "name": "1. BASELINE (Perfect Average)",
            "features": {
                "imbalance": means[0],
                "pressure_ratio": means[1],
                "spread": means[2],
                "rsi_14": means[3],
                "roc_5": means[4],
                "odds_diff": means[5]
            },
            "expect_anomaly": False
        },
        {
            "name": "2. THE 'GOOD' OUTLIER (Zero Spread, High Imb)",
            "features": {
                "imbalance": 0.85, # High buy-side
                "pressure_ratio": 5.0, # High bidding depth (within 15.0 gate)
                "spread": 0.0, # Perfect liquidity (Low Z-score, within -20.0 gate)
                "rsi_14": means[3],
                "roc_5": means[4],
                "odds_diff": means[5]
            },
            "expect_anomaly": False
        },
        {
            "name": "3. THE 'FLASH CRASH' (Low Imb, High Spread)",
            "features": {
                "imbalance": 0.01, # Pure selling
                "pressure_ratio": 0.1, # No bidding depth
                "spread": 15.0, # Massive gap (High Z-score)
                "rsi_14": 15.0, # Extreme oversold
                "roc_5": -2.0, # Violent drop
                "odds_diff": means[5]
            },
            "expect_anomaly": True
        }
    ]

    for tc in test_cases:
        print(f"\n--- {tc['name']} ---")
        score = model.predict(tc['features'])
        is_anomaly = model._is_anomaly
        
        # Calculate Z-scores manually for output visualization
        feat_vec = np.array([
            tc['features']["imbalance"],
            tc['features']["pressure_ratio"],
            tc['features']["spread"],
            tc['features']["rsi_14"],
            tc['features']["roc_5"],
            tc['features']["odds_diff"]
        ])
        z_scores = (feat_vec - means) / (stds + 1e-6)
        
        for i, name in enumerate(feature_names):
            low, high = thresholds.get(name, (-4.5, 4.5))
            status = "🚨" if (z_scores[i] < low or z_scores[i] > high) else "✅"
            print(f"  {status} {name:9}: Z={z_scores[i]:6.2f} (Limits: {low:5}, {high:5})")

        if is_anomaly == tc['expect_anomaly']:
            print(f"👉 RESULT: {'ANOMALY' if is_anomaly else 'CLEAN'} | MATCHED EXPECTATION: ✅")
        else:
            print(f"👉 RESULT: {'ANOMALY' if is_anomaly else 'CLEAN'} | MATCHED EXPECTATION: ❌ (FAILED)")

if __name__ == "__main__":
    run_smoke_tests()
