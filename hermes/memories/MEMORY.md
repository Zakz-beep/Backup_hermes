# MEMORY.md — Operational Context & Toolkit Map

## Quant & Data CLI Toolkit (`~/skills_bot_ai`)
Run all tools with `~/skills_bot_ai/.venv/bin/python` (100% read-only, `--format compact` default) or via native MCP `alpaca_options_quant`:
- **Alpaca Options (MCP + CLI)**: `alpaca_options_full_analysis` / `alpaca_options_cli.py analyze|gex|skew|surface|essvi|heston <SYM>`; proxy `SPX→SPY×10`, `NDX→QQQ×40`, `VIX→VIXY`
- **Second-Order Greeks & Levels**: `tools/second_order_greeks.py <SYM>`, `tools/ticker_level_map.py <SYM> [--iv --register]`, `tools/iv_levels.py <SYM> --spot <LIVE>`, `tools/level_alert.py --list|--reset`
- **Regimes & Macro**: `tools/spx_regime_cli.py regime|backtest|policy` (`SURE R0..R4`), `tools/credit_spread_cli.py` (`HYG/LQD` CAI 63d tilt, timeout ≥180s), `tools/macro_cli.py`
- **Oil & Physical Proxies**: `tools/oil_hmm_cli.py regime|optimize|backtest`, `tools/wti_satellite_eye_cli.py scan --with-price`
- **Intraday, Graph & Lab**: `tools/kalman_orb_cli.py <SYM>`, `tools/cross_asset_graph_cli.py`, `tools/param_lab_cli.py`
- **Crypto / Yahoo / DB / Cron**: `tools/hyperliquid_cli.py` (keep `xyz:` HIP-3), `tools/yfinance_cli.py`, `tools/db_cli.py`, `tools/cron_briefing_cli.py`, + cron watchers (`macro_release_watch`, `market_context`, `second_order_watch`).
- **Repo Auditor**: `__HOME__/.hermes/scripts/skills_repo_diff.py` + `skills-repo-maintenance` v2.0 (new tools/MCPs/skills/deps + OpenViking sync).
- **Realtime Event Engine**: `event_engine` MCP (`event_rule_test/add/list/update/pause/delete`) + `hermes-event-engine.service` (`:8645` -> webhook `:8644`, Tier1=0tok, Tier2/3=15/d cap); see `realtime-event-engine` skill.
- **Subagents**: `max_concurrent_children=6`, `max_spawn_depth=2`, `prefix_stagger_seconds=5`, `independent_completions=true` (`quant-subagent-orchestration`).
- **Telegram Quick Cmds** (0 LLM cost): `/macro`, `/spx`, `/oil`, `/levels`, `/ov`, `/quanthealth`, `/repodiff`, `/events`

## Guardrails & Python Stack
- No `.env` creation; never fabricate prices/IV/OI/timestamps; respect provenance (`indicative` vs `opra`, `parkinson_daily_range_proxy` vs `realized_30m_intraday_sum_sq`). GEX = call+/put− BSM convention, not observed inventory.
- **Alpaca keys**: `~/skills_bot_ai/.env` (0600, gitignored, paper, feeds indicative/iex). Never echo.
- **Python stack & Chart/PNG**: `~/skills_bot_ai/.venv/bin/python` includes `numpy`, `pandas`, `scipy`, `matplotlib` (`Agg`), `cairosvg`, `pyarrow`, `statsmodels`, `scikit-learn`, `arch`, `duckdb`. Render PNGs headless (`Agg` or SVG→`cairosvg`), escape `<>&` in SVG, verify with `vision_analyze`.

## OpenViking (memory & resources)
- `openviking.service` (linger, `127.0.0.1:1933`); launch needs `env -u PYTHONPATH` (Hermes mcp2 shadows venv mcp1.30).
- Embedding `bge-m3` 1024d; old 512 store `data.512.bak`. `ovcli.conf` + `ovcli.conf.Akbar` must stay identical; scope `viking://user/default/`; `recall_resources: true`, timeout `12s/18s`.
- Quant docs indexed at `viking://resources/skills_bot_ai/` (`context/`, `AGENTS.md`, `research/`). Use `viking_search` with `mode='deep'`.

## Market context & WTI physical
- **Ticker favorit**: GLD (GOLD), SLV (SILVER), USO (OIL), QQQ, SPY, AMD. HL 24/7: `xyz:GOLD`, `xyz:SILVER`, `xyz:AMD` (no GLD/SLV/USO/QQQ/SPY on HL).
- **Rolling**: `~/.hermes/cache/market_context/{last7.md,week_macro.md}` — baca di awal sesi. Capture 04:10 WIB Sel–Sab (cron `16a227685c2f`).
- Harga: Alpaca IEX → Stooq → Yahoo (Yahoo 429 agresif).
- FIRMS **tidak reachable langsung** dari VPS (TCP timeout) — `wti_satellite_eye_cli.py` fallback via `https://r.jina.ai/`. Cron `47ff65b143e1` harian 07:00 WIB.
§
- **WTI/Brent harga wajib dari Hyperliquid** (instruksi user): `xyz:CL` = WTI, `xyz:BRENTOIL` = Brent, dua-duanya likuid (~$80M/$75M per hari). `flx:OIL` & `km:USOIL` terdaftar tapi OI dan volume nol — jangan pernah dipakai. `oil_hmm_cli` masih ambil Yahoo (CL=F/BZ=F) dan butuh 493 bar sementara HL cuma ~335 bar: histori tetap Yahoo, tapi harga live/regime sebaiknya dari HL mark.