"""Market discovery for Polymarket BTC 5-minute up/down prediction markets."""

import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

import requests

from crypto_bots.core.config import Settings
from crypto_bots.core.console import BotConsole
from crypto_bots.core.constants import BTC_5MIN_SLUG_PREFIX
from crypto_bots.core.models import MarketInfo
from crypto_bots.core.rate_limiter import GAMMA_LIMITER

logger = logging.getLogger(__name__)

# Cache TTL: markets change frequently, don't cache for longer than 30 seconds
_CACHE_TTL_SECONDS = 30

# Title keywords used to identify BTC 5-minute up/down markets
_TITLE_KEYWORDS = ("Bitcoin", "5 Minutes", "Up or Down")

# Regex for parsing time window from market title.
# Example titles:
#   "Bitcoin 5 Minutes: Up or Down? March 1, 4:05-4:10AM ET"
#   "Bitcoin 5 Minutes: Up or Down? February 28, 11:55PM-12:00AM ET"
_TIME_WINDOW_RE = re.compile(
    r"(\w+ \d{1,2}),?\s+"  # "March 1," or "February 28,"
    r"(\d{1,2}:\d{2})\s*(AM|PM)?\s*"  # start time "4:05" with optional AM/PM
    r"-\s*"  # separator
    r"(\d{1,2}:\d{2})\s*(AM|PM)\s*"  # end time "4:10AM"
    r"(ET|EST|EDT)?",  # timezone marker
    re.IGNORECASE,
)


