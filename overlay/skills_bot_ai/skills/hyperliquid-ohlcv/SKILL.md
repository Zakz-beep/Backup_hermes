---
name: hyperliquid-ohlcv
description: Read-only Hyperliquid perp/spot OHLCV candles, funding rates (hourly & APR), open interest, 24h volume, and L2 orderbook via public Info API. Supports native perps (BTC, ETH, SOL) and HIP-3 (xyz:TSLA).
---

# Hyperliquid OHLCV & Market Data Skill

Public, zero-API-key, read-only Hyperliquid Info API CLI (`tools/hyperliquid_cli.py`).

## Quick Commands (Hermes Terminal)

Run from the toolkit root with its venv — `cd __HOME__/skills_bot_ai && .venv/bin/python tools/hyperliquid_cli.py …`. Same directory as the Alpaca toolkit; do not hunt for a Windows path.

```bash
# 1. OHLCV candles + realized volatility summary
cd __HOME__/skills_bot_ai && .venv/bin/python tools/hyperliquid_cli.py candles 'xyz:TSLA' --interval 1h --limit 240 --tail 240

# 2. Top markets (mark price, 24h %, funding APR, OI, 24h volume)
cd __HOME__/skills_bot_ai && .venv/bin/python tools/hyperliquid_cli.py markets --top 20 --sort volume

# 3. Funding rate history & annualized APR
cd __HOME__/skills_bot_ai && .venv/bin/python tools/hyperliquid_cli.py funding 'xyz:TSLA' --limit 48

# 4. L2 Orderbook snapshot (spread bps + depth imbalance)
cd __HOME__/skills_bot_ai && .venv/bin/python tools/hyperliquid_cli.py book 'xyz:TSLA' --depth 12
```

- `--limit` caps the fetch window, `--tail` caps how many candles are **returned** (default 12). Set both to the same number — leave `--tail` at default and you silently analyse the last 12 bars while reporting them as the full range.
- Quote `xyz:` tickers in the shell; the colon breaks unquoted argument parsing.
- Each call is one ~1s HTTP round trip. Pull 1h + 4h + 1d + funding + book in one batch, write each JSON to scratch, then compute in Python from the files — never re-fetch per question.

## Price Action Read

For "lihat price action X" / "what is X doing": follow `references/price-action-playbook.md` (multi-timeframe pull → cash cross-check → value area → level map with confirm/invalidate triggers).

For the chart, run `scripts/svg_candles.py` on the saved candles JSON — it already carries the palette, level lines, axis stride and the cairosvg conversion. Do not hand-roll the SVG: a hand-built copy drifts from the palette, re-introduces the label-collision bugs the script already solves, and skips the `vision_analyze` check before sending. If `cairosvg` is missing in the interpreter you invoke, install it there (`-m pip install cairosvg`); the project `.venv` does not ship it, the Hermes tools python does.

## Conventions & Guardrails
- **HIP-3 tickers**: Keep canonical prefix (e.g. `xyz:TSLA`, not `TSLAUSDT.P`).
- **HIP-3 perps are 24/7 synthetic wrappers on an equity.** Off-hours candles are thin (weekend bars routinely run ~1/6 the volume of a RTH bar) and the mark drifts from the cash close. Anything you derive from off-hours bars — annualized RV, breakouts, "overnight strength" — is a hypothesis, not a signal; say so and prefer the cash-session bars.
- **Funding**: Settled hourly; `funding_apr_pct = rate * 24 * 365 * 100`.
- **Read-only**: Never place orders or infer aggressor trade flow from OHLCV candles.
