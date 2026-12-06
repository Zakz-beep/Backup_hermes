---
name: alpaca-options-quant
description: Token-efficient Alpaca Options quantitative toolkit for AI agents (GEX, IV Skew, 3D Term Surface, eSSVI, Heston). Use for live options chain positioning, volatility surface modeling, skew/term-structure analysis, and arbitrage-free calibration via CLI or MCP.
---

# Alpaca Options Quant Skill

Fast, single-fetch quantitative toolkit at `__HOME__/skills_bot_ai` (venv: `.venv`, Python 3.14) using pure NumPy/SciPy (no QuantLib or external MCP SDK required).

## Credentials

Read from `.env`, `.env.alpaca`, or env vars: `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY`, `ALPACA_ACCOUNT_ENV` (paper|live), `ALPACA_OPTIONS_FEED` (indicative|opra), `ALPACA_STOCK_FEED` (iex|sip).
This user's keys live in `__HOME__/skills_bot_ai/.env` (mode 600, gitignored).

Keys usually arrive pasted into chat. Intake procedure:

1. Write `.env` through `os.open(path, O_WRONLY|O_CREAT|O_TRUNC, 0o600)` — never `echo`/heredoc into it, and never into memory.
2. Confirm `git -C __HOME__/skills_bot_ai check-ignore -v .env` matches before anything else; `.env*` is ignored but `.env.example` is not.
3. Verify with exactly one live call (`gex SPY --top 5`) and keep a couple of numbers from the response. Auth or feed problems surface there, not at the first real analysis.
4. Do not echo the key ID or secret back; say which file holds them and that the file is 600.
5. Keys pasted in plaintext chat are exposed: offer once to rotate them and to swap the values in `.env` afterwards.

`indicative` options feed + paper account is a valid combination — it returns delayed/modified quotes, so never present those numbers as executable.

## Quick Execution (CLI — Preferred for Terminal Agents like Hermes)

Run `analyze` first when you need multiple models—it fetches Alpaca **once** and returns compact JSON for all 5 models:

```bash
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py analyze SPY --min-dte 0 --max-dte 60
```

Individual subcommands:

```bash
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py gex SPY --top 8
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py skew SPY --dte 30
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py surface SPY
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py essvi SPY --eval-k -0.1,0,0.1
cd __HOME__/skills_bot_ai && .venv/bin/python alpaca_options_cli.py heston SPY --min-dte 7 --max-dte 90 --with-gex
```

Add `--format json` for indented output. A full `gex` run takes ~20s (fetch is paced); pass `--refresh` to bypass the 120s in-memory cache.

Index proxies supported automatically: `SPX` (via `SPY` x10), `NDX`/`NDQ` (via `QQQ` x40), `VIX` (via `VIXY`).

## MCP Server (Zero-Dependency Stdio)

Register `__HOME__/skills_bot_ai/alpaca_options_mcp.py`.
Tools: `alpaca_options_full_analysis`, `alpaca_options_gex`, `alpaca_options_iv_skew`, `alpaca_options_term_surface`, `alpaca_options_essvi`, `alpaca_options_heston`.

## Second-Order Greeks (vanna / charm / volga)

```bash
cd __HOME__/skills_bot_ai && .venv/bin/python tools/second_order_greeks.py AMD --iv-change -3.0
cd __HOME__/skills_bot_ai && .venv/bin/python tools/second_order_watch.py --symbols SPY,QQQ,AMD
```

`second_order_greeks.py` aggregates per-contract BSM second derivatives into dollar exposures: **GEX** (USD per 1% spot), **VEX** = vanna (USD delta per 1 vol pt), **CEX** = charm (USD delta per day), **VOGEX** = volga. It also emits the gamma flip (zero-crossing of the per-strike GEX profile, interpolated) and **acceleration zones** = strikes with the largest |dGEX/dK|, where hedging changes fastest per point of spot.

