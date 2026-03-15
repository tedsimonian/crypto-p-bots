from __future__ import annotations

from datetime import datetime, timezone
import importlib
import logging
import random
import threading
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from crypto_bots.analysis.trade_logger import TradeLogger

from crypto_bots.core.console import BotConsole
from crypto_bots.core.exceptions import TradingError
from crypto_bots.core.models import (
    BalanceInfo,
    MarketInfo,
    OrderResponse,
    Position,
    Trade,
)
from crypto_bots.core.rate_limiter import (
    ORDER_LIMITER,
    DualWindowRateLimiter,
    RateLimiter,
)
from crypto_bots.core.utils import safe_float

logger = logging.getLogger(__name__)

BUY = "BUY"
SELL = "SELL"

_MAX_RETRY_ATTEMPTS = 5
_BASE_BACKOFF_S = 1.0
_MAX_BACKOFF_S = 30.0
_JITTER_FACTOR = 0.2

_RETRYABLE_STATUS_CODES = {425, 429, 500, 502, 503, 504}
_NON_RETRYABLE_STATUS_CODES = {400, 401, 403, 404}
_NON_RETRYABLE_ERROR_FRAGMENTS = frozenset(
    {
        "FOK_ORDER_NOT_FILLED",
        "INVALID_ORDER_MIN_TICK_SIZE",
        "INVALID_ORDER_DUPLICATED",
        "INVALID_POST_ONLY_ORDER",
        "not enough balance",
    }
)

_MIN_POSITION_SIZE = 0.01


def _backoff_with_jitter(attempt: int) -> float:
    delay = min(_BASE_BACKOFF_S * (2 ** (attempt - 1)), _MAX_BACKOFF_S)
    jitter = delay * _JITTER_FACTOR * (2 * random.random() - 1)
    return max(0.1, delay + jitter)


def _load_py_clob_symbols() -> tuple[Any, Any, Any, Any, Any, Any, Any, Any, Any]:
    client_module = importlib.import_module("py_clob_client.client")
    types_module = importlib.import_module("py_clob_client.clob_types")
    exceptions_module = importlib.import_module("py_clob_client.exceptions")
    return (
        getattr(client_module, "ClobClient"),
        getattr(types_module, "AssetType"),
        getattr(types_module, "BalanceAllowanceParams"),
        getattr(types_module, "MarketOrderArgs"),
        getattr(types_module, "OpenOrderParams"),
        getattr(types_module, "OrderArgs"),
        getattr(types_module, "OrderType"),
        getattr(types_module, "PartialCreateOrderOptions"),
        getattr(exceptions_module, "PolyApiException"),
    )


(
    ClobClient,
    AssetType,
    BalanceAllowanceParams,
    MarketOrderArgs,
    OpenOrderParams,
    OrderArgs,
    OrderType,
    PartialCreateOrderOptions,
    PolyApiException,
) = _load_py_clob_symbols()


def _tick_size_decimals(tick_size: float) -> int:
    """Return the number of decimal places for a given tick size."""
    s = f"{tick_size:.10f}".rstrip("0")
    if "." in s:
        return len(s.split(".")[1])
    return 0


