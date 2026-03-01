# Architectural Decisions

## [2026-03-02] Foundation Architecture
- **Package Manager**: uv (modern, fast)
- **Console**: Rich library with BotConsole wrapper
- **Threading**: ThreadedWebsocketManager for Binance, threaded py-clob-client
- **Auth**: GNOSIS_SAFE (signature_type=2) for MetaMask/Rabby wallets
- **Models**: Frozen dataclasses for immutable types (Signal, CandleData, PriceLevel)
- **Rate Limiting**: Conservative limits (300/10s CLOB, 40/10s Gamma, 200/10s orders)
- **Error Handling**: Custom exceptions with user_message property for plain English
