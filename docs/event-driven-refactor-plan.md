# Event-Driven Architecture Refactor Plan

## Goal

Replace the 10-second polling loop with an event-driven architecture that reacts to real-time WebSocket price changes within 500ms, uses real CLOB orderbook data instead of a synthetic 2-level fake book, and logs additional market data on every tick.

## Scope

Three workstreams executed in dependency order:

| ID | Workstream | Description |
|----|-----------|-------------|
| **1** | EventBus | Thread-safe event queue connecting WS feeds to bot evaluation loop |
| **2** | Feed Callbacks | Add `on_price_update` hooks to PolymarketFeed and CryptoPriceFeed |
| **3** | Bot Loop Refactor | Replace `sleep(10)` polling with event consumption |
| **A** | Real CLOB Orderbook | Use WS orderbook snapshots instead of synthetic 2-level book |
| **D** | Extended Tick Logging | Add bid_depth, ask_depth, pressure_ratio, balance, position_exposure |

```
[1] EventBus class       ->  [2] Feed callbacks       ->  [3] Refactor bot loop
        |                                                        |
[A] Real CLOB orderbook  ----------------------------------------+
        |                                                        |
[D] Extended tick logging ----------------------------------------+
```

---

## Current Architecture (Before)

```
+-------------------------------------------------------------+
|                    BACKGROUND THREADS                         |
|                                                              |
|  CryptoPriceFeed (WS) --> internal buffer (latest BTC)       |
|  PolymarketFeed  (WS) --> internal buffer (latest UP/DN)     |
|                                                              |
|  These stream continuously but NOBODY READS until the        |
|  main loop wakes up                                          |
+-------------------------------------------------------------+

+-------------------------------------------------------------+
|                    MAIN THREAD (timer loop)                   |
|                                                              |
|  while running:                                              |
|      sleep(10 seconds)          <-- BLIND here. Price could  |
|      |                              crash 5% and we don't    |
|      |                              know for 10 seconds.     |
|      v                                                       |
|      read latest BTC price      <-- stale by up to 10s      |
|      read latest UP/DN prices   <-- stale by up to 10s      |
|      build synthetic orderbook  <-- fake, not real CLOB      |
|      compute indicators                                      |
|      run strategy.evaluate()                                 |
|      make trade decision                                     |
|      execute trade (if any)                                  |
|      update dashboard                                        |
|      |                                                       |
|      +---> sleep(10 seconds) again                           |
+-------------------------------------------------------------+
```

### What happens during a price spike (current):

```
Time:   0s      2s      4s      6s      8s     10s     12s
        |       |       |       |       |       |       |
BTC:    $87,500 -------- $87,200 (crash!) ------ $87,100
                                                  |
UP:     $0.50 ---------- $0.35 ---------------- $0.30
                                                  |
Bot:    [sleeping] ---------------------------[wakes up]
                                                  |
                                                  v
                                            "Oh, price dropped.
                                             Let me evaluate now."
                                                  |
                                             Missed the $0.35
                                             entry opportunity
                                             4-8 seconds ago
```

---

## Target Architecture (After)

```
+-------------------------------------------------------------+
|                    BACKGROUND THREADS                         |
|                                                              |
|  CryptoPriceFeed (WS) --+                                   |
|                          +--> EVENT BUS --> evaluation queue  |
|  PolymarketFeed  (WS) --+        |                          |
|                                   |                          |
|  Every meaningful price change PUSHES an event               |
+-------------------------------------------------------------+

+-------------------------------------------------------------+
|                    EVALUATION THREAD                          |
|                                                              |
|  while running:                                              |
|      event = queue.get()    <-- blocks until price changes   |
|      |                                                       |
|      +- if BTC price changed > 0.01%:                        |
|      |      rebuild indicators                               |
|      |      run strategy.evaluate()                          |
|      |      maybe trade                                      |
|      |                                                       |
|      +- if UP/DN price changed > $0.01:                      |
|      |      update market odds                               |
|      |      run strategy.evaluate()                          |
|      |      maybe trade                                      |
|      |                                                       |
|      +- if orderbook changed significantly:                  |
|      |      update OB metrics                                |
|      |      run strategy.evaluate()                          |
|      |                                                       |
|      +- throttle: max 1 eval per 500ms                       |
|                                                              |
|  NO SLEEPING. Reacts within milliseconds of price change.    |
+-------------------------------------------------------------+
```

