"""Market discovery for Polymarket BTC 5-minute up/down prediction markets.

Uses slug-based direct lookup instead of title filtering. BTC 5-min markets
follow a predictable slug pattern: btc-updown-5m-{unix_timestamp} where
timestamps are aligned to 300-second (5-minute) boundaries.
"""

import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

import requests

from crypto_bots.core.config import Settings
from crypto_bots.core.console import BotConsole
from crypto_bots.core.models import MarketInfo
from crypto_bots.core.rate_limiter import GAMMA_LIMITER
from crypto_bots.core.constants import BTC_5MIN_SLUG_PREFIX

logger = logging.getLogger(__name__)

_CACHE_TTL_SECONDS = 30
_WINDOW_SECONDS = 300


class MarketDiscovery:
    """Discovers active BTC 5-minute up/down prediction markets.

    Markets follow a predictable slug pattern (btc-updown-5m-{timestamp})
    so we calculate the current and next window timestamps and query the
    Gamma API directly by slug — no title filtering needed.
    """

    def __init__(self, settings: Settings, console: BotConsole) -> None:
        self._gamma_host = settings.gamma_host.rstrip("/")
        self._poll_interval = settings.poll_interval
        self._console = console
        self._cached_markets: list[MarketInfo] = []
        self._cache_timestamp: float = 0.0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def find_active_btc_5min_markets(self) -> list[MarketInfo]:
        """Find active BTC 5-min markets by calculating slug from timestamp."""
        if (
            self._cache_timestamp > 0
            and (time.time() - self._cache_timestamp) < _CACHE_TTL_SECONDS
        ):
            return list(self._cached_markets)

        now_ts = int(time.time())
        current_window = now_ts - (now_ts % _WINDOW_SECONDS)
        next_window = current_window + _WINDOW_SECONDS

        markets: list[MarketInfo] = []
        for window_ts in [current_window, next_window]:
            slug = f"{BTC_5MIN_SLUG_PREFIX}{window_ts}"
            market = self._fetch_market_by_slug(slug)
            if market is not None:
                markets.append(market)

        markets.sort(key=lambda m: m.start_time)
        self._cached_markets = markets
        self._cache_timestamp = time.time()
        return list(markets)

    def find_current_market(self) -> Optional[MarketInfo]:
        """Return the market whose trading window is currently open."""
        now = datetime.now(timezone.utc)
        for market in self.find_active_btc_5min_markets():
            if market.start_time <= now <= market.end_time and market.is_active:
                return market
        return None

    def find_next_market(self) -> Optional[MarketInfo]:
        """Return the next upcoming market that hasn't started yet."""
        now = datetime.now(timezone.utc)
        for market in self.find_active_btc_5min_markets():
            if market.start_time > now and market.is_active:
                return market
        return None

    def get_market_details(self, condition_id: str) -> MarketInfo:
        """Fetch full market info for a single condition from the Gamma API."""
        GAMMA_LIMITER.wait_if_needed()
        url = f"{self._gamma_host}/markets"
        params = {"conditionId": condition_id}

        try:
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
        except requests.RequestException as exc:
            msg = f"Could not fetch market details: {exc}"
            self._console.error(msg)
            raise LookupError(msg) from exc

        data = resp.json()
        if isinstance(data, list):
            matches = [m for m in data if m.get("conditionId") == condition_id]
            if not matches:
                raise LookupError(f"Market {condition_id} not found")
            raw_market = matches[0]
        elif isinstance(data, dict):
            raw_market = data
        else:
            raise LookupError(f"Unexpected response for {condition_id}")

        market_info = self._parse_market(raw_market)
        if market_info is None:
            raise LookupError(f"Could not parse market {condition_id}")
        return market_info

    def wait_for_next_market(
        self, should_continue: Optional[Callable[[], bool]] = None
    ) -> Optional[MarketInfo]:
        """Poll until a new tradable market becomes available."""
        self._console.info("Looking for the next 5-minute Bitcoin market...")

        while should_continue is None or should_continue():
            self._cache_timestamp = 0.0

            market = self.find_current_market()
            if market is not None:
                self._console.success(f"Found market: {_format_market_label(market)}")
                return market

            market = self.find_next_market()
            if market is not None:
                self._console.success(f"Found market: {_format_market_label(market)}")
                return market

            logger.debug(
                "No BTC 5-min market found, retrying in %.0fs", self._poll_interval
            )
            time.sleep(self._poll_interval)

        return None

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _fetch_market_by_slug(self, slug: str) -> Optional[MarketInfo]:
        """Query Gamma API for a specific market by slug."""
        GAMMA_LIMITER.wait_if_needed()
        url = f"{self._gamma_host}/events"
        params = {"slug": slug}

        try:
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
        except requests.ConnectionError:
            self._console.error(
                "Cannot reach the Polymarket API — check your internet connection"
            )
            return None
        except requests.Timeout:
            self._console.error("Polymarket API took too long to respond")
            return None
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            self._console.error(f"Polymarket API returned an error (HTTP {status})")
            return None
        except requests.RequestException as exc:
            self._console.error(f"Problem contacting Polymarket: {exc}")
            return None

        data = resp.json()
        if not isinstance(data, list) or not data:
            return None

        event = data[0]
        event_neg_risk = bool(event.get("negRisk", False))
        raw_markets = event.get("markets", [])
        if not raw_markets:
            return None

        market = self._parse_market(raw_markets[0], event_neg_risk=event_neg_risk)

        if market is not None and market.reference_price == 0:
            price = _extract_reference_price(
                event.get("title", ""), event.get("description", "")
            )
            if price > 0:
                market.reference_price = price
                logger.debug(
                    "Beat price $%.2f extracted from event metadata (not market question)",
                    price,
                )

        return market

    def _parse_market(
        self, raw: dict[str, Any], event_neg_risk: bool = False
    ) -> Optional[MarketInfo]:
        """Convert a raw Gamma API market dict into a MarketInfo."""
        condition_id = raw.get("conditionId", "")
        if not condition_id:
            return None

        token_ids = _parse_clob_token_ids(raw.get("clobTokenIds", ""))
        if len(token_ids) < 2:
            logger.debug("Market %s has < 2 token IDs, skipping", condition_id[:16])
            return None

        # Use endDate directly — it is the actual market close time
        end_date_str = raw.get("endDate", "")
        end_time = _parse_iso_datetime(end_date_str)
        if end_time is None:
            end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(seconds=_WINDOW_SECONDS)

        tick_size_raw = raw.get("orderPriceMinTickSize")
        try:
            tick_size = float(tick_size_raw) if tick_size_raw is not None else 0.01
        except (ValueError, TypeError):
            tick_size = 0.01

        slug = raw.get("slug", "")
        if not slug:
            slug = f"{BTC_5MIN_SLUG_PREFIX}{condition_id[:12]}"

        is_active = raw.get("active", True) and not raw.get("closed", False)
        accepting = raw.get("acceptingOrders")
        if accepting is not None:
            is_active = is_active and accepting

        question = raw.get("question", "")
        description = raw.get("description", "")
        reference_price = _extract_reference_price(question, description)

        return MarketInfo(
            condition_id=condition_id,
            token_id_yes=token_ids[0],
            token_id_no=token_ids[1],
            question=question,
            slug=slug,
            start_time=start_time,
            end_time=end_time,
            tick_size=tick_size,
            neg_risk=event_neg_risk,
            is_active=is_active,
            reference_price=reference_price,
        )


