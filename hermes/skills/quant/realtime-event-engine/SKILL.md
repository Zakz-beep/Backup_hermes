---
name: realtime-event-engine
description: Manage dynamic real-time event triggers (stream_threshold, cli_probe for any skills_bot_ai tool, confluence, countdown) via event_engine MCP with zero restarts.
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [events, realtime, websocket, alerts, mcp, quant]
    related_skills: [quant-research-playbook, quant-subagent-orchestration, skills-repo-maintenance, ticker-level-map]
---

# Realtime Event-Driven Engine (`event_engine` MCP)

Daemon runs as `hermes-event-engine.service` (`127.0.0.1:8645`) and dispatches HMAC-SHA256 signed events into Hermes's native webhook (`127.0.0.1:8644`) across 3 tiers:
- **Tier 1 (`quant-fast-alert`, `deliver_only: true`)**: Instant Telegram delivery, **0 LLM tokens**. Default for price marks, level crosses, and simple threshold hits.
- **Tier 2 (`quant-confluence`, `coalesce` 20s/90s + `mirror_to_session: true`)**: Debounced Hermes analysis mirrored into Alviansyah's Telegram chat so follow-up questions keep context.
- **Tier 3 (`quant-regime-shock`, `coalesce` 30s/120s + `quant-subagent-orchestration`)**: Multi-asset shock / high-conviction confluence triggering parallel subagent synthesis.
- **Daily LLM Budget Cap**: `15` Tier-2/Tier-3 wakes per UTC day; excess automatically downgrades to Tier 1 `[budget-cap]` so NanoGPT balance stays protected.

## Available MCP Tools (`event_engine`)

- `event_rule_test(rule_spec)` — **ALWAYS call first** before arming a `cli_probe` (runs the allowlisted CLI once and confirms `extract_path` resolves cleanly) or checking live WebSocket cache for `stream_threshold`.
- `event_rule_add(rule_spec, overwrite=False)` — validates schema, saves to SQLite WAL (`~/.hermes/event_engine/events.db`), and hot-reloads the daemon (`<50ms`).
- `event_rule_list(status="all|active|paused")` — inspect armed/paused rules, last observed value, hit count, and daily budget.
- `event_rule_update(rule_id, patch)` / `event_rule_pause(rule_id)` / `event_rule_delete(rule_id)` — modify or disarm rules with instant hot-reload.
- `event_engine_status(tail=10)` — live Hyperliquid WS / Alpaca WS / CLI probe stats, RSS memory, and recent fired events.

## 4 Declarative Rule Kinds

1. **`stream_threshold`** (real-time `<1s` WS ticks; sources: `"hyperliquid"` or `"alpaca"`):
   - Fields: `symbol`, `field` (`price`, `funding_apr`, `oi_notional`, `l2_imbalance`, `spread_bps`), `op` (`gt|lt|gte|lte|crosses_above|crosses_below|abs_gt`), `value`, `hysteresis_pct` (default `0.15`), `hold_seconds`, `one_shot`, `cooldown_seconds` (`>=60` Tier 1, `>=300` Tier 2/3), `tier`.
2. **`cli_probe`** (works for **ANY existing or newly added** `.py` tool under `__HOME__/skills_bot_ai/`):
   - Fields: `script` (relative path like `"tools/oil_hmm_cli.py"`), `args` (always include `"--format", "compact"`), `interval_seconds` (`>=60`, use `>=300` for Yahoo/HMM CLIs), `market_hours_only` (`true` for US RTH equities/options), `extract_path` (dot-notation JSON path like `"current.regime_label"`), `trigger_mode` (`"on_change"`, `"threshold"`, or `"always_nonempty"`), optional `match_values`, `tier`.
3. **`confluence`** (multi-stream rolling window):
   - Fields: `conditions` (≥ 2 `{symbol, field, op, value}`), `window_seconds` (`10..3600`), `min_matches`, `tier` (typically `2` or `3`).
4. **`countdown`** (dated macro/event catalyst):
   - Fields: `target_time_utc` (ISO-8601 UTC), `lead_seconds`, `tier`.

## Guardrails
- Never arm a `cli_probe` without running `event_rule_test` first to prove `extract_path` is non-null.
- Use Tier 1 (`tier: 1`) for routine price marks ("kabarin kalau tembus X"); reserve `tier: 2` / `tier: 3` for regime shifts, macro releases, or multi-signal confluences.
- Watchlist marks created via `tools/ticker_level_map.py --register` (`~/.hermes/cache/levels/watchlist.json`) are also monitored in real time automatically.