### Same price spike scenario, event-driven:

```
Time:   0s      2s      4s      6s      8s     10s
        |       |       |       |       |       |
BTC:    $87,500 -------- $87,200 (crash!)------ $87,100
                          |
UP:     $0.50 ---------- $0.35
                          |
Bot:         [event!] --> evaluate immediately
                          |
                          v
                    "BTC dropped $300, UP token
                     now $0.35 -- deep value zone.
                     BUY_DOWN at $0.35"
                          |
                     Trade executes at $0.35
                     instead of $0.30 later
```

---

## Side-by-Side Comparison

```
                    POLLING (now)              EVENT-DRIVEN (target)
                    -------------              ---------------------
Reaction time:      0-10 seconds               < 500ms
                    (worst case 10s)           (throttle floor)

Evaluations         ~30 per market             Variable: 50-500
per market:         (300s / 10s)               (depends on volatility)

Data freshness:     Up to 10s stale            Real-time
                    when evaluated             (< 1s old)

Orderbook:          Fake 2-level synthetic     Real CLOB book
                                               (live WS depth data)

CPU usage:          Low (eval every 10s)       Moderate (more evals,
                                               but throttled)

Complexity:         Simple while loop          Event bus, throttling,
                    (~50 lines)                thread coordination
                                               (~200-300 lines)

Risk:               Miss fast moves,           Over-trading on noise,
                    late entries/exits          need good throttling

Code changes:       N/A                        Refactor _run_market_loop
                                               into event handlers,
                                               add EventBus class,
                                               add throttle/debounce,
                                               wire WS callbacks
```

---

## Workstream 1: EventBus

**New file**: `src/crypto_bots/core/events.py` (~80 lines)

Thread-safe event queue that feeds push to and the bot consumes from.

```python
@dataclass
class PriceEvent:
    source: str              # "btc_price" | "token_price" | "orderbook" | "trade"
    timestamp: float         # time.monotonic()
    data: dict               # source-specific payload

class EventBus:
    _queue: Queue[PriceEvent]
    _last_eval_time: float
    MIN_EVAL_INTERVAL: float = 0.5   # throttle: max 2 evals/second

    def push(event: PriceEvent)                    # called by WS feed threads
    def get(timeout: float) -> PriceEvent | None   # called by bot main loop
    def should_evaluate() -> bool                  # throttle check
    def drain() -> None                            # clear stale events after processing
```

### Throttling logic

The bot calls `get()` which blocks until an event arrives. After processing,
it checks `should_evaluate()` -- if <500ms since last eval, it drains the
queue and waits. This prevents 100+ evals/sec on noisy markets while still
reacting within 500ms to meaningful changes.

### Significance filters (applied in `push()`)

- BTC price: only push if changed >0.01% from last pushed value
- Token price: only push if changed >$0.005 from last pushed value
- Orderbook: push on every `book` event (infrequent, ~1-2/min)

---

## Workstream 2: Wire Feed Callbacks

Both feeds already receive events in `_on_message`. We add a callback hook
so they push to the EventBus without changing their existing getter API.

### CryptoPriceFeed changes (`feeds/crypto_prices.py`)

- Add `on_price_update: Callable[[float], None] | None = None` to `__init__`
- In `_on_message`, after updating `self._current_price`, call the callback
  **outside the lock**:

```python
# Inside _on_message, after the lock block:
cb = self.on_price_update
if cb is not None:
    try:
        cb(value)
    except Exception:
        logger.exception("Error in on_price_update callback")
```

### PolymarketFeed changes (`feeds/polymarket.py`)

- Add `on_price_update: Callable[[str, dict], None] | None = None` to `__init__`
- In `_handle_best_bid_ask`, `_handle_price_change`, `_handle_book`, after
  updating internal state, call:

```python
# After lock block in each handler:
cb = self.on_price_update
if cb is not None:
    try:
        cb(event_type, data)
    except Exception:
        logger.exception("Error in on_price_update callback")
```

