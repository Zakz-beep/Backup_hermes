---
name: yfinance-ohlcv
description: Token-efficient Yahoo Finance OHLCV bars, 20d/60d annualized realized volatility, drawdown, and multi-ticker quotes for US stocks, ETFs, indices, FX, and crypto.
---

# Yahoo Finance OHLCV & Realized Vol Skill

Fast, zero-yfinance-dependency CLI (`tools/yfinance_cli.py`) using Yahoo Chart v8 JSON.

## Quick Commands (Hermes Terminal)

```bash
# 1. OHLCV bars + 20d/60d annualized realized volatility + drawdown
cd __HOME__/skills_bot_ai && .venv/bin/python tools/yfinance_cli.py ohlcv SPY --range 3mo --interval 1d --tail 15

# 2. Fast multi-ticker quote snapshot
cd __HOME__/skills_bot_ai && .venv/bin/python tools/yfinance_cli.py quote SPY,QQQ,NVDA,^VIX,BTC-USD
```

## Guardrails
- Compare `rv_20_ann_pct` / `rv_60_ann_pct` against Alpaca `atm_iv_pct` to evaluate Variance Risk Premium (VRP).
- Never forward-fill or fabricate missing market-holiday sessions.
- **Never publish `quote.chg_pct`.** Its `prev_close` can lag by several sessions, so the printed
  percentage is a multi-session move wearing a one-day label — and the magnitude itself can be
  genuinely right (a VIX print of −31% was a real five-session collapse, not a 24h move; a +10.4%
  equity print came with bars that moved +0.03%). Do not dismiss the number as impossible and do not
  repeat it as daily: compute change from `ohlcv` closes and state the horizon.
- **`--range` accepts `5y`, `10y`, `15y`, `max`** even though `--help` only advertises up to `2y`; it
  passes straight through to the Yahoo chart API. Use `15y` for multi-regime backtests and cache the
  result to CSV rather than re-fetching per question.
- **Bond ETFs need `adjclose`.** Dividends are most of their total return, so a price-only series
  understates carry and distorts any spread between two bond ETFs.
