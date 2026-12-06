# Bond ETF options — liquidity hierarchy and reading rules

Bond ETFs are not one options market. One name carries real quotes; the rest are
thin enough that their GEX/IV is direction-only. Run `analyze <SYM> --min-dte 0
--max-dte 90` and read `eligible_contracts` / `expiries_count` before anything else.

## Tiering (from `provenance.eligible_contracts`)

- **Tradable (~400+ contracts, 10+ expiries)** — TLT. Spreads and quotes are good
  enough to quote levels and to trade. This is the default vehicle for rate-vol work.
- **Direction-only (~100–150 contracts, 8–11 expiries)** — LQD, IEF, HYG. Enough
  strikes to see where OI sits, not enough to trust magnitudes or to size.
- **No market (<20 contracts, 1–2 expiries)** — JNK, AGG, SHY, EMB. Say "essentially
  no options market" and stop; do not compute skew or term from them.

When the user asks for "bond options" generically, lead with the tiering table in
prose (no pipe table on Telegram) and make clear only TLT is executable.

## How each metric degrades on a thin chain

- **GEX magnitude is meaningless, sign is not.** Dollar gamma scales with open
  interest, so a $76 ETF can print a multi-billion net GEX on ~100 contracts with
  65% of it parked on two adjacent strikes. That is structural hedging, not flow.
- **`gamma_flip` can be `null`** when no crossing exists across the quoted strikes.
  Report it as unavailable rather than implying "no flip possible".
- **Call/put walls collapse onto each other** (TLT printed call wall = put wall =
a round number). Treat that as a pin candidate at the round strike, and read the
  second and third strikes (`top_strikes`) for the real barriers.
- **Skew can be one-sided**: 25Δ call IV comes back `null` when no OTM call has a
  valid quote. Report `rr_25d_vol_pts: null` and describe only the put wing — never
  put a zero or a guess in its place.
- **Term surfaces fail with `{"error": ..., "status": 422}`** when <2 expiries have
  valid OTM quotes, and otherwise can come back W-shaped (front high, mid low, back
  high) purely from sparse expiries. Do not narrate a W-shape as a market signal.
- **`calendar_arb_violations > 0`** happens routinely on these chains because the
  front quote is a stale Friday print. Report the count and refuse to calibrate
  eSSVI from that curve without saying so.
- **Heston pegs.** `kappa` hitting 15.0 (TLT/LQD/IEF all did) means the optimiser
  ran out of room; with Feller also violated the parameters carry no information.

## Cross-asset reading rules

- Bond IV is *absolutely* low (TLT ~12%, LQD/IEF ~5–6%, HYG ~4%) versus SPY ~16%,
  QQQ ~23%, single-name vol 40%+. Do not call that "calm": 12% on a 20-year
  duration ETF is still roughly 0.75%/day of price movement.
- Compare skew **relative to ATM** (`rr_25d / atm_iv`). Investment-grade credit
  carries the priciest downside per unit of vol; TLT the cheapest. That is the
  actionable asymmetry when the user asks "which bond hedge is fairly priced".
- Equity-style regime labels still apply (negative gamma = dealers amplify), but on
  a 100-contract chain the label is a description of the OI book, not a prediction
  of tape behaviour.

## Reporting shape

1. Tiering + which name is actually tradable.
2. Per-name: spot, flip, walls (top three strikes with USD M), ATM IV, RR25,
   term slope — each with the depth caveat attached where it applies.
3. One cross-asset sentence on relative vol and relative skew.
4. Practical conclusion: which vehicle to use, and which to leave alone.