`second_order_watch.py` stores per-symbol state in `~/.hermes/cache/second_order/state.json` (plus a 30-day ATM-IV history) and alerts only on change: `vanna_flip`, `regime_flip`, `accel_enter`, `vanna_rally`. Cron job **Second-Order Alert** (`3511db6110dd`, every 15 min, monitor mode) pushes those to Telegram.

Rules:
- **Exclude 0DTE by default (`--min-dte 1`).** As T→0 ATM gamma blows up and a handful of 0DTE contracts can flip the sign of net GEX, so a snapshot including them reports the wrong regime. Only widen to 0DTE when the question is explicitly about the current session.
- **The gamma flip comes from `alpaca_options_cli.py gex` — full stop.** That tool uses the nearest per-strike zero crossing, linearly interpolated between adjacent strikes. A cumulative-sum crossing is not the flip (it walks into a far wing: a stock trading 448 came back with a flip at 310), and neither is a re-implementation inside a watcher. A second-order script carrying its own BSM reported a flip 6 points below the toolkit's for an entire session, and every alert derived from it was wrong. Anything that alerts, arms a level, or sizes a position must **consume** the toolkit's flip; the watcher may only compute vanna/charm/volga on top of it.
- **The flip level itself drifts between snapshots** as OI is added and expiries roll off — the same ticker moved 732 → 738 intraday with barely any price change. When a "regime flip" appears, compare how far the price moved with how far the flip moved: if the level travelled more than the price did, label it *level drift*, not a market event, and do not narrate a hedging regime change.
- **Deadband before calling a regime flip.** A 15-minute watcher re-reads the same line all session, so price wiggling across it fires a "regime change" every few minutes — one session produced ~12 flip alerts in an hour, half of them within 0.5 points of the level, and reading them as direction would have been pure whipsaw. Require the spot to sit at least ~0.25% of price (or ~0.2 × ATR) beyond the flip, or two consecutive closes, before naming a regime change; inside that band call it a pivot and say nothing. When a watcher does fire on a thin margin, report it as chop, not as a trend.
- **Sign convention**: call OI positive, put OI negative (dealer long calls / short puts). It is a positioning *model*, not observed inventory — never present it as fact.
- **Vanna rally** needs ΔIV: positive net vanna + falling IV = dealers must buy. Score = −sign(VEX) × ΔIV; `--iv-change` supplies it manually, the watch tool derives it from stored history (so it stays neutral on day one — do not read that silence as "no rally risk").
- **Charm is a daily drift force**: negative CEX means dealers must shed delta each day into expiry. When vanna and charm point opposite ways, say so instead of picking one.
- Cross-check absolute GEX against `alpaca_options_cli.py gex` — the second-order tool uses its own BSM (r=3%, no dividend), so levels differ by a few percent while the sign should agree.
- **Acceleration zones are where |dGEX/dK| peaks**, i.e. where hedging changes fastest per point of spot. A price sitting in a flat stretch between zones is why it looks stuck; quote the flanking zones, not just the nearest one.
- **Not true real-time**: Alpaca feed here is `indicative` (delayed snapshots). Vanna/charm move slowly so 5–15 min polling is adequate; tick-level would need an OPRA stream.

## Interpretation & Epistemic Guardrails