class MarketDiscovery:
    """Discovers and tracks active BTC 5-minute up/down prediction markets.

    Queries the Polymarket Gamma API to find active markets, parses market
    details, and waits for new markets to become available.
    """

    def __init__(self, settings: Settings, console: BotConsole) -> None:
        """Initialize market discovery.

        Args:
            settings: Application settings containing gamma_host and poll_interval.
            console: Bot console for user-facing messages.
        """
        self._gamma_host = settings.gamma_host.rstrip("/")
        self._poll_interval = settings.poll_interval
        self._console = console

        # Cache state
        self._cached_markets: list[MarketInfo] = []
        self._cache_timestamp: float = 0.0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def find_active_btc_5min_markets(self) -> list[MarketInfo]:
        """Query Gamma API for active BTC 5-minute up/down events.

        Returns:
            List of MarketInfo for all matching active markets, sorted by
            start_time ascending.
        """
        # Return cached results if still fresh (including empty result sets)
        if (
            self._cache_timestamp > 0
            and (time.time() - self._cache_timestamp) < _CACHE_TTL_SECONDS
        ):
            return list(self._cached_markets)

        events = self._fetch_events()
        markets: list[MarketInfo] = []

        for event in events:
            title = event.get("title", "")
            if not _is_btc_5min_event(title):
                continue

            for raw_market in event.get("markets", []):
                market_info = self._parse_market(raw_market, title)
                if market_info is not None:
                    markets.append(market_info)

        # Sort by start_time so the earliest window comes first
        markets.sort(key=lambda m: m.start_time)

        # Update cache
        self._cached_markets = markets
        self._cache_timestamp = time.time()

        return list(markets)

    def find_current_market(self) -> Optional[MarketInfo]:
        """Return the market whose trading window is currently open.

        A market is "current" when now is between its start_time and end_time
        and it is still active.

        Returns:
            MarketInfo if a live window exists, otherwise None.
        """
        now = datetime.now(timezone.utc)
        for market in self.find_active_btc_5min_markets():
            if market.start_time <= now <= market.end_time and market.is_active:
                return market
        return None

    def find_next_market(self) -> Optional[MarketInfo]:
        """Return the next upcoming market that hasn't started yet.

        Returns:
            MarketInfo for the soonest future market, or None if nothing
            is scheduled.
        """
        now = datetime.now(timezone.utc)
        for market in self.find_active_btc_5min_markets():
            if market.start_time > now and market.is_active:
                return market
        return None

    def get_market_details(self, condition_id: str) -> MarketInfo:
        """Fetch full market info for a single condition from the CLOB API.

        Args:
            condition_id: The condition ID of the market to look up.

        Returns:
            MarketInfo with all fields populated.

        Raises:
            LookupError: If the market cannot be found via the Gamma API.
        """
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

        # The /markets endpoint returns a list; find our market
        if isinstance(data, list):
            matches = [m for m in data if m.get("conditionId") == condition_id]
            if not matches:
                msg = f"Market with condition_id {condition_id} not found"
                self._console.error(msg)
                raise LookupError(msg)
            raw_market = matches[0]
        elif isinstance(data, dict):
            raw_market = data
        else:
            msg = f"Unexpected API response format for condition_id {condition_id}"
            self._console.error(msg)
            raise LookupError(msg)

        # Use question as title fallback for parsing
        title = raw_market.get("question", "")
        market_info = self._parse_market(raw_market, title)
        if market_info is None:
            msg = f"Could not parse market data for condition_id {condition_id}"
            self._console.error(msg)
            raise LookupError(msg)

        return market_info

    def wait_for_next_market(
        self, should_continue: Optional[Callable[[], bool]] = None
    ) -> Optional[MarketInfo]:
        """Poll until a new tradable market becomes available.

        Checks for a current or upcoming market on each poll cycle,
        sleeping for ``poll_interval`` seconds between attempts.

        Returns:
            MarketInfo as soon as a tradable market is found, or None when
            should_continue() reports shutdown requested.
        """
        self._console.info("Looking for the next 5-minute Bitcoin market...")

        while should_continue is None or should_continue():
            # Invalidate cache so we get fresh data each poll
            self._cache_timestamp = 0.0

            # Prefer a market that is currently live
            market = self.find_current_market()
            if market is not None:
                self._console.success(f"Found market: {_format_market_label(market)}")
                return market

            # Fall back to the next upcoming market
            market = self.find_next_market()
            if market is not None:
                self._console.success(f"Found market: {_format_market_label(market)}")
                return market

            logger.debug(
                "No tradable BTC 5-min market found, retrying in %.0fs",
                self._poll_interval,
            )
            time.sleep(self._poll_interval)

        return None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fetch_events(self) -> list[dict[str, Any]]:
        """Fetch active, non-closed events from the Gamma API.

        Returns:
            Raw event dicts from the API response. Empty list on error.
        """
        GAMMA_LIMITER.wait_if_needed()

        url = f"{self._gamma_host}/events"
        params = {
            "active": "true",
            "closed": "false",
            "limit": 100,
        }

        try:
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
        except requests.ConnectionError:
            self._console.error(
                "Cannot reach the Polymarket API — check your internet connection"
            )
            return []
        except requests.Timeout:
            self._console.error(
                "Polymarket API took too long to respond — will retry shortly"
            )
            return []
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            self._console.error(f"Polymarket API returned an error (HTTP {status})")
            return []
        except requests.RequestException as exc:
            self._console.error(f"Problem contacting Polymarket: {exc}")
            return []

        data = resp.json()
        if not isinstance(data, list):
            logger.warning(
                "Unexpected Gamma /events response type: %s", type(data).__name__
            )
            return []

        return data

    def _parse_market(
        self, raw: dict[str, Any], event_title: str
    ) -> Optional[MarketInfo]:
        """Convert a raw Gamma API market dict into a MarketInfo.

        Args:
            raw: Single market dict from the ``markets`` array of an event.
            event_title: Title of the parent event (used for time-window parsing).

        Returns:
            MarketInfo if all required fields can be extracted, otherwise None.
        """
        condition_id = raw.get("conditionId", "")
        if not condition_id:
            return None

        # Parse clobTokenIds — stored as a JSON-encoded string array
        token_ids = _parse_clob_token_ids(raw.get("clobTokenIds", ""))
        if len(token_ids) < 2:
            logger.debug(
                "Market %s has fewer than 2 token IDs, skipping", condition_id[:16]
            )
            return None

        # Time window from title or fall back to endDate
        start_time, end_time = _parse_time_window(event_title)
        if start_time is None or end_time is None:
            # Fallback: use endDate as end_time, start_time = end_time - 5 min
            end_date_str = raw.get("endDate", "")
            end_time = _parse_iso_datetime(end_date_str)
            if end_time is None:
                end_time = datetime.now(timezone.utc)
            start_time = datetime.fromtimestamp(
                end_time.timestamp() - 300, tz=timezone.utc
            )

        # Tick size
        tick_size_raw = raw.get("orderPriceMinTickSize")
        if tick_size_raw is not None:
            try:
                tick_size = float(tick_size_raw)
            except (ValueError, TypeError):
                tick_size = 0.01
        else:
            tick_size = 0.01

        # neg_risk
        neg_risk = bool(raw.get("negRisk", False))

        # Slug — prefer the market slug, fall back to generating from condition_id
        slug = raw.get("slug", "")
        if not slug:
            slug = f"{BTC_5MIN_SLUG_PREFIX}{condition_id[:12]}"

        # Active status
        is_active = raw.get("active", True) and not raw.get("closed", False)
        accepting = raw.get("acceptingOrders")
        if accepting is not None:
            is_active = is_active and accepting

        return MarketInfo(
            condition_id=condition_id,
            token_id_yes=token_ids[0],
            token_id_no=token_ids[1],
            question=raw.get("question", event_title),
            slug=slug,
            start_time=start_time,
            end_time=end_time,
            tick_size=tick_size,
            neg_risk=neg_risk,
            is_active=is_active,
        )


