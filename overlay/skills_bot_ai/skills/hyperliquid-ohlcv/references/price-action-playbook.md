# Price Action Read — Procedure

Goal: answer "look at price action on X" with numbers the user can act on, not adjectives.
Proven on `xyz:TSLA` (HIP-3 equity perp) cross-checked against NASDAQ cash TSLA.

## 1. Scope before fetching

- Is the ticker a native perp (`BTC`) or HIP-3 (`xyz:TSLA`)? HIP-3 = 24/7 synthetic wrapper on an equity → cash cross-check is mandatory, and weekend bars are noise.
- Pick three timeframes: 1h (structure you trade), 4h (swing), 1d (context/extension). 240/120/90 bars is a good default.

## 2. Batch the pull, cache to files

```bash
cd __HOME__/skills_bot_ai && P=.venv/bin/python && C=tools/hyperliquid_cli.py
$P $C candles 'xyz:TSLA' --interval 1h --limit 240 --tail 240 > $W/1h.json
$P $C candles 'xyz:TSLA' --interval 4h --limit 120 --tail 120 > $W/4h.json
$P $C candles 'xyz:TSLA' --interval 1d --limit 90  --tail 90  > $W/1d.json
$P $C funding 'xyz:TSLA' --limit 48 > $W/fund.json
$P $C book    'xyz:TSLA' --depth 12 > $W/book.json
```

Candles live under `candles_tail`. Always pass `--tail` equal to `--limit`.

## 3. Cross-check the cash leg

```bash
$P tools/yfinance_cli.py ohlcv TSLA --range 1mo --interval 1d --tail 8
```

- Compare `book.mid` against the cash last close → basis in %. Roughly ±0.3% is normal carry; beyond ±1% find the reason (halt, dividend, funding squeeze) before writing a single line of analysis.
- The `quote` subcommand's `prev_close` can lag by more than one session and produce a nonsense `chg_pct` (a real print showed +10.4% where the daily bars showed +0.03%). Never report `quote.chg_pct` — compute change from `ohlcv` bar closes.
- Yahoo `prev_close`/session dates are US-session; the perp's daily bar closes at 00:00 UTC (19:00 ET). Never compare a perp daily close to a cash close as if they were the same instant.

## 4. Compute from the cached JSON (Python, not by eye)

Minimum set, all vectorisable in one `execute_code` pass:

- ATR(14) per timeframe, both points and % of spot — sets stop distance and "normal day".
- RSI(14) per timeframe. Divergence between TFs is the story: 1h neutral + 1d >70 = trend intact but extended.
- Anchored VWAP over the window → distance in %. >7% above VWAP means chasing.
- Volume profile over the window (distribute each bar's volume across its high–low, 40 bins): POC, VAH, VAL at 70% value area. Price pinned at VAH = breakout/rejection decision zone; price 10% above the 90-day VAH = extended.
- Swing highs/lows via fractal k=3 on 4h — these become the level map.
- Volume per bar split weekday vs weekend, and average volume by UTC hour. The busiest hours identify the cash open (14:00–15:00 UTC ≈ 09:30–10:30 ET); use them to judge whether a move had real participation.

## 5. Intraday anatomy

Convert bars to ET and walk the last cash session hour by hour:
- Was the high rejected on the closing hour? A 3+ point fade from the high into 16:00 ET is distribution, not strength.
- Did the perp keep climbing after the cash close on a fraction of the volume? Then the "strength" is thin liquidity and often fades at the next open — label it as such instead of calling it continuation.
- Report where spot sits in the prior session range as a percentile ("82% of the Dec-02 range").

## 6. Level map and triggers

Give 2–4 resistance and 2–4 support levels, each with a provenance (session high, swing low, VAH, round number), then a two-line decision rule:

- Break-and-hold above X with US-session volume → target Y.
- Fail at X and close below Z → higher-probability retest of W.

Never leave the user with levels but no invalidation.

## 7. Output shape this user wants

Casual Indonesian, concrete numbers everywhere, bullets not tables, headers by topic. Order: snapshot (price, spread, basis, funding) → structure (chain the higher highs/lows) → momentum and vol → value area → last-session detail → level map → confirm/invalidate → data caveats. Close with one concrete offer (other timeframe, cross-asset context, or an alert).

## 8. Guardrails

- State provenance every time: feed name, whether the perp is 24/7 synthetic, spot timestamp vs quote timestamp.
- OHLCV gives no aggressor flow. The only positioning proxies are funding APR, OI, and book depth imbalance — label them as proxies.
- Annualized RV computed from thin off-hours bars is inflated; quote both the number and the bias, or quote the cash-session RV instead.

## 9. Chart

`scripts/svg_candles.py` builds the PNG from the saved candles JSON (dark theme, volume subpane, level lines). Send it with `MEDIA:/abs/path.png`. Verify with `vision_analyze` before sending — a silently clipped axis label is worse than no chart.
