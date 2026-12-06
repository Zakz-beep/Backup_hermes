---
name: ticker-level-map
description: "Multi-method key levels + armed price alerts for any ticker."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [levels, gex, hyperliquid, alerts, cron]
    related_skills: [alpaca-options-quant, hyperliquid-ohlcv, svg-dashboard-rendering]
---

# ticker-level-map

One command turns a ticker into a compact, confluence-ranked level map; a second arms
price alerts that a cron pushes to Telegram. Built for subagents: small output, one
fetch per venue, no prose.

## When to Use

- "key level untuk <TICKER>", "mapping level", "di mana support/resistance"
- before sizing any entry, to know where dealer gamma and prior structure sit
- when the user wants to be pinged if a level breaks

## Commands

```bash
cd __HOME__/skills_bot_ai
.venv/bin/python tools/ticker_level_map.py AMD                 # compact JSON (~1.2 KB, ~14 s)
.venv/bin/python tools/ticker_level_map.py QQQ --format json  # indented, for debugging
.venv/bin/python tools/ticker_level_map.py NVDA --no-options  # skip Alpaca (faster, no creds)
.venv/bin/python tools/ticker_level_map.py AMD --register     # + arm top-3 levels each side
.venv/bin/python tools/ticker_level_map.py AMD --iv           # + IV-surface levels (delta/straddle/vol walls/max pain)
.venv/bin/python tools/iv_levels.py AMD --spot 462.34         # IV levels only, re-anchored to live price
.venv/bin/python tools/level_alert.py --list                  # show watchlist
.venv/bin/python tools/level_alert.py --reset                 # re-arm every level
```

## What it does

1. **Price source**: if `xyz:<SYM>` exists on Hyperliquid HIP-3 (`meta` with `dex=xyz`), use the
   24/7 perp (freshest, plus L2 book imbalance/spread). Otherwise daily bars in this fallback order:
   **Alpaca IEX** (`data.alpaca.markets/v2/stocks/<SYM>/bars`, keys already in `.env`) → **Stooq CSV**
   (`https://stooq.com/q/d/l/?s=<sym>.us&i=d`, no auth, generous limits) → **Yahoo** last, 10-min disk
   cache. Keep a working source first: on a fresh VPS IP Yahoo answers 429 to nearly every call, so a
   Yahoo-first order means the level map fails before it computes anything.
2. **Options**: one `analyze_all()` call to Alpaca → GEX summary, top strikes, 25Δ skew, term slope.
3. **Levels** from: GEX flip/walls/strikes, volume profile POC/VAH/VAL (60d), swing highs/lows,
   prior bar high/low, ATR14 band, IV 1σ envelope (1d/1w/1m, **anchored at live spot**), round numbers.
4. **Confluence**: levels within 0.5% collapse into one cluster; `score` = distinct methods.
   Output keeps the nearest N per side, sorted by distance.
5. **`--register`** writes the top 3 per side into `~/.hermes/cache/levels/watchlist.json`.

## Visual deliverable

When the user wants the map to look at rather than read, render a horizontal level ladder: price on
the x-axis, one row per level with its `score` as weight, a solid vertical line for spot, dashed lines
for the gamma flip and both walls, and a footer strip of net GEX / ATM IV / RR25 / term slope /
POC-VAH-VAL. Build the SVG by hand and rasterise with `cairosvg` (see `svg-dashboard-rendering`), then
check it with `vision_analyze` before sending — overlapping price labels are the usual defect.

## Alert pipeline

`~/.hermes/scripts/level_watch.sh` → cron job **Level Alert** (`63eaa98d08b0`, every 5 min,
monitor mode). Prints `NO_LEVEL_HIT` while nothing crosses, so the agent stays asleep; emits
JSON on a cross, then that level is marked `triggered` and never fires twice until `--reset`.

**Arming "break OR bounce" at one price.** Do not add `below` and `above` at the same level — the side
the price is already on triggers on the next tick and the alert is noise. Arm the `below` side at the
level (the break) and the `above` side at the **level that was just lost** (the reclaim). Before
adding, list the watchlist and skip any pair whose `side` matches at the same price; levels already
`triggered` stay silent, so a fresh arm needs `--reset` or a new level.

