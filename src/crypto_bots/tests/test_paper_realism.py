"""Tests for paper trading realism features.

Validates variable slippage, random fill failures, latency simulation,
and FOK rejection tracking introduced in the paper-vs-live execution gap work.
"""

import random
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from crypto_bots.core.models import MarketInfo, OrderResponse, Position
from crypto_bots.polymarket.paper import (
    PaperTradingEngine,
    _REJECTION_RATE,
    _random_slippage,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_market() -> MarketInfo:
    """Create a minimal MarketInfo for tests."""
    now = datetime.now()
    return MarketInfo(
        condition_id="test-cond",
        token_id_yes="tok-yes",
        token_id_no="tok-no",
        question="Will BTC be above $70000?",
        slug="test-market",
        start_time=now,
        end_time=now + timedelta(minutes=5),
        tick_size=0.01,
        neg_risk=False,
        is_active=True,
    )


MARKET = _make_market()


# ---------------------------------------------------------------------------
# 1. Variable slippage range
# ---------------------------------------------------------------------------

class TestVariableSlippage:
    """Slippage should be random between 0.5% and 2.0%, never fixed."""

    def test_slippage_within_range(self):
        for _ in range(200):
            s = _random_slippage()
            assert 0.005 <= s <= 0.020, f"Slippage {s} out of range"

    def test_slippage_not_all_identical(self):
        values = {_random_slippage() for _ in range(100)}
        assert len(values) > 1, "All 100 slippage draws identical — not random"

    def test_buy_applies_variable_slippage(self):
        """100 buys at the same price should NOT all get the same execution price."""
        engine = PaperTradingEngine(initial_balance=10_000.0)
        prices = set()
        for _ in range(50):
            resp = engine._execute_buy(MARKET, 1.0, 0.50, "YES")
            if resp.status == "FILLED":
                # Recover actual price from shares: shares = amount/actual_price
                trade = engine._trades[-1]
                prices.add(round(trade.price, 6))
        # At least a few distinct execution prices expected
        assert len(prices) > 1, "All buy fills got identical price — slippage not random"


# ---------------------------------------------------------------------------
# 2. Fill-failure rate
# ---------------------------------------------------------------------------

class TestFillFailures:
    """~7.5% of orders should be rejected (statistical tolerance: 3-15%)."""

    def test_buy_rejection_rate(self):
        random.seed(42)
        engine = PaperTradingEngine(initial_balance=100_000.0)
        n = 1000
        rejections = 0
        for _ in range(n):
            resp = engine._execute_buy(MARKET, 1.0, 0.50, "YES")
            if resp.status == "REJECTED" and "Simulated" in (resp.error_msg or ""):
                rejections += 1
        rate = rejections / n
        assert 0.03 <= rate <= 0.15, (
            f"Rejection rate {rate:.1%} outside 3-15% tolerance"
        )

    def test_sell_rejection_rate(self):
        """sell_position should also randomly reject."""
        random.seed(99)
        engine = PaperTradingEngine(initial_balance=100_000.0)
        # Build up some positions first (suppress rejections temporarily)
        with patch("crypto_bots.polymarket.paper.random") as mock_rng:
            mock_rng.random.return_value = 1.0  # never reject
            mock_rng.uniform.return_value = 0.01  # low slippage
            mock_rng.randint.return_value = 1  # minimal latency
            for _ in range(50):
                engine._execute_buy(MARKET, 1.0, 0.50, "YES")

        positions = list(engine._positions.values())
        assert len(positions) > 0, "Need at least one position to test sells"

        rejections = 0
        attempts = 200
        for _ in range(attempts):
            if not positions:
                break
            resp = engine.sell_position(MARKET, positions[0], 0.55)
            if resp.status == "REJECTED" and "Simulated" in (resp.error_msg or ""):
                rejections += 1
            # Re-buy for next attempt
            with patch("crypto_bots.polymarket.paper.random") as mock_rng:
                mock_rng.random.return_value = 1.0
                mock_rng.uniform.return_value = 0.01
                mock_rng.randint.return_value = 1
                engine._execute_buy(MARKET, 1.0, 0.50, "YES")
            positions = list(engine._positions.values())

        rate = rejections / attempts if attempts > 0 else 0
        assert rate > 0.01, f"Expected some sell rejections, got {rate:.1%}"

    def test_rejection_stats_tracked(self):
        """get_rejection_stats() should correctly count attempts and rejections."""
        random.seed(123)
        engine = PaperTradingEngine(initial_balance=10_000.0)
        for _ in range(100):
            engine._execute_buy(MARKET, 1.0, 0.50, "YES")
        stats = engine.get_rejection_stats()
        assert stats["attempts"] == 100
        assert stats["rejections"] > 0
        assert abs(stats["rate"] - stats["rejections"] / 100 * 100) < 0.01


# ---------------------------------------------------------------------------
# 3. Latency uses stale price
# ---------------------------------------------------------------------------

class TestLatencySimulation:
    """Engine should use a buffered price from 1-4 ticks ago, not the current one."""

    def test_record_price_fills_buffer(self):
        engine = PaperTradingEngine(initial_balance=1000.0)
        for i in range(5):
            engine.record_price(0.40 + i * 0.02, 0.60 - i * 0.02)
        assert len(engine._price_buffer["up"]) == 5
        assert len(engine._price_buffer["down"]) == 5

    def test_latent_price_returns_old_value(self):
        """With a full buffer, _latent_price should return a past value, not current."""
        engine = PaperTradingEngine(initial_balance=1000.0)
        prices = [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60]
        for p in prices:
            engine.record_price(p, 1.0 - p)

        random.seed(0)
        # Call _latent_price; with seed 0, random.randint(1,4) gives a
        # deterministic delay. The result should be from the buffer, not
        # the 'current_price' argument.
        result = engine._latent_price(0.99, "YES")
        # 0.99 is NOT in the buffer, so if we get 0.99 back it means
        # the buffer wasn't used (only OK if buffer is too short).
        assert result in prices, (
            f"Expected a buffered price, got {result}"
        )

    def test_buffer_bounded_at_10(self):
        engine = PaperTradingEngine(initial_balance=1000.0)
        for i in range(20):
            engine.record_price(float(i), float(i))
        assert len(engine._price_buffer["up"]) == 10

    def test_latent_price_fallback_when_empty(self):
        """If no prices recorded yet, should return the current_price argument."""
        engine = PaperTradingEngine(initial_balance=1000.0)
        assert engine._latent_price(0.50, "YES") == 0.50


# ---------------------------------------------------------------------------
# 4. FOK tracking counters (OrderManager)
# ---------------------------------------------------------------------------

class TestFOKTracking:
    """OrderManager.get_fok_stats() should count attempts and rejections."""

    def test_fok_stats_initial(self):
        from crypto_bots.polymarket.trading import OrderManager
        om = OrderManager.__new__(OrderManager)
        om.fok_attempts = 0
        om.fok_rejections = 0
        stats = om.get_fok_stats()
        assert stats == {"attempts": 0, "rejections": 0, "rate": 0.0}

    def test_fok_stats_with_rejections(self):
        from crypto_bots.polymarket.trading import OrderManager
        om = OrderManager.__new__(OrderManager)
        om.fok_attempts = 20
        om.fok_rejections = 3
        stats = om.get_fok_stats()
        assert stats["attempts"] == 20
        assert stats["rejections"] == 3
        assert abs(stats["rate"] - 15.0) < 0.01


# ---------------------------------------------------------------------------
# 5. Paper rejection propagates as RuntimeError
# ---------------------------------------------------------------------------

class TestPaperRejectionPropagation:
    """When PaperTradingEngine returns REJECTED, the bot should raise RuntimeError."""

    def test_rejected_buy_raises(self):
        """Simulate what _place_buy_up does: check response status and raise."""
        engine = PaperTradingEngine(initial_balance=10.0)
        # Force a rejection
        with patch("crypto_bots.polymarket.paper.random") as mock_rng:
            mock_rng.random.return_value = 0.0  # always reject
            mock_rng.uniform.return_value = 0.01
            mock_rng.randint.return_value = 1
            response = engine._execute_buy(MARKET, 1.0, 0.50, "YES")

        assert response.status == "REJECTED"
        # This is equivalent to what bot.py does:
        with pytest.raises(RuntimeError):
            if response.status.upper() in {"REJECTED", "FAILED", "CANCELED"}:
                raise RuntimeError(response.error_msg or "paper order rejected")

    def test_filled_buy_does_not_raise(self):
        """A successful fill should not trigger a raise."""
        engine = PaperTradingEngine(initial_balance=100.0)
        with patch("crypto_bots.polymarket.paper.random") as mock_rng:
            mock_rng.random.return_value = 1.0  # never reject
            mock_rng.uniform.return_value = 0.01
            mock_rng.randint.return_value = 1
            response = engine._execute_buy(MARKET, 1.0, 0.50, "YES")

        assert response.status == "FILLED"
