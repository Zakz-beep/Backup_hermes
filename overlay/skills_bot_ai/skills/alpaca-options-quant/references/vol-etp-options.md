# Reading options on volatility ETPs (VXX, VIXY, UVXY)

These are ETNs holding **short-dated VIX futures**, not equity. Every rule below exists because
the equity reflex gives the wrong answer here.

## Skew is inverted, and that is not a bullish signal

- On an equity, `rr_25d_vol_pts > 0` means puts cost more (downside fear). On a vol ETP the sign flips:
  25Δ **calls** carry the premium because the expensive scenario is a vol spike, not a decline.
  A reading like −26.5 means calls are ~26 vol points above puts — that is demand for spike protection,
  **not** a forecast that VXX rallies. Never translate a negative RR25 here into an equity direction.
- Do not compare its RR25 to an equity RR25 directly. ATM IV sits near 80% as a baseline, so normalise
  (`rr_25d / atm_iv`) before saying "steep" or "flat".

## Roll decay is a structural short

- Holding VXX long loses even when VIX is unchanged: the ETN rolls expiring futures into the next
  contract, and in contango that roll is a continuous cost. Say this whenever a long hold is implied by
  the level map — the position pays the instrument's decay **and** an 80% IV entry.
- VXX trades a fraction of a point **below** VIX (it tracks futures, VIX is a 30-day variance swap rate),
  and VIX itself is not tradable. Quote the pair, never treat VXX as "the VIX price".

## Level reading that works on these names

- All four anchors frequently collapse onto **one strike**: max pain, call wall, put wall and a round
  number landing together is a pin, and it dominates every other level in the map. Lead with it.
- ATR is huge relative to price (a 20 handle ETP with ATR 2.5 is a 12% daily range), so round numbers
  and prior highs/lows outrank ATR-derived bands, the reverse of the equity ordering.
- Term structure in stress is **backwardation** (near IV above far IV). That is a stress premium, not a
  mispricing to fade.
- The GEX sign flips around easily because open interest is thin; before quoting a regime, check
  `eligible_contracts` and treat sub-~200-contract chains as direction-only (see the depth gate in
  `SKILL.md`).
