---
name: quant-research-playbook
description: Master quantitative research & market-structure orchestration playbook combining alpaca_options_quant MCP, all skills_bot_ai CLIs, Python quant stack, and OpenViking deep retrieval.
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [quant, research, options, regime, macro, charting, openviking]
    related_skills: [quant-subagent-orchestration, skills-repo-maintenance, alpaca-options-quant, spx-sure-regime, oil-hmm-regime, kalman-orb-indicator, cross-asset-graph, quant-param-lab, credit-spread-regime, ticker-level-map, hyperliquid-ohlcv, macro-economic-calendar, wti-satellite-eye, yfinance-ohlcv, sqlite-db-inspector]
---

# Quant Research Playbook (`skills_bot_ai` + OpenViking)

Use this playbook to route quantitative questions to the fastest, lowest-token, highest-rigor combination of MCP tools, `~/skills_bot_ai` CLIs, and OpenViking memory/resources.

Always execute CLIs via `__HOME__/skills_bot_ai/.venv/bin/python` with `--format compact` (default) and `--tail`/`--limit`.

## Tool & Intent Routing

- **US Options (GEX, IV skew, 3D surface, eSSVI, Heston)** → Prefer native MCP `alpaca_options_full_analysis` (or targeted `alpaca_options_gex` / `alpaca_options_iv_skew` / `alpaca_options_term_surface` / `alpaca_options_essvi` / `alpaca_options_heston`). Fallback CLI: `alpaca_options_cli.py analyze <SYM>`.
- **Second-Order Dealer Greeks (Vanna, Charm, Vomma, Veta)** → `tools/second_order_greeks.py <SYM> [--min-dte 1 --max-dte 45]`.
- **Key Levels & Alert Arming** → `tools/ticker_level_map.py <SYM> [--iv] [--register]`, re-anchored IV levels via `tools/iv_levels.py <SYM> --spot <LIVE_SPOT>`, alerts via `tools/level_alert.py --list|--reset`.
- **SPX Regime (`R0..R4` + HAR-RV+VIX + BOCPD + RL 5-Seed)** → `tools/spx_regime_cli.py regime|backtest|policy --source live --range 5y --tail 5`.
- **Credit Appetite (`HYG/LQD` CAI z-band, 63d tilt)** → `tools/credit_spread_cli.py [--backtest] [--no-cache]` (allow ≥ 180s timeout if Yahoo stalls).
- **Macro Snapshot (`VIX`, `10Y`, `2Y/3M`, `DXY`, `SPY`, `GLD`, `WTI`, `BTC`)** → `tools/macro_cli.py`.
- **Crude Oil Regimes (`CL=F`, `BZ=F`)** → `tools/oil_hmm_cli.py regime|optimize|backtest --instrument joint --interval 1d --range 2y`.
- **Physical Oil Proxies (VIIRS thermal, freeze/storm, STAC)** → `tools/wti_satellite_eye_cli.py scan --with-price`.
- **Crypto & HIP-3 24/7 Perps (`BTC`, `ETH`, `xyz:GOLD`, `xyz:SILVER`, `xyz:AMD`, `xyz:TSLA`)** → `tools/hyperliquid_cli.py candles|markets|funding|book <COIN>`.
- **Intraday Trend & Breakout** → `tools/kalman_orb_cli.py <SYM> --interval 5m --orb-minutes 15`.
- **Cross-Asset Spillover & Non-Linear Dependence** → `tools/cross_asset_graph_cli.py [--symbols ...]`.
- **Parameter Sweeps & What-If Calibration** → `tools/param_lab_cli.py kalman-test|whatif-heston|whatif-essvi`.
- **Equities/ETFs/FX OHLCV & Realized Vol** → `tools/yfinance_cli.py ohlcv|quote <SYM>`.
- **Read-Only SQLite Inspection** → `tools/db_cli.py list|schema|profile|query <PATH>`.
- **One-Shot Cron Aggregator & Watchers** → `tools/cron_briefing_cli.py`, `tools/macro_release_watch.py`, `tools/market_context.py`, `tools/second_order_watch.py` (cron watch helpers under `~/.hermes/scripts/`).
- **Repo Update & New-Tool Auditor** → `__HOME__/.hermes/scripts/skills_repo_diff.py --fetch` (or Telegram `/repodiff`, see `skills-repo-maintenance` v2.0).

## Playbook 1: Morning Macro & Regime Desk

1. Read rolling context first if present: `~/.hermes/cache/market_context/last7.md` and `week_macro.md`.
2. Run in parallel:
   - `tools/macro_cli.py --format compact`
   - `tools/spx_regime_cli.py regime --source live --range 5y --tail 5 --format compact`
   - `tools/credit_spread_cli.py --format compact`
   - `tools/oil_hmm_cli.py regime --instrument joint --interval 1d --range 2y --format compact`
3. Synthesize: macro risk-on/off alignment, `SURE` causal regime (`R0..R4`) + target exposure (`0.70*BOCPD + 0.30*RL_5Seed`), credit CAI band (63d horizon only), and oil causal state probabilities (`causal_state_probs` & `next_bar_forecast_probs`).