# ------------------------------------------------------------------
# Module-level helpers
# ------------------------------------------------------------------


def _parse_clob_token_ids(raw_value: "str | list[Any]") -> list[str]:
    """Extract token IDs from the clobTokenIds field."""
    if isinstance(raw_value, list):
        return [str(t) for t in raw_value]
    if not raw_value or not isinstance(raw_value, str):
        return []
    try:
        parsed = json.loads(raw_value)
        if isinstance(parsed, list):
            return [str(t) for t in parsed]
    except (json.JSONDecodeError, TypeError):
        logger.debug("Failed to parse clobTokenIds: %r", raw_value)
    return []


def _parse_iso_datetime(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 datetime string into a timezone-aware datetime."""
    if not value:
        return None
    try:
        value = value.replace("Z", "+00:00")
        return datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def _format_market_label(market: MarketInfo) -> str:
    """Create a short human-readable label for a market."""
    try:
        et_offset = timedelta(hours=-5)
        start_et = market.start_time + et_offset
        end_et = market.end_time + et_offset
        start_str = start_et.strftime("%-I:%M")
        end_str = end_et.strftime("%-I:%M %p")
        return f"Bitcoin Up or Down {start_str}-{end_str}"
    except Exception:
        return market.question or f"BTC 5-min market ({market.condition_id[:12]}...)"


# Regex: match $12,345 or $12,345.67 or $123456.78
_PRICE_RE = re.compile(r"\$(\d[\d,]*(?:\.\d+)?)")


def _extract_reference_price(*texts: str) -> float:
    """Parse the BTC reference/beat price from one or more text fields.

    Polymarket embeds the beat price in the market question, e.g.:
        'Will the price of Bitcoin ... be above $87,567.05 ...'

    Falls back through each text argument in order (question → description
    → event title → event description) and returns the first price found.
    Returns 0.0 if no price could be extracted from any source.
    """
    for text in texts:
        if not text:
            continue
        match = _PRICE_RE.search(text)
        if match is not None:
            try:
                return float(match.group(1).replace(",", ""))
            except (ValueError, TypeError):
                continue
    return 0.0
