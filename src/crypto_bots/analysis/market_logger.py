from dataclasses import dataclass, asdict
from datetime import datetime
import sqlite3
import json
from pathlib import Path
from typing import List, Optional

@dataclass
class MarketRecord:
    market_slug: str
    timestamp: datetime
    # Features (captured at trade time or mid-market)
    imbalance: float
    pressure_ratio: float
    spread: float
    rsi_14: float
    roc_5: float
    odds_edge_up: float
    odds_edge_down: float
    btc_price: float
    beat_price: float
    # Outcome (filled later)
    outcome: Optional[str] = None        # "Up" or "Down"
    outcome_label: Optional[int] = None  # 1 = Up, 0 = Down

class MarketDataLogger:
    def __init__(self, db_path: str = "market_history.db"):
        self.db_path = Path(db_path)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS market_history (
                    market_slug TEXT PRIMARY KEY,
                    timestamp TEXT,
                    imbalance REAL,
                    pressure_ratio REAL,
                    spread REAL,
                    rsi_14 REAL,
                    roc_5 REAL,
                    odds_edge_up REAL,
                    odds_edge_down REAL,
                    btc_price REAL,
                    beat_price REAL,
                    outcome TEXT,
                    outcome_label INTEGER
                )
            """)
            conn.commit()

    def log_market_features(self, record: MarketRecord):
        """Log features for a market. Overwrites if slug exists."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO market_history (
                    market_slug, timestamp, imbalance, pressure_ratio, spread,
                    rsi_14, roc_5, odds_edge_up, odds_edge_down, btc_price, beat_price
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                record.market_slug,
                record.timestamp.isoformat(),
                record.imbalance,
                record.pressure_ratio,
                record.spread,
                record.rsi_14,
                record.roc_5,
                record.odds_edge_up,
                record.odds_edge_down,
                record.btc_price,
                record.beat_price
            ))
            conn.commit()

    def update_outcome(self, market_slug: str, outcome: str, outcome_label: int):
        """Update the outcome for a previously logged market."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                UPDATE market_history 
                SET outcome = ?, outcome_label = ?
                WHERE market_slug = ?
            """, (outcome, outcome_label, market_slug))
            conn.commit()

    def get_recent(self, n: int = 500) -> List[MarketRecord]:
        """Get the most recent N resolved markets."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("""
                SELECT * FROM market_history 
                WHERE outcome IS NOT NULL 
                ORDER BY timestamp DESC 
                LIMIT ?
            """, (n,))
            rows = cursor.fetchall()
            
            records = []
            for row in rows:
                records.append(MarketRecord(
                    market_slug=row["market_slug"],
                    timestamp=datetime.fromisoformat(row["timestamp"]),
                    imbalance=row["imbalance"],
                    pressure_ratio=row["pressure_ratio"],
                    spread=row["spread"],
                    rsi_14=row["rsi_14"],
                    roc_5=row["roc_5"],
                    odds_edge_up=row["odds_edge_up"],
                    odds_edge_down=row["odds_edge_down"],
                    btc_price=row["btc_price"],
                    beat_price=row["beat_price"],
                    outcome=row["outcome"],
                    outcome_label=row["outcome_label"]
                ))
            return records

    def count_resolved(self) -> int:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("SELECT COUNT(*) FROM market_history WHERE outcome IS NOT NULL")
            return cursor.fetchone()[0]
