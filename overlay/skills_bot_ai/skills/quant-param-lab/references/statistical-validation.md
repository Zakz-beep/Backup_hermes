# Statistical validation checklist for parameter sweeps and signal backtests

Purpose: stop an in-sample sweep result from being reported as an edge. Every
section below is a step that killed or rescued a result in practice.

## 0. Cache the data once

Pull daily bars to CSV (one file per symbol, `adjclose` for total return), then
compute everything from the cache. Re-fetching per question turns a 20-second job
into a 3-minute one and invites inconsistent windows.

Use **total return** for income instruments: a price-only ratio of two bond ETFs
mismeasures the spread because dividends are most of the carry.

## 1. No lookahead, explicitly

Signal at close `t` trades the `t+1` return: `position.shift(1)`, never a shifted
price series. Apply costs on `position.diff().abs()` (2 bps is honest for liquid
ETFs, 3–5 for spreads).

## 2. Metrics that do not lie

- Report `sharpe`, `cagr`, `maxdd`, `expo` (share of days invested), and **hit rate
  on active days only** — including flat days as losses makes any selective
  strategy look broken.
- CAGR alone is not comparable when exposure differs. A 30%-exposure overlay with
  lower CAGR can still be the better risk-adjusted object; say both numbers.

## 3. Matched-exposure benchmark

Build `bench = market_return * active_days`. Comparing against same-day buy-and-hold
isolates selection; comparing against full-period buy-and-hold isolates
"did I avoid the bad days". Report which one you are claiming, and remember the
residual difference on active days is mostly transaction cost — do not present a
constant cost drag as timing alpha.

## 4. Overlapping windows → Newey-West or non-overlapping sampling

Forward returns over h>1 days overlap, so naive p-values are inflated. Two honest
routes:

- OLS of `fwd_h ~ a + b*z` with **NW lags = h−1**; report b, t, p.
- Sample every h-th observation and run a permutation test (10–20k shuffles).

Run both. If they disagree (they can: bucket composition shifts the estimate),
the finding is fragile — say so instead of quoting the friendlier number.

## 5. Bucket stability

Quintile/decile tables are informative but boundary-sensitive. Re-cut with a
different quantile count or with fixed z-thresholds; if the spread moves by more
than ~1pp, the effect is not stable.

## 6. Subperiod consistency

Report at least three eras plus one period excluding the single biggest event
(COVID-style crash+bounce). A rule that wins only in the most recent era and loses
in the earlier two is overfit to the newest regime — present it as "works now, not
stable", never as a system.

## 7. Multiplicity

- **Deflated Sharpe Ratio**: `sr0` from N trials, adjust for skew/kurtosis, report
  `P(SR>0)` after deflation. Count every config you actually evaluated, including
  the ones you discarded.
- **PBO via CSCV**: split the return matrix into S=10 contiguous blocks,
  C(10,5)=252 splits, rank the IS-best config in OOS. Drop zero-variance columns
  first or every rank comes back NaN.

## 8. Forecast-model comparisons

When two models (e.g. credit-adjusted vol vs trailing RV) are compared OOS, use the
Diebold-Mariano test on squared errors with h−1 lags. A model that improves
in-sample and loses OOS (DM t≈+2 against it) is dead; kill it explicitly so a
future session does not revive it.

## 9. Economic size vs p-value

A 5-day effect significant at p=0.023 but worth 0.4pp is noise, not a signal.
Quote the size first, the p-value second, and let the user see both.

## 10. Horizon is part of the claim

Test h ∈ {5, 21, 63, 126}. Patterns like "significant at 5 and 63 but not 21" mean
the estimate is unstable; a clean monotone ladder across bands at one horizon is
stronger than a single significant t-stat. Never generalise a 63-day result to
"daily signal".

## 11. What to hand the user

One paragraph of what survived, one paragraph of what died and why (name the
failed variants so they are not resurrected), and the reusable artifact (CLI +
skill) with the parameter values that were actually tested.