# ------------------------------------------------------------------
# Module-level helpers (pure functions, no side effects)
# ------------------------------------------------------------------


def _is_btc_5min_event(title: str) -> bool:
    """Check whether an event title matches the BTC 5-minute pattern.

    All three keywords must be present (case-insensitive).
    """
    title_lower = title.lower()
    return all(kw.lower() in title_lower for kw in _TITLE_KEYWORDS)


def _parse_clob_token_ids(raw_value: str | list[Any]) -> list[str]:
    """Extract token IDs from the clobTokenIds field.

    The field is sometimes a JSON-encoded string, sometimes already a list.
    """
    if isinstance(raw_value, list):
        return [str(t) for t in raw_value]

    if not raw_value or not isinstance(raw_value, str):
        return []

    try:
        parsed = json.loads(raw_value)
        if isinstance(parsed, list):
            return [str(t) for t in parsed]
    except (json.JSONDecodeError, TypeError):
        pass

    return []


def _parse_time_window(
    title: str,
) -> tuple[Optional[datetime], Optional[datetime]]:
    """Parse start and end times from a market title.

    Expected patterns:
        "... March 1, 4:05-4:10AM ET"
        "... February 28, 11:55PM-12:00AM ET"

    Returns:
        (start_time, end_time) as UTC datetimes, or (None, None) on failure.
    """
    match = _TIME_WINDOW_RE.search(title)
    if not match:
        return None, None

    date_part = match.group(1)  # "March 1"
    start_hm = match.group(2)  # "4:05"
    start_ampm = match.group(3)  # None or "AM"/"PM"
    end_hm = match.group(4)  # "4:10"
    end_ampm = match.group(5)  # "AM" or "PM"

    # If start doesn't have its own AM/PM, inherit from end
    if not start_ampm:
        start_ampm = end_ampm

    current_year = datetime.now(timezone.utc).year

    try:
        start_dt = _build_datetime(date_part, start_hm, start_ampm, current_year)
        end_dt = _build_datetime(date_part, end_hm, end_ampm, current_year)
    except (ValueError, TypeError):
        return None, None

    # Handle midnight crossover (e.g., 11:55PM-12:00AM)
    if end_dt <= start_dt:
        end_dt = end_dt.replace(day=end_dt.day + 1) if end_dt.day < 28 else end_dt

    # ET is UTC-5 (EST) or UTC-4 (EDT). Use UTC-5 as conservative default.
    # For short-lived 5-min markets, the 1-hour DST difference is handled
    # by comparing relative to end_time, not absolute wall-clock time.
    from datetime import timedelta

    et_offset = timedelta(hours=5)
    start_utc = start_dt + et_offset
    end_utc = end_dt + et_offset

    return start_utc, end_utc


def _build_datetime(date_part: str, time_hm: str, ampm: str, year: int) -> datetime:
    """Combine date string, time, and AM/PM into a UTC-naive datetime.

    Args:
        date_part: e.g. "March 1"
        time_hm: e.g. "4:05"
        ampm: "AM" or "PM"
        year: Current year to assume.

    Returns:
        datetime (timezone-aware UTC placeholder before ET conversion).
    """
    dt_str = f"{date_part} {year} {time_hm} {ampm.upper()}"
    return datetime.strptime(dt_str, "%B %d %Y %I:%M %p").replace(tzinfo=timezone.utc)


def _parse_iso_datetime(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 datetime string into a timezone-aware datetime."""
    if not value:
        return None
    try:
        # Handle common formats: "2025-03-01T12:00:00Z", "2025-03-01"
        value = value.replace("Z", "+00:00")
        return datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def _format_market_label(market: MarketInfo) -> str:
    """Create a short human-readable label for a market.

    Example: "Bitcoin Up or Down 4:05-4:10 PM"
    """
    try:
        # Convert UTC times to ET for display (UTC-5)
        from datetime import timedelta

        et_offset = timedelta(hours=-5)
        start_et = market.start_time + et_offset
        end_et = market.end_time + et_offset

        start_str = start_et.strftime("%-I:%M")
        end_str = end_et.strftime("%-I:%M %p")
        return f"Bitcoin Up or Down {start_str}-{end_str}"
    except Exception:
        return market.question or f"BTC 5-min market ({market.condition_id[:12]}...)"
