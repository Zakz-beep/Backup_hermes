# Reading a 3D term surface and stating a conclusion

Use when the user asks "lihat bentuk surface-nya" / "3d term" and expects a verdict, not a
matrix dump. The data is `term_surface` from `analyze` or `surface`: `k_grid`, `iv_matrix_pct`
(rows = expiries), `term_structure` (dte, atm_iv_pct, atm_total_var), `term_summary`.

## Procedure

1. **Build the ATM term table first**: `dte | atm_iv_pct | atm_total_var` per expiry. Everything
   else is read off this spine.
2. **Check monotonicity of `atm_total_var`.** It must rise with DTE. Ties (two adjacent expiries
   with the same total variance) are exactly what the tool counts as `calendar_arb_violations` —
   there is no roll yield between them.
3. **Compute the wing premium per expiry**: `IV(k = -0.05, +0.05, ±0.10) - ATM` for that expiry.
   The shape is in these deltas, not in the raw matrix. Skip cells that are `null`; never
   interpolate to fill a hole.
4. **Classify the shape** against the taxonomy below, then say it in one sentence.
5. **Attach the defects** before the conclusion: quote count vs matrix size, `calendar_arb_violations`,
   eSSVI `rmse_iv_bps`, and whether `eta(1+|rho|)` is pressed against the butterfly bound of 2.

## Shape taxonomy

- **U / smile** — both wings rise symmetrically away from ATM and the rise grows as DTE shortens.
  Normal demand for protection plus event uncertainty; no directional message.
- **Shoulder** — one expiry's wing blows far above its neighbours (e.g. call wing ~10 vol over ATM
  while the expiry either side shows +4). That is a **dated event**, not a regime: the market is
  paying up for one specific expiry. Name it as such and offer to check the macro calendar for
  that date rather than inventing a cause.
- **Boot** — ATM at the long end is the *lowest* on the curve while both wings stay fat. That is
  convexity premium (uncertainty about both tails), not fear of one direction.
- **Double hump (front high → mid low → back high)** — check coverage before dismissing it. When every
  expiry in the trough carries real ATM quotes and each peak has neighbouring expiries agreeing with
  it, it is **two dated event clusters separated by a quiet stretch** — say which dates and which one
  the near expiry is paying for. Reserve "W-shape comes from quote coverage" for the case where the
  trough cells are `null` or single-quote.
- **Front spike (1–4 DTE)** — an expiry-day print (a 1-DTE 16% against a 4-DTE 10.5%). Exclude it
  from the slope story and label it plumbing.

## Rules that keep the conclusion honest

- Quote the **shape word plus the number that justifies it** ("shoulder: call wing 24.5 vs ATM 13.9").
  A shape adjective alone is not an analysis.
- **Low ATM with fat wings is not calm.** It means the market prices a wide distribution without
  a directional lean; say that instead of "vol is cheap".
- **eSSVI `eta` near 2 is a warning, not a badge.** `eta(1+|rho|)` at ~1.98 means the model is
  pushed to the butterfly constraint to reach the wings; wing prices outside the quoted k-range
  are extrapolation.
- **Snapshots during US hours move.** State the snapshot time next to the conclusion; a surface
  read at 10:00 ET is a different object from the same file at 15:00 ET.

## Naming the event behind a hump

A peak without a dated cause is a data defect, not a signal. Look it up instead of hedging.

1. The release watcher keeps forward calendar files at `~/.hermes/cache/macro_release/day_YYYY-MM-DD.json`
   (roughly a week ahead). Rows are `{gmt, country, eventName, actual, consensus, previous, description}`
   and carry **no impact field** — filter `country == "United States"` and match `eventName` yourself
   against `CPI|PPI|FOMC|Fed Interest Rate Decision|Interest Rate Projection|Nonfarm|Retail Sales|PCE|GDP|ISM|JOLTS|Michigan`.
