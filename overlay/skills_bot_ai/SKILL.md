---
name: alpaca-options-quant
description: Token-efficient Alpaca Options quantitative toolkit for AI agents (GEX, IV Skew, 3D Term Surface, eSSVI, Heston). Use for live options chain positioning, volatility surface modeling, skew/term-structure analysis, and arbitrage-free calibration via CLI or MCP.
---

# Alpaca Options Quant Skill

Fast, single-fetch quantitative toolkit at `__HOME__/skills_bot_ai` (venv: `.venv`, Python 3.14) using pure NumPy/SciPy (no QuantLib or external MCP SDK required).

## Credentials

Read from `.env`, `.env.alpaca`, or env vars: `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY`, `ALPACA_ACCOUNT_ENV` (paper|live), `ALPACA_OPTIONS_FEED` (indicative|opra), `ALPACA_STOCK_FEED` (iex|sip).
Live keys already live in `__HOME__/skills_bot_ai/.env` (mode 600, gitignored). Never print, echo, or commit the secret.

## Quick Execution (CLI — Preferred for Terminal Agents like Hermes)

Run `analyze` first when you need multiple models—it fetches Alpaca **once** and returns compact JSON for all 5 models:

```bash
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py analyze SPY --min-dte 0 --max-dte 60
```

Individual subcommands:

```bash
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py gex SPY --top 8
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py skew SPY --dte 30
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py surface SPY
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py essvi SPY --eval-k -0.1,0,0.1
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py heston SPY --min-dte 7 --max-dte 90 --with-gex
```

Add `--format json` for indented output. A full `gex` run takes ~20s (fetch is paced); pass `--refresh` to bypass the 120s in-memory cache.

Index proxies supported automatically: `SPX` (via `SPY` x10), `NDX`/`NDQ` (via `QQQ` x40), `VIX` (via `VIXY`).

## MCP Server (Zero-Dependency Stdio)

Register `__HOME__/skills_bot_ai/alpaca_options_mcp.py`.
Tools: `alpaca_options_full_analysis`, `alpaca_options_gex`, `alpaca_options_iv_skew`, `alpaca_options_term_surface`, `alpaca_options_essvi`, `alpaca_options_heston`.

## Interpretation & Epistemic Guardrails

- **Provenance**: Check `provenance.feed` (`indicative` quotes are delayed/modified, not executable OPRA) and `provenance.spot_timestamp` vs `quote_newest`.
- **GEX**: Call-positive / put-negative BSM convention in **USD per 1% spot move**—model exposure, **not** observed dealer inventory. `max_pain` is `null` for multi-expiry scopes.
- **IV Skew**: `rr_25d_vol_pts = IV(25Δ Put) - IV(25Δ Call)` (positive = downside put skew). `bf_25d_vol_pts` measures wing convexity vs ATM.
- **3D Term Surface**: `term_slope_vol_pts = far_atm_iv - near_atm_iv` (`contango` > +0.5, `backwardation` < -0.5). Report `calendar_arb_violations`.
- **eSSVI**: Enforces monotonic $\theta_t$ (calendar-free) and $\eta(1+|\rho|) \le 2$ (butterfly-free). Check `rmse_iv_bps` and both `*_arb_free` flags.
- **Heston**: Report `rmse_iv_bps`, `feller_satisfied` ($2\kappa\theta > \xi^2$), spot-vol correlation `rho`, and vol-of-vol `xi`. Do not report failed fits as valid.
