# Attempted GUI Changes - Tabbed Navigation & High-Res Graph

This document notes the changes made to implement tabbed navigation and a high-resolution graph view.

## Files Modified
- `src/crypto_bots/bots/btc_5min/bot.py`: Added `_current_tab` state and logic to handle `_NAV:MAIN` / `_NAV:GRAPH` commands from the input queue.
- `src/crypto_bots/bots/btc_5min/commands.py`: Implemented `_cli_active` state. Navigation keys ('1', '2') only work when CLI is inactive. Pressing **Enter** activates the CLI.
- `src/crypto_bots/bots/btc_5min/dashboard.py`: 
    - Added `tab_bar` and conditional `content` layout rendering.
    - Implemented `BrailleGraph` (optimized for performance).
    - Constrained the graph layout to a max size (120x30) and centered it.

## Intended Functionality
- **Tabs**: Switch between Main ('1') and Graph ('2') views.
- **Graph**: High-resolution visualization using Braille Unicode patterns, updated at 4fps.
- **CLI**: Enter-to-activate logic to separate navigation keys from text input.

## Current Status / Issues
- The bot should start correctly (startup bug was fixed).
- UI lag may still be present due to high-frequency rendering of the Braille graph on some systems.
- The graph population logic in `_render_graph` might need verification against the `crypto_feed` object structure.
