---
name: macro-economic-calendar
description: Cross-asset macro regime snapshot for AI agents (VIX vol regime, US 10Y vs 3M yield spread, DXY, SPY, TLT, GLD, WTI Crude, BTC-USD) in a single compact JSON call.
---

# Macro Regime Snapshot Skill

Single-call cross-asset macro regime CLI (`tools/macro_cli.py`).

## Quick Command (Hermes Terminal)

```bash
cd __HOME__/skills_bot_ai && .venv/bin/python tools/macro_cli.py
```

## Scheduled Releases & Alerting

The snapshot above is regime context, not a release feed. For "remind me before CPI / tell me the moment NFP prints", follow `references/release-alerting.md` — source choice (Nasdaq day API vs ForexFactory), the clock-gating rule that stops alerts announcing unpublished numbers, impact classification, and reminder tiers. Working watcher: `tools/macro_release_watch.py`.

## Outputs & Guardrails
- `regime.vol_regime`: `low_vol` (`VIX < 15`), `normal` (`15 <= VIX < 22`), `elevated` (`VIX >= 22`).
- `regime.us_10y_3m_spread_pct` & `curve_state`: `inverted` when `^TNX - ^IRX < 0`.
- Descriptive market context only; not causal macro event forecasting.
- **`assets[].chg_pct` is not a one-day move.** It is computed against Yahoo's `prev_close`, which can lag several sessions — a real VIX print of −31% was a 5-session collapse carrying a 1-day label, and `^VIX` `prev_close` had pointed at a close four sessions back. Never quote it as "hari ini"; when the magnitude matters, recompute from `yfinance_cli.py ohlcv SYM --range 1mo --interval 1d --tail 5` closes.
- **Check the bar series before calling a number impossible.** A quote-derived move that looks absurd is usually the right magnitude with the wrong horizon; correcting the label beats accusing the feed, and a public retraction costs more than one extra lookup.
- **`^VIX` realized vol is meaningless** (`rv_20_ann_pct` comes back in the hundreds of percent): it is a volatility index, not an asset. Skip it in any RV comparison.