### Design notes

- Callbacks fire from the WS thread. They must be lightweight (just push to queue).
- No blocking, no locks beyond the queue's internal lock.
- Following the existing `on_candle_close` pattern from BinanceFeed/BaseFeed.

---

## Workstream 3: Refactor Bot Loop

Replace `_run_market_loop`'s `while/sleep(10)` with event-driven consumption.

### 3a. Setup phase (in `setup()`)

```python
self.event_bus = EventBus()

# Wire callbacks
self.crypto_feed.on_price_update = self._on_btc_price_event
self.polymarket_feed.on_price_update = self._on_token_price_event
```

### 3b. Callback handlers (new methods on BTC5MinBot)

```python
def _on_btc_price_event(self, price: float):
    """Called from CryptoPriceFeed WS thread."""
    self.event_bus.push(PriceEvent(
        "btc_price", time.monotonic(), {"price": price}
    ))

def _on_token_price_event(self, event_type: str, data: dict):
    """Called from PolymarketFeed WS thread."""
    self.event_bus.push(PriceEvent(
        "token_price", time.monotonic(), {"type": event_type, **data}
    ))
```

### 3c. Refactored `_run_market_loop`

```
BEFORE (polling):                     AFTER (event-driven):
-----------------                     ---------------------
while running:                        while running:
    if market_closed: return              if market_closed: return
    fetch_orderbook()                     event = event_bus.get(timeout=1.0)
    build_indicators()                    if event is None: continue
    analyze_orderbook()                   if not should_evaluate(): continue
    extract_market_odds()
    strategy.evaluate()                   build_indicators()
    check_stops()                         fetch_real_orderbook()
    maybe_trade()                         analyze_orderbook()
    update_dashboard()                    extract_market_odds()
    sleep(10)  <-- REMOVED                strategy.evaluate()
                                          check_stops()
                                          maybe_trade()
                                          update_dashboard()
                                          log_tick()
```

The `sleep(poll_interval)` at the bottom is **REMOVED**. The
`event_bus.get(timeout=1.0)` is the new blocking point -- it wakes up
either on a price event OR after 1 second (heartbeat for market close
check, dashboard refresh, etc.).

### 3d. Periodic tasks (still need a timer)

Some operations should not run on every event. We track
`_last_periodic_check` and run these when >N seconds elapsed:

| Task | Frequency | Reason |
|------|-----------|--------|
| `_ensure_ws_subscription()` | Every 5s | Detect stale subscriptions |
| `_poll_commands()` | Every 1s | Keyboard input |
| `_update_dashboard()` | Every 1s | Rich Live handles 4fps internally |
| `_check_hard_loss_limit()` | Every 5s | Balance check |

---

## Workstream A: Real CLOB Orderbook

The PolymarketFeed WS already receives `book` events with full bid/ask
depth and stores them in `_book_bids` / `_book_asks`. We just need to
use this data instead of the synthetic book.

### Approach: Use WS `book` events (no additional API calls)

- PolymarketFeed already stores orderbook from `_handle_book`
- Exposed via `get_orderbook()` which returns `{"bids": [...], "asks": [...]}`
- Convert to `OrderBookSnapshot` in a new `snapshot_from_ws_book()` helper
- Zero extra latency, no rate limit concerns

### Alternative considered and rejected

REST CLOB API (`client.get_order_book(token_id)`) adds ~100-200ms
latency per call and is rate limited. The WS data is already streaming.

### Change in `_fetch_orderbook()`

```python
def _fetch_orderbook(self, market: MarketInfo) -> OrderBookSnapshot:
    # 1. Try real WS orderbook first (works in both paper + live)
    if self.polymarket_feed is not None:
        raw = self.polymarket_feed.get_orderbook()
        if raw["bids"] or raw["asks"]:
            return snapshot_from_ws_book(raw)

    # 2. Fallback: CLOB REST API (live mode only)
    if isinstance(self.execution_engine, OrderManager):
        raw_book = self.execution_engine.client.get_order_book(
            market.token_id_yes
        )
        return snapshot_from_clob(raw_book)

    # 3. Last resort: synthetic
    return self._synthetic_orderbook_from_feed()
```