## Scenario map (what the user asks for next)

After a level map the request is usually "skenario minggu depan beserta key level". Deliver exactly three
paths, each with a **hard trigger taken from the map**, a target ladder, and one invalidation line:

**Frame the map before branching.** Compare `profile.val` / `profile.vah` against spot: inside the value
area this is a range story; **below VAL the value has broken** and the honest frame is "bounce inside a
broken range, POC is the target, not a new high"; above VAH is the mirror image. Using in-range language
while price sits outside the value area is the fastest way to make a map read as wishful.

**Lead with the dominant cluster when one level dwarfs the rest.** If a single cluster's `score` is two or
more above everything else on that side, and it also coincides with max pain for the nearest monthly, say
that level first and treat it as the decision line rather than burying it in a ladder. Then state the
three facts that change how it behaves: is spot above or below it, does the **gamma flip** agree with it,
and is front IV in backwardation (a violent move already priced). A dominant level sitting on the amplified
side of the flip is a break-and-accelerate line; the same level above the flip is a pin.

- **Reclaim / upside** — trigger = close beyond the highest-scoring resistance cluster, then the next
  cluster as the first target, the wall as the magnet.
- **Chop** — the two clusters that bracket spot, plus the reason it is plausible (max pain above, put
  wall below, implied daily move versus ATR).
- **Breakdown** — trigger = close below the strongest support cluster, then each support in order until
  the next multi-method floor.

Then overlay the calendar: name the dated events inside the window and say which path each outcome would
select. Close with what would change the *weights* (skew re-pricing, flip migration, IV versus realized)
and with any data caveat that would invalidate the map.

**Weights are conditions, not percentages.** Do not label a path "60% likely" unless a model actually
produced that number; rank the paths by what would have to change for each, and say which one current
positioning favours. An invented probability is the single easiest way to make the whole map untrustworthy.

## Guardrails that matter

- **Never quote the option-implied spot as the live price.** Unusable feeds leave `options.spot`
  days stale (AMD 493.14 vs perp 462). Always read `spot` + `source.venue`.
- **GEX strike lists are per-strike OI, not support/resistance laws.** A high score (GEX + prior
  low + round number) is a tendency, not a guarantee. A 5x–7x cluster is the single most defended price
  on the map, not a floor that cannot break — name the side of the gamma flip it sits on, because that
  decides whether a break gets absorbed or accelerated.
- **IV 1σ levels must be re-anchored** to the live spot; the CLI computes them from its own snapshot spot.
- **A HIP-3 ticker is not the ETF it resembles.** `xyz:GOLD` and `xyz:SILVER` are USD/oz commodity
  perps; GLD and SLV are fractional-ounce trusts (GLD ≈ spot/10.85, SLV ≈ spot/1.11 at current
  pricing), so their prices land an order of magnitude apart. GLD, SLV, USO, QQQ and SPY have **no**
  HIP-3 listing, so they must be mapped from Alpaca/Stooq bars — use the perp only as a 24/7
  cross-check and never as the ETF's `spot`. If the ratio GLD×10.85 ÷ `xyz:GOLD` is far from 1, one of
  the two feeds is wrong; say so instead of quoting both as if they agreed.
- **Yahoo is the last resort, not the default.** Bars come from Alpaca → Stooq → Yahoo and are cached
  10 min on disk; don't loop the tool per ticker manually.
- **Consume the JSON by its real keys**: each level is `{px, score, how}` inside `resistance`/`support`.
  Reading `price` or `methods` raises `KeyError`. `how` holds the method tags, `score` the confluence count.
- **`--iv` tags are prefixed `IV:`** (`IV:call25D`, `IV:put40D`, `IV:MaxPain`, `IV:putIVxOI`) and the
  separate `iv` block carries the smile fit for the nearest expiry — max pain there is single-expiry, not chain-wide.
- **HIP-3 candlesticks need `startTime`/`endTime`** — a bare `limit` returns a non-JSON error.
- If `options.error` is present the map still works (structure levels only) — say so instead of
  presenting a partial map as complete.