## Playbook 2: US Options & Dealer Flow Deep-Dive

1. Call MCP `alpaca_options_full_analysis` for `<SYM>` (proxy index mapping: `SPX→SPY×10`, `NDX→QQQ×40`, `VIX→VIXY`).
2. Pair with `tools/ticker_level_map.py <SYM> --iv` and `tools/second_order_greeks.py <SYM>` (note: `--min-dte` defaults to skip 0DTE explosion).
3. Check & report explicitly:
   - Feed provenance (`indicative` vs `opra`) and live spot vs option-implied spot.
   - Gamma flip distance, Call/Put walls, net GEX sign (+pin vs -amplification).
   - 25Δ RR / BF skew, calendar arbitrage violations (`w(T_{i+1},k) < w(T_i,k) - 1e-4`), eSSVI butterfly bound (`η(1+|ρ|) ≤ 2`), Heston `feller_satisfied` & `rmse_iv_bps`.

## Playbook 3: Crypto & HIP-3 24/7 Perps / Intraday ORB

1. Query `tools/hyperliquid_cli.py markets`, `funding <COIN>`, `book <COIN>`, and `tools/kalman_orb_cli.py <COIN> --interval 5m --orb-minutes 15`.
2. Watch for crowded positioning: flag funding APR `> +30%` or `< -15%`, plus L2 book imbalance.
3. ETF vs HIP-3 parity rule: `GLD`, `SLV`, `USO`, `QQQ`, `SPY` have no HIP-3 listing. Compare `GLD × 10.85` vs `xyz:GOLD` and `SLV × 1.11` vs `xyz:SILVER` only as a 24/7 basis cross-check—never substitute perp spot for ETF spot.

## Playbook 4: Energy Physical + HMM Desk

1. Run `tools/oil_hmm_cli.py regime --instrument joint --interval 1d --range 2y` and `tools/wti_satellite_eye_cli.py scan --with-price`.
2. For `CL + HO` microstructure, crack-spread disambiguation, or Natural Gas (`NG=F`/`UNG`) seasonality/storage effects, run `viking_search` with `mode='deep'` against `viking://resources/skills_bot_ai/`.
3. Remember: FIRMS direct requests time out from this VPS; `wti_satellite_eye_cli.py` uses `r.jina.ai` fallback—treat missing blocks as *no data*, never *zero flares*.

## Playbook 5: Statistical Hypothesis & Backtest Lab

Available in `__HOME__/skills_bot_ai/.venv/bin/python`: `numpy`, `pandas`, `scipy`, `statsmodels`, `scikit-learn`, `arch`, `duckdb`, `pyarrow`.
1. Run `tools/cross_asset_graph_cli.py` (dCor, tail dependence, vol spillover) and `tools/param_lab_cli.py` for initial scans.
2. For custom research scripts or parquet analysis (`Data_market/`), enforce:
   - Strictly causal expanding or rolling walk-forward OOS splits (no Viterbi/full-sample lookahead).
   - Realistic transaction cost stress (`2–10 bps` one-way; recall `SURE` RL degrades above `~6 bps`).
   - Statistical validation: Newey-West HAC t-stats for overlapping horizons, block-bootstrap / permutation p-values, and explicit reporting of subperiod stability and multiple-testing caveats.

## Playbook 6: Publication-Grade Quant Charting

Headless VPS has no Chromium/display; render charts cleanly using `__HOME__/skills_bot_ai/.venv/bin/python`:
1. Use `matplotlib` with `matplotlib.use('Agg')` (dark theme `#0d1117`, crisp gridlines, clear direct annotations, `dpi=160`, `bbox_inches='tight'`) OR hand-crafted SVG rasterized via `cairosvg` (escaping `<>&` in SVG text).
2. Save temporary PNGs in `/tmp/` or `~/.hermes/cache/` and **always inspect with `vision_analyze`** before sending to Telegram so overlapping labels or clipped axes are caught.

## OpenViking Integration

- **Deep Knowledge Retrieval**: Search `viking://resources/skills_bot_ai/` with `viking_search(..., mode='deep')` before guessing formulas, research benchmarks, or model guardrails (`SURE`, `oil-cl-ho`, `natgas`, `quant-formulas`).
- **Durable Memory**: Save validated market theses, key regime transitions, or recurring user level notes with `viking_remember`.

## Parallel Subagents & Repo Maintenance

- **Multi-Desk / Watchlist Fan-Out**: Use `delegate_task` per `quant-subagent-orchestration` (`max_concurrent_children=6`, `max_spawn_depth=2`, `prefix_stagger_seconds=5`, `independent_completions=true`) with compact JSON `output_schema` and shared `group` for unified synthesis.
- **Upstream Updates**: Before pulling `~/skills_bot_ai`, run `__HOME__/.hermes/scripts/skills_repo_diff.py --fetch` (or `/repodiff`) and follow `skills-repo-maintenance` v2.0 to classify new tools/MCPs/skills/context docs, smoke-test in parallel, and re-ingest docs into `viking://resources/skills_bot_ai/`.