class OrderManager:
    def __init__(
        self,
        client: Any,
        console: BotConsole,
        rate_limiter: RateLimiter | DualWindowRateLimiter,
        trade_logger: TradeLogger | None = None,
    ) -> None:
        self.client = client
        self.console = console
        self.rate_limiter = rate_limiter if rate_limiter is not None else ORDER_LIMITER
        self._trades: list[Trade] = []
        self._trade_logger = trade_logger

    def buy_up(
        self, market: MarketInfo, amount: float, *, decision_price: float | None = None
    ) -> OrderResponse:
        if amount <= 0:
            raise TradingError("Buy amount must be greater than zero.")

        token_id = market.token_id_yes
        price = self._calculate_market_price(token_id=token_id, side=BUY, amount=amount)

        response = self._post_fok_order(
            token_id=token_id,
            side=BUY,
            price=price,
            amount=amount,
            market=market,
            decision_price=decision_price,
        )
        size_est = amount / price if price > 0 else 0
        self._trades.append(
            Trade(
                order_id=response.order_id,
                market_slug=market.slug,
                side=BUY,
                direction="UP",
                size=size_est,
                price=price,
                total_cost=amount,
                fee=0.0,
                timestamp=datetime.now(tz=timezone.utc),
                is_paper=False,
                decision_price=decision_price or 0.0,
            )
        )
        self.console.trade_buy(
            f"Bought ~{size_est:.2f} YES shares betting Bitcoin goes UP at ${price:.4f} each."
        )
        return response

    def buy_down(
        self, market: MarketInfo, amount: float, *, decision_price: float | None = None
    ) -> OrderResponse:
        if amount <= 0:
            raise TradingError("Buy amount must be greater than zero.")

        token_id = market.token_id_no
        price = self._calculate_market_price(token_id=token_id, side=BUY, amount=amount)

        response = self._post_fok_order(
            token_id=token_id,
            side=BUY,
            price=price,
            amount=amount,
            market=market,
            decision_price=decision_price,
        )
        size_est = amount / price if price > 0 else 0
        self._trades.append(
            Trade(
                order_id=response.order_id,
                market_slug=market.slug,
                side=BUY,
                direction="DOWN",
                size=size_est,
                price=price,
                total_cost=amount,
                fee=0.0,
                timestamp=datetime.now(tz=timezone.utc),
                is_paper=False,
                decision_price=decision_price or 0.0,
            )
        )
        self.console.trade_buy(
            f"Bought ~{size_est:.2f} NO shares betting Bitcoin goes DOWN at ${price:.4f} each."
        )
        return response

    def sell_position(
        self, position: Position, *, decision_price: float | None = None
    ) -> OrderResponse:
        if position.size <= 0:
            raise TradingError("Position size must be greater than zero.")

        dp = decision_price or position.current_price
        price = self._calculate_market_price(
            token_id=position.token_id,
            side=SELL,
            amount=position.size,
        )

        market_info = MarketInfo(
            condition_id=position.market_slug,
            token_id_yes=position.token_id,
            token_id_no=position.token_id,
            question=position.market_slug,
            slug=position.market_slug,
            start_time=datetime.now(timezone.utc),
            end_time=datetime.now(timezone.utc),
            tick_size=0.01,
            neg_risk=False,
            is_active=True,
        )

        response = self._post_fok_order(
            token_id=position.token_id,
            side=SELL,
            price=price,
            amount=position.size,
            market=market_info,
            order_type=OrderType.FAK,
        )
        cost_basis = position.size * position.entry_price
        self._trades.append(
            Trade(
                order_id=response.order_id,
                market_slug=position.market_slug,
                side=SELL,
                direction=position.direction or "UNKNOWN",
                size=position.size,
                price=price,
                total_cost=cost_basis,
                fee=0.0,
                timestamp=datetime.now(tz=timezone.utc),
                is_paper=False,
                decision_price=dp,
            )
        )
        self.console.trade_sell(
            f"Sold {position.size:.4f} shares from {position.market_slug} at ${price:.4f} each."
        )
        return response

    def sell_partial(
        self,
        position: Position,
        shares_to_sell: float,
        *,
        decision_price: float | None = None,
    ) -> OrderResponse:
        """Sell *shares_to_sell* shares of a position (partial exit).

        If *shares_to_sell* >= position.size, delegates to sell_position().
        Otherwise sells only the requested quantity.
        """
        if shares_to_sell >= position.size:
            return self.sell_position(position, decision_price=decision_price)

        if shares_to_sell <= 0:
            raise TradingError("Shares to sell must be greater than zero.")

        dp = decision_price or position.current_price
        price = self._calculate_market_price(
            token_id=position.token_id,
            side=SELL,
            amount=shares_to_sell,
        )

        market_info = MarketInfo(
            condition_id=position.market_slug,
            token_id_yes=position.token_id,
            token_id_no=position.token_id,
            question=position.market_slug,
            slug=position.market_slug,
            start_time=datetime.now(timezone.utc),
            end_time=datetime.now(timezone.utc),
            tick_size=0.01,
            neg_risk=False,
            is_active=True,
        )

        response = self._post_fok_order(
            token_id=position.token_id,
            side=SELL,
            price=price,
            amount=shares_to_sell,
            market=market_info,
            order_type=OrderType.FAK,
        )
        cost_basis = shares_to_sell * position.entry_price
        self._trades.append(
            Trade(
                order_id=response.order_id,
                market_slug=position.market_slug,
                side=SELL,
                direction=position.direction or "UNKNOWN",
                size=shares_to_sell,
                price=price,
                total_cost=cost_basis,
                fee=0.0,
                timestamp=datetime.now(tz=timezone.utc),
                is_paper=False,
                decision_price=dp,
            )
        )
        self.console.trade_sell(
            f"Sold {shares_to_sell:.4f}/{position.size:.4f} shares from "
            f"{position.market_slug} at ${price:.4f} each."
        )
        return response

    def get_trade_history(self) -> list[Trade]:
        """Return all live trades executed so far."""
        return list(self._trades)

    def cancel_all_orders(self) -> None:
        self._wait_for_rate_limit()
        try:
            self.client.cancel_all()
        except PolyApiException as exc:
            raise self._translate_api_error(exc, "cancel all open orders") from exc

    def cancel_market_orders(self, market: MarketInfo) -> None:
        self._wait_for_rate_limit()
        try:
            self.client.cancel_market_orders(market=market.condition_id)
        except PolyApiException as exc:
            raise self._translate_api_error(
                exc, "cancel orders for this market"
            ) from exc

    def get_open_orders(self) -> list[OrderResponse]:
        self._wait_for_rate_limit()
        try:
            raw_orders = self.client.get_orders(OpenOrderParams())
            return [self._to_order_response(order) for order in raw_orders]
        except PolyApiException as exc:
            raise self._translate_api_error(exc, "load open orders") from exc

    def get_balance(self) -> BalanceInfo:
        self._wait_for_rate_limit()
        try:
            raw_balance = self.client.get_balance_allowance(
                BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
            )
        except PolyApiException as exc:
            raise self._translate_api_error(
                exc, "check your available balance"
            ) from exc

        # The CLOB API returns USDC in atomic units (6 decimals).
        # e.g. "19750000" = $19.75.  Divide by 1e6.
        _USDC_DECIMALS = 1e6
        return BalanceInfo(
            usdc_balance=safe_float(raw_balance.get("balance")) / _USDC_DECIMALS,
            usdc_allowance=safe_float(raw_balance.get("allowance")) / _USDC_DECIMALS,
        )

    def get_positions(self, market: MarketInfo) -> list[Position]:
        positions: list[Position] = []
        token_to_direction = {
            market.token_id_yes: "UP",
            market.token_id_no: "DOWN",
        }

        for token_id in token_to_direction:
            self._wait_for_rate_limit()
            try:
                raw_balance = self.client.get_balance_allowance(
                    BalanceAllowanceParams(
                        asset_type=AssetType.CONDITIONAL,
                        token_id=token_id,
                    )
                )
            except PolyApiException as exc:
                raise self._translate_api_error(
                    exc, "check your open positions"
                ) from exc

            # Conditional token balance is also in atomic units.
            size = safe_float(raw_balance.get("balance")) / 1e6
            if size < _MIN_POSITION_SIZE:
                continue  # dust remainder — too small to sell

            current_price = safe_float(
                self.client.get_price(token_id, SELL).get("price", 0.0)
            )
            # Look up actual entry price from recorded trades.
            direction = token_to_direction[token_id]
            avg_entry = self._avg_entry_price(market.slug, direction)
            entry_price = avg_entry if avg_entry is not None else current_price
            unrealized_pnl = (current_price - entry_price) * size

            positions.append(
                Position(
                    token_id=token_id,
                    market_slug=market.slug,
                    side="BUY",
                    size=size,
                    entry_price=entry_price,
                    current_price=current_price,
                    unrealized_pnl=unrealized_pnl,
                    direction=direction,
                )
            )

        return positions

    def _avg_entry_price(self, market_slug: str, direction: str) -> float | None:
        """Compute weighted average entry price from recorded buy trades."""
        buys = [
            t
            for t in self._trades
            if t.market_slug == market_slug
            and t.direction == direction
            and t.side == BUY
        ]
        if not buys:
            return None
        total_cost = sum(t.total_cost for t in buys)
        total_size = sum(t.size for t in buys)
        if total_size <= 0:
            return None
        return total_cost / total_size

    def _wait_for_rate_limit(self) -> None:
        wait_if_needed = getattr(self.rate_limiter, "wait_if_needed", None)
        if callable(wait_if_needed):
            wait_if_needed()
            return

        wait = getattr(self.rate_limiter, "wait", None)
        if callable(wait):
            wait()
            return

        ORDER_LIMITER.wait_if_needed()

    def _calculate_market_price(self, token_id: str, side: str, amount: float) -> float:
        self._wait_for_rate_limit()
        try:
            price = self.client.calculate_market_price(
                token_id, side, amount, OrderType.FOK
            )
        except PolyApiException as exc:
            raise self._translate_api_error(
                exc, "calculate a fair execution price"
            ) from exc
        except Exception as exc:
            raise TradingError(
                f"I could not calculate a safe price for this order: {exc}"
            ) from exc

        if price <= 0:
            raise TradingError("The exchange returned an invalid order price.")
        return float(price)

    def _post_fok_order(
        self,
        token_id: str,
        side: str,
        price: float,
        amount: float,
        market: MarketInfo,
        decision_price: float | None = None,
        order_type: Any | None = None,
    ) -> OrderResponse:
        self._wait_for_rate_limit()

        tick_decimals = _tick_size_decimals(market.tick_size)
        rounded_price = round(price, tick_decimals)
        rounded_amount = round(amount, 2) if side == BUY else round(amount, 4)

        if rounded_amount <= 0:
            raise TradingError("Order amount too small after rounding.")

        effective_order_type = order_type if order_type is not None else OrderType.FOK
        market_order_args = MarketOrderArgs(
            token_id=token_id,
            amount=rounded_amount,
            side=side,
            order_type=effective_order_type,
            price=rounded_price,
        )
        signed_order = self.client.create_market_order(
            market_order_args,
            options=PartialCreateOrderOptions(
                tick_size=str(market.tick_size),
                neg_risk=market.neg_risk,
            ),
        )

        last_exc: Exception | None = None
        for attempt in range(1, _MAX_RETRY_ATTEMPTS + 1):
            self._wait_for_rate_limit()
            start_time = time.monotonic()
            try:
                raw_response = self.client.post_order(
                    signed_order, effective_order_type
                )
                latency_ms = int((time.monotonic() - start_time) * 1000)

                error_msg = ""
                if isinstance(raw_response, dict):
                    error_msg = (
                        raw_response.get("errorMsg", "")
                        or raw_response.get("error_msg", "")
                        or ""
                    )

                if error_msg and self._is_non_retryable_error_msg(error_msg):
                    self._log_execution(
                        decision_price=decision_price,
                        fill_price=0.0,
                        latency_ms=latency_ms,
                        status="REJECTED",
                        attempt_number=attempt,
                        error_message=error_msg,
                    )
                    raise TradingError(f"Order rejected: {error_msg}")

                result = self._to_order_response(raw_response)
                self._log_execution(
                    decision_price=decision_price,
                    fill_price=rounded_price,
                    latency_ms=latency_ms,
                    status=result.status or "FILLED",
                    attempt_number=attempt,
                    error_message=result.error_msg,
                )
                return result

            except PolyApiException as exc:
                latency_ms = int((time.monotonic() - start_time) * 1000)
                last_exc = exc
                result = self._handle_order_api_error(
                    exc,
                    token_id,
                    side,
                    rounded_amount,
                    rounded_price,
                    decision_price,
                    latency_ms,
                    attempt,
                )
                if result is not None:
                    return result

        self._log_execution(
            decision_price=decision_price,
            fill_price=0.0,
            latency_ms=0,
            status="FAILED",
            attempt_number=_MAX_RETRY_ATTEMPTS,
            error_message=f"Exhausted {_MAX_RETRY_ATTEMPTS} attempts",
        )
        if last_exc is not None:
            raise self._translate_api_error(
                last_exc, "place your order after multiple retries"
            ) from last_exc
        raise TradingError(f"Order failed after {_MAX_RETRY_ATTEMPTS} attempts")

    def _handle_order_api_error(
        self,
        exc: Exception,
        token_id: str,
        side: str,
        rounded_amount: float,
        rounded_price: float,
        decision_price: float | None,
        latency_ms: int,
        attempt: int,
    ) -> OrderResponse | None:
        status_code = getattr(exc, "status_code", None)
        error_msg_str = str(getattr(exc, "error_msg", "")) or str(exc)

        if status_code is None:
            self._log_execution(
                decision_price=decision_price,
                fill_price=0.0,
                latency_ms=latency_ms,
                status="TIMEOUT",
                attempt_number=attempt,
                error_message=error_msg_str,
            )
            size_est = rounded_amount / rounded_price if side == BUY else rounded_amount
            duplicate = self._find_matching_open_order(
                token_id, side, size_est, rounded_price
            )
            if duplicate is not None:
                return self._to_order_response(
                    duplicate,
                    fallback_status="PENDING",
                    fallback_error="The exchange accepted your order before the timeout.",
                )
        elif (
            status_code in _NON_RETRYABLE_STATUS_CODES
            or self._is_non_retryable_error_msg(error_msg_str)
        ):
            self._log_execution(
                decision_price=decision_price,
                fill_price=0.0,
                latency_ms=latency_ms,
                status="REJECTED",
                attempt_number=attempt,
                error_message=error_msg_str,
            )
            raise self._translate_api_error(exc, "place your order") from exc
        else:
            self._log_execution(
                decision_price=decision_price,
                fill_price=0.0,
                latency_ms=latency_ms,
                status=f"RETRY_{status_code or 'UNKNOWN'}",
                attempt_number=attempt,
                error_message=error_msg_str,
            )

        if attempt < _MAX_RETRY_ATTEMPTS:
            delay = _backoff_with_jitter(attempt)
            logger.warning(
                "Order attempt %d/%d failed (status=%s), retrying in %.1fs",
                attempt,
                _MAX_RETRY_ATTEMPTS,
                status_code,
                delay,
            )
            time.sleep(delay)
        return None

    @staticmethod
    def _is_non_retryable_error_msg(msg: str) -> bool:
        msg_upper = msg.upper()
        return any(frag in msg_upper for frag in _NON_RETRYABLE_ERROR_FRAGMENTS)

    def _log_execution(
        self,
        *,
        decision_price: float | None,
        fill_price: float | None,
        latency_ms: int,
        status: str,
        attempt_number: int,
        error_message: str | None,
    ) -> None:
        """Fire-and-forget execution event logging."""
        if self._trade_logger is None:
            return
        try:
            self._trade_logger.log_execution_event(
                trade_id=len(self._trades) + 1,
                decision_price=decision_price,
                fill_price=fill_price if fill_price is not None else 0.0,
                latency_ms=latency_ms,
                status=status,
                attempt_number=attempt_number,
                error_message=error_message,
            )
        except Exception:
            logger.debug("Trade logger failed for execution event", exc_info=True)

    def _find_matching_open_order(
        self,
        token_id: str,
        side: str,
        size: float,
        price: float,
    ) -> dict[str, Any] | None:
        self._wait_for_rate_limit()
        try:
            open_orders = self.client.get_orders(OpenOrderParams(asset_id=token_id))
        except PolyApiException:
            return None

        for order in open_orders:
            order_side = str(order.get("side", "")).upper()
            if order_side != side:
                continue

            order_size = safe_float(
                order.get("size", order.get("original_size", order.get("initial_size")))
            )
            order_price = safe_float(order.get("price"))

            if abs(order_size - size) <= 1e-6 and abs(order_price - price) <= 1e-6:
                return order

        return None

    def _to_order_response(
        self,
        raw_order: dict[str, Any],
        fallback_status: str = "UNKNOWN",
        fallback_error: str | None = None,
    ) -> OrderResponse:
        order_id = str(
            raw_order.get("id")
            or raw_order.get("orderID")
            or raw_order.get("order_id")
            or ""
        )
        status = str(raw_order.get("status") or fallback_status)
        error_msg = (
            raw_order.get("error") or raw_order.get("error_msg") or fallback_error
        )
        return OrderResponse(order_id=order_id, status=status, error_msg=error_msg)

    def _translate_api_error(self, exc: Exception, action: str) -> TradingError:
        status = getattr(exc, "status_code", None)
        details = getattr(exc, "error_msg", None)
        detail_text = ""

        if isinstance(details, dict):
            detail_text = str(
                details.get("error")
                or details.get("message")
                or details.get("detail")
                or details
            )
        elif details:
            detail_text = str(details)

        if status == 401:
            return TradingError(
                "Your trading session expired. Please reconnect your wallet."
            )
        if status == 403:
            return TradingError(
                "This account is not allowed to place that trade right now."
            )
        if status == 429:
            return TradingError(
                "Too many requests hit the exchange. Please slow down briefly."
            )
        if status == 400 and "balance" in detail_text.lower():
            return TradingError("You do not have enough balance to place this trade.")
        if status is None:
            return TradingError(
                "The exchange timed out before confirming the request. "
                "We checked for duplicates before retrying to avoid double fills."
            )

        if detail_text:
            return TradingError(f"I could not {action}: {detail_text}")
        return TradingError(f"I could not {action}. Please try again in a few seconds.")


class HeartbeatManager:
    def __init__(self, client: Any, interval: float = 5.0) -> None:
        self.client = client
        self.interval = interval
        self.heartbeat_id: str | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=max(self.interval, 0.1) * 2)
        self._thread = None

    def _heartbeat_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                heartbeat_response = self.client.post_heartbeat(self.heartbeat_id)
                if isinstance(heartbeat_response, dict):
                    self.heartbeat_id = (
                        heartbeat_response.get("heartbeat_id")
                        or heartbeat_response.get("id")
                        or self.heartbeat_id
                    )
            except PolyApiException:
                logger.debug("Heartbeat request failed", exc_info=True)

            if self._stop_event.wait(self.interval):
                break
