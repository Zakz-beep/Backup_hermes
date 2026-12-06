---
name: credit-spread-regime
description: "HYG/LQD credit regime gauge: CAI z-band and 63d return tilt."
---

# Credit Spread Regime (HYG/LQD)

Read-only regime gauge built on the total-return ratio of high-yield (HYG) vs investment-grade (LQD) credit. Fetches HYG, LQD, SPY, IEF daily bars from Yahoo chart v8, caches 12h under `~/.hermes/cache/credit_spread/`.

## Commands

```bash
cd __HOME__/skills_bot_ai && .venv/bin/python tools/credit_spread_cli.py                # compact JSON
cd __HOME__/skills_bot_ai && .venv/bin/python tools/credit_spread_cli.py --format json    # indented
cd __HOME__/skills_bot_ai && .venv/bin/python tools/credit_spread_cli.py --backtest       # + equity stats
cd __HOME__/skills_bot_ai && .venv/bin/python tools/credit_spread_cli.py --range 10y --no-cache
```

Runtime ~3s warm cache, ~20s cold, but Yahoo can stall: a run has taken ~160s with a warm cache. Give any wrapper (cron prompt, `timeout`) at least 180s before declaring failure, and retry with `--no-cache` rather than reporting a stale read as fresh.

## Scheduling

A cron job already exists — **`36a4e7d78754` "Credit Spread Regime 09:00 WIB"**, `0 9 * * 1-5` Asia/Jakarta, delivered to the origin chat, weekday-only because the underlying bond ETFs do not trade weekends. Check `hermes cron list` before creating another; update this job instead of adding a duplicate.

## Method

Any change to the parameters must go through the `quant-param-lab` skill's `statistical-validation` reference. The numbers below were produced with Newey-West OLS, non-overlapping permutation tests, subperiod splits and DM tests; a fresh grid search without that discipline will "discover" a much better Sharpe that does not exist.

## Parameters That Survived Testing

- **Ratio**: `HYG.adjclose / LQD.adjclose` (total return — price-only is wrong for bond ETFs, dividends are most of the carry).
- **z lookbacks**: 20 / 60 / 120 blended by simple mean. Pairwise z correlations 0.60–0.88, so the blend is not redundant but also not over-parameterised.
- **Bands**: `CAPITULATION` < −2 · `STRESS` −2..−1 · `NEUTRAL` −1..1 · `COMPLACENT` 1..2 · `EUPHORIA` > 2. Day counts 2012-2026: 141 / 488 / 1996 / 917 / 189.
- **Trading rule (if used at all)**: long SPY when CAI < −1, flat when CAI > 0, 2 bps per side.

## What the Evidence Actually Says

- **63d horizon is the only defensible one.** Newey-West OLS of forward SPY returns on CAI z: h=63 b=−0.0094, t=−2.56, p=0.010. Binary split: z<−1 → +5.38% next quarter vs z>1 → +2.45% (+2.93pp, NW t=2.56).
- **h=21 is NOT significant** (t=−1.44, p=0.15) and **h=5 is marginal** (t=−2.25, p=0.023, economic size ~0.5pp). Do not pitch this as a swing or intraday signal.
- **Forward 63d return is monotone across bands**: CAPIT +6.9% (n=14) → STRESS +4.9% → NEUT-LO +4.3% → NEUT-HI +3.3% → COMPL +2.5% → EUPH +2.1%.
- **The overlay does not beat buy & hold on Sharpe**: 0.66 vs 0.90, CAGR 7.2% vs 14.6%, maxDD −29% vs −34%, exposure 29%. It wins only 2022-2026 (0.85 vs 0.68) and loses 2012-2016 (0.70 vs 1.13) and 2017-2021 (0.54 vs 0.99). Unstable across subperiods → treat as a tilt/confluence input, never a standalone system.
- **Credit is coincident, not leading**: corr(ΔCAI, same-day SPY return) = +0.44; all lags ±2..±10 are ≈0. Pure lead-lag forecasting from this spread does not exist.
- **No drawdown warning**: CAI 20d before 7 drawdowns >10% ranged −0.89..+0.25, i.e. no information.
- **Failed variants** (do not resurrect): vol forecasting with CAI z (OOS worse than trailing RV, DM t=+1.99 against), credit divergence filter (Welch p=0.95), long HYG on stress (Sharpe 0.54 vs 0.60 B&H), HY-IEF and HY-IG spread trades (Sharpe 0.28–0.45, no better than carry).

## Interpretation Guardrails

- Report the **band and percentile**, not just z. Percentile 0.35 in NEUTRAL is very different from 0.35 in EUPHORIA.
- Always state the **horizon** when quoting the edge: 63d, not "next week".
- `divergence: credit_lagging` (equity up 20d, credit down) is a **descriptive** flag, not a tested signal (Welch p=0.95).
- Data is Yahoo adjusted close, daily, US sessions only — no weekend/HIP-3 contamination, but dividends land in the series and inflate bond-ETF total return versus price.
- If the cache is stale and Yahoo fails, say so and skip — never fabricate a z-score.