- **Provenance**: Check `provenance.feed` (`indicative` quotes are delayed/modified, not executable OPRA) and `provenance.spot_timestamp` vs `quote_newest`.
- **GEX**: Call-positive / put-negative BSM convention in **USD per 1% spot move**—model exposure, **not** observed dealer inventory. `max_pain` is `null` for multi-expiry scopes.
- **IV Skew**: `rr_25d_vol_pts = IV(25Δ Put) - IV(25Δ Call)` (positive = downside put skew). `bf_25d_vol_pts` measures wing convexity vs ATM.
- **3D Term Surface**: `term_slope_vol_pts = far_atm_iv - near_atm_iv` (`contango` > +0.5, `backwardation` < -0.5). Report `calendar_arb_violations`.
- **eSSVI**: Enforces monotonic $\theta_t$ (calendar-free) and $\eta(1+|\rho|) \le 2$ (butterfly-free). Check `rmse_iv_bps` and both `*_arb_free` flags.
- **Heston**: Report `rmse_iv_bps`, `feller_satisfied` ($2\kappa\theta > \xi^2$), spot-vol correlation `rho`, and vol-of-vol `xi`. Do not report failed fits as valid.
- **Gate every read on chain depth first.** Print `provenance.eligible_contracts` and `expiries_count` before interpreting anything. Under ~150 contracts the chain is a quote museum: walls come from a handful of strikes, `gamma_flip` can come back `null` (no crossing was found), and a $2.1B net GEX can sit on 105 contracts because dollar-gamma scales with OI, not with liquidity. Say "direction is informative, magnitude is not" and do not size a trade off it.
- **Check `kappa` against the optimiser bounds.** A Heston `kappa` of exactly 15.0 (or `xi` exactly 2.0) is a parameter pinned at its limit, not a fitted value; report the fit as unusable regardless of RMSE.
- **Normalise skew before comparing across assets.** `rr_25d_vol_pts / atm_iv_pct` is the comparable number: LQD puts at +3.52 on a 5.1% ATM base are far more expensive in relative terms than TLT +2.46 on 12.35%.
- **Term surface returns `{"error": ..., "status": 422}` when fewer than 2 expiries carry valid OTM quotes.** That is a data-coverage verdict, not a code bug — report "term surface unavailable" and move on instead of retrying or faking a slope.

## Reporting (what the user reads)

- **Lead with the expiry split, not only the total.** Sum `by_expiry` and quote the share of net GEX sitting in the nearest expiry — in a weekly-expiry name it is routinely 30–40% of the whole chain. That share answers "why is it so quiet today, and when does that stop": when the front expiry dies, the suppression dies with it and realized vol can expand. Give both numbers, not just the aggregate regime label.
- **Follow the numbers with a plain-language layer.** This user reads the ladder, then asks "artinya apa?". Deliver the mechanics in ordinary words, in a separate block, before any practical conclusion: positive gamma means dealers sell rallies and buy dips (movement gets damped); a wall is a barrier that needs extra force, not a ceiling that cannot break; the flip is the switch where hedging amplifies moves instead of absorbing them. No Greek letters, no basis points, no RMSE inside that block.
- **Every level carries a provenance and a trigger** — session high, swing low, VAH, biggest-OI strike — plus the confirm/invalidate pair in one line ("break and hold above X with US-session volume → Y; fail at X and close below Z → retest of W").
- **Name the non-fits.** A Heston calibration with Feller violated and RMSE in the hundreds of bps is not a fit; say so, and never quote its GEX comparison as evidence for anything.
- **When they ask for the essence ("intinya gimana"), compress to one thesis sentence plus at most three supporting points** and drop the level list — the levels were already delivered. The essence is the condition under which to act ("bullish only above X, bearish below Y, otherwise nothing"), not a re-summary of everything computed.
- **Close with one concrete offer** (other timeframe, cross-asset context, alert). Casual Indonesian, bullets, no tables.
- **Read RR25 as a consensus gauge when comparing peers, not only as direction.** A near-zero RR25 on a high ATM IV (e.g. +0.27 on 69%) means the market prices two-sided risk and holds no directional view, while sector peers at +3 to +7 carry real put skew; quote both so a flat smile is not sold as calm. Then check the sector ETF's own regime: if the ETF and the largest peers sit in negative gamma, a single name staying marginally positive only delays the amplification until price crosses its own flip.
- For a visual deliverable (GEX ladder + IV heatmap + term curve), follow `references/chart-dashboard.md`.
- Bond ETFs are a different asset class with their own liquidity hierarchy and reading rules: see `references/bond-etf-options.md`.
- Volatility ETPs (VXX / VIXY / UVXY) invert the skew and bleed from roll decay — read `references/vol-etp-options.md` before quoting their RR25 or proposing a long hold.
- When the ask is "lihat bentuk 3D term surface-nya", follow `references/surface-shape-reading.md`: ATM spine → total-variance monotonicity → wing premium per expiry → one named shape + the number that justifies it.