### New helper in `orderbook.py`

```python
def snapshot_from_ws_book(raw: dict) -> OrderBookSnapshot:
    """Convert PolymarketFeed.get_orderbook() dict to OrderBookSnapshot."""
    bids = [PriceLevel(price=float(b["price"]), size=float(b["size"]))
            for b in raw["bids"]]
    asks = [PriceLevel(price=float(a["price"]), size=float(a["size"]))
            for a in raw["asks"]]
    spread = (asks[0].price - bids[0].price) if bids and asks else 0.0
    midpoint = ((bids[0].price + asks[0].price) / 2) if bids and asks else 0.0
    bid_vol = sum(l.size for l in bids[:5])
    ask_vol = sum(l.size for l in asks[:5])
    total = bid_vol + ask_vol
    imbalance = bid_vol / total if total > 0 else 0.5
    return OrderBookSnapshot(
        bids=bids, asks=asks, spread=spread,
        midpoint=midpoint, imbalance=imbalance,
        timestamp=datetime.now(),
    )
```

---

## Workstream D: Extended Tick Logging

Add 5 new columns to `btc5min_ticks` table.

| Column | Type | Source |
|--------|------|--------|
| `bid_depth` | REAL | `orderbook_metrics["bid_depth"]` -- total bid volume top 10 |
| `ask_depth` | REAL | `orderbook_metrics["ask_depth"]` -- total ask volume top 10 |
| `pressure_ratio` | REAL | `orderbook_metrics["pressure_ratio"]` -- bid/ask ratio |
| `balance` | REAL | `execution_engine.get_balance().usdc_balance` |
| `position_exposure` | REAL | `sum(pos.size * pos.entry_price)` for current market |

### Changes

1. **`trade_logger.py`** -- Add 5 columns to ticks CREATE TABLE, update
   `log_tick()` signature and INSERT statement
2. **`bot.py`** -- Compute balance + position_exposure and pass all 5
   new values in the `log_tick()` call

---

## File Change Summary

| File | Change | Est. Size |
|------|--------|-----------|
| `src/crypto_bots/core/events.py` | **NEW** -- EventBus + PriceEvent | ~80 lines |
| `src/crypto_bots/feeds/crypto_prices.py` | Add `on_price_update` callback hook | ~10 lines |
| `src/crypto_bots/feeds/polymarket.py` | Add `on_price_update` callback hook | ~15 lines |
| `src/crypto_bots/analysis/orderbook.py` | Add `snapshot_from_ws_book()` | ~30 lines |
| `src/crypto_bots/analysis/trade_logger.py` | Add 5 columns + `log_tick()` params | ~20 lines |
| `src/crypto_bots/bots/btc_5min/bot.py` | Refactor loop, wire EventBus, real OB, new logs | ~150 lines |

---

## Execution Order

1. Create `events.py` (EventBus) -- no dependencies
2. Add callback hooks to both feeds -- no dependencies on each other
3. Add `snapshot_from_ws_book()` to orderbook.py -- no dependencies
4. Extend trade_logger.py tick schema -- no dependencies
5. Refactor bot.py -- depends on 1-4
6. Verify -- LSP diagnostics + import smoke test + manual run

---

## Risks and Mitigations

| Risk | Mitigation |
|------|-----------|
| WS feeds send no events (stale/disconnected) | 1s timeout on `event_bus.get()` acts as heartbeat; existing reconnect logic still works |
| Over-evaluation on noisy markets | 500ms throttle floor + significance filters in push |
| Race conditions from WS threads | EventBus queue is thread-safe; feeds already use locks internally |
| `book` events missing for some markets | Fallback chain: WS book -> CLOB REST -> synthetic |
| Existing tests break | No test files modified; bot's external API unchanged |
| Callbacks throw exceptions | try/except in callback invocation (following BinanceFeed pattern) |

---

## Constraints

- Do NOT modify `src/crypto_bots/analysis/signals.py` (strategy engine)
- Do NOT modify any test files
- Do NOT change the TradeLogger class API beyond adding new parameters
- Do NOT break the existing live trading (OrderManager) code path
- The synthetic orderbook fallback must remain available as a last resort
