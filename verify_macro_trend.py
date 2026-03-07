
import unittest
from unittest.mock import MagicMock, patch
from crypto_bots.analysis.signals import SignalEngine
from crypto_bots.core.console import BotConsole
from crypto_bots.feeds.binance import BinanceFeed
from crypto_bots.analysis.trade_logger import TradeLogger
import os
import sqlite3

class TestMacroTrend(unittest.TestCase):
    def setUp(self):
        self.console = MagicMock(spec=BotConsole)
        self.engine = SignalEngine(self.console)

    def test_calculate_macro_score(self):
        # ±2% change maps to ±1.0
        self.assertEqual(self.engine._calculate_macro_score(2.0), 1.0)
        self.assertEqual(self.engine._calculate_macro_score(-2.0), -1.0)
        self.assertEqual(self.engine._calculate_macro_score(0.0), 0.0)
        self.assertEqual(self.engine._calculate_macro_score(1.0), 0.5)
        # Clamped at ±1.0
        self.assertEqual(self.engine._calculate_macro_score(5.0), 1.0)
        self.assertEqual(self.engine._calculate_macro_score(-5.0), -1.0)

    def test_evaluate_with_macro_trend(self):
        indicators = {"rsi_14": 50, "roc_5": 0}
        orderbook = {"imbalance": 0.5}
        market_odds = {"up_probability": 0.5}
        
        # Base case: no macro trend
        decision_base = self.engine.evaluate(
            indicators, orderbook, market_odds, macro_trend_weight=0.0
        )
        
        # Macro trend UP, weight 1.0 -> should add 0.1 to score
        decision_up = self.engine.evaluate(
            indicators, orderbook, market_odds, 
            macro_trend_change_pct=2.0, macro_trend_weight=1.0
        )
        
        # Extract scores from reasons
        import re
        def get_score(reason):
            m = re.search(r"Score ([+-]?\d+\.?\d*)", reason)
            return float(m.group(1)) if m else 0.0
            
        score_base = get_score(decision_base.reason)
        score_up = get_score(decision_up.reason)
        
        self.assertAlmostEqual(score_up - score_base, 0.1)
        self.assertIn("[Macro: +2.00% -> +0.10]", decision_up.reason)

    def test_logger_schema(self):
        logger = TradeLogger(bot_prefix="test", db_dir=".", paper_mode=True)
        # Force table creation
        logger._create_tables()
        
        conn = sqlite3.connect(logger.db_path)
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(test_macro_trends)")
        columns = [row[1] for row in cursor.fetchall()]
        
        expected = ["id", "timestamp", "window_size", "change_pct", "macro_score", "is_active", "adjustment"]
        for col in expected:
            self.assertIn(col, columns)
            
        logger.log_macro_trend(
            window_size="24h",
            change_pct=1.5,
            macro_score=0.75,
            is_active=True,
            adjustment=0.05
        )
        
        cursor.execute("SELECT * FROM test_macro_trends")
        row = cursor.fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row[2], "24h")
        self.assertEqual(row[3], 1.5)
        
        logger.close()
        if os.path.exists(logger.db_path):
            os.remove(logger.db_path)

if __name__ == "__main__":
    unittest.main()
