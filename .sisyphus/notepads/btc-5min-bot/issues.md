# Issues & Gotchas

## [2026-03-02] Known Issues from Research
- **py-clob-client SDK #273**: Timeout with status_code=None can still mean filled order → need idempotency check before retry
- **pandas-ta**: NOT incremental — requires full DataFrame rebuild per candle close (~60s)
- **Batch limit**: py-clob-client supports max 5 orders per batch (not 15)
- **Heartbeat**: Must maintain 5s interval once started (10s deadline)
- **Pagination**: >500 items can fail in py-clob-client
- **Cloudflare**: Aggressive polling can trigger bot detection