2. Convert `dte` to calendar dates and quote both sides: "peak at 7d = FOMC (6d) + CPI (7d)". Note the
   direction of the events inside the expiry — an expiry that dies *before* the release does not carry it.
3. **Price the incremental event.** When two adjacent expiries bracket consecutive events, the IV
   difference is what the market charges for the second one. An extra event for under ~0.25 vol pts is
   nearly free: name the expiry to buy instead of saying "buy the event".

## Check implied against realized before calling anything cheap

- Compute realized vol from Alpaca daily bars with the same `.env` keys:
  `σ = stdev(log returns) × √252` over 10/20/30d. Quote the comparison — "27d ATM 14.9% against 30d
  realized 26.6%" is the finding; an IV number alone is not.
- **Verify one near-ATM contract by hand** before trusting a surface: BSM price at the quoted IV against
  the bid/ask mid. Within a few cents means the IV is real; off by dollars means the chain is stale and
  every number downstream is unusable.
- A 10d realized print is noisy — two or three large sessions move it several vol points. Anchor on 30d
  and say the sample is short.

## Turning the shape into "areas to monitor"

When the user asks what to watch on the term structure, do not list expiries — list the **segments and
the number that would have to change**. Compute `dIV/dday` between every adjacent expiry pair, then name:

1. **Steepest ramp** (the largest positive `dIV/dday`) — where event anticipation is being built. If it
   flattens, the market is dismissing the event; quote the flat value as the trigger.
2. **Plateau peak** — and the **spread between the two expiries bracketing consecutive events**. The
   spread *is* the price of the second event; widening past ~0.5 vol pts means it is being repriced as a
   separate risk.
3. **Steepest cliff** (largest negative `dIV/dday`) — the post-event crush. If the far side of the cliff
   holds well above its normal level, the market expects follow-through risk after the event.
4. **The arb pair** — quantify it (below), never just cite the count.
5. **The back-end rise** — where the next event cluster starts being priced; name the level at which it
   would signal a repricing.

Meta-monitor to state every time: **the first expiry whose IV crosses realized vol.** While every expiry
sits below realized, vol is cheap across the whole curve; that crossing is the actual regime signal, far
more informative than any single spread.

## Quantifying a calendar-arb violation instead of counting it

`calendar_arb_violations` tells you one exists; solve for which pair and by how much. Total variance
`tv = IV² × T` must be non-decreasing in T. Where it falls from `tv_prev` at `T_prev` to `tv_next` at
`T_next`, the later expiry is under-priced; its floor is

```
IV_min = sqrt(tv_prev / T_next)
```

Quote the gap in vol points ("31 Dec needs ≥ 15.16%, quoted 14.88% → ~0.3 vol pt too cheap"). At that
size it is a coherence check, not a trade; say so, and note the direction of the implied calendar spread
only if the user asks. Refuse to calibrate eSSVI off a curve that carries a violation without a haircut.

## Rendering the surface

- Set the mesh z-scale from the **maximum IV in the matrix**, not the typical one
  (`zs ≈ available_height / max_iv`). Scaling to the average clips the put wing off the top of the
  canvas and the chart silently misreads as a flat surface.
- Stagger labels of adjacent event lines — one above the plot band, one below. Two dashed lines one
  expiry apart otherwise print on top of each other.

- If more than ~40% of `iv_matrix_pct` is `null`, a quad mesh renders as broken shards and costs a
  re-render. Draw **the quoted points only** (filled circles coloured by IV, thin stems down to a
  base plane, faint floor grid) and label the panel "titik = quote nyata, bukan interpolasi".
- 2D companion panels that survive sparse data better than a mesh: smile cross-sections for 3–4
  expiries on shared axes, plus the ATM term curve with the slope and arb count under it.
- Re-check every render with `vision_analyze` before sending (see `chart-dashboard.md` for the
  rasterizer and the XML-escaping pitfalls).
