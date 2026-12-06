---
name: wti-satellite-eye
description: Free, zero-API-key WTI Satellite Eye monitoring NASA FIRMS VIIRS thermal/flaring (Permian, Bakken, Eagle Ford, US Gulf Coast refineries), Open-Meteo freeze-off/storm/cloud risk, and Copernicus CDSE STAC Sentinel-1 SAR & Sentinel-2 passes.
---

# WTI Satellite Eye Skill (Free Physical Oil Proxies)

Read `context/wti-satellite-eye.md` before interpreting thermal drops or storage imagery.
Uses `tools/wti_satellite_eye_cli.py` (100% read-only, zero API keys required).

## Quick Commands (Hermes VPS Terminal)

```bash
# 1. One-shot digest (Thermal + Weather/Freeze-Off + Copernicus STAC + WTI/Brent quote)
~/skills_bot_ai/.venv/bin/python ~/skills_bot_ai/tools/wti_satellite_eye_cli.py scan --with-price

# 2. US or Global thermal/flaring anomaly scan (NASA FIRMS NOAA-20 + NOAA-21 VIIRS)
~/skills_bot_ai/.venv/bin/python ~/skills_bot_ai/tools/wti_satellite_eye_cli.py thermal --scope us
~/skills_bot_ai/.venv/bin/python ~/skills_bot_ai/tools/wti_satellite_eye_cli.py thermal --scope global

# 3. Energy hub operational weather (Permian/Bakken freeze-off, Gulf storm wind, cloud cover)
~/skills_bot_ai/.venv/bin/python ~/skills_bot_ai/tools/wti_satellite_eye_cli.py weather

# 4. Copernicus STAC latest Sentinel-1 SAR & Sentinel-2 passes
~/skills_bot_ai/.venv/bin/python ~/skills_bot_ai/tools/wti_satellite_eye_cli.py imagery --hub cushing_ok --days 14
```

## Guardrails & Interpretation
- **Cloud Confounding**: If `thermal_regime` is `cloud_obscured_drop` (high `latest_cloud_cover_pct >= 55%`), **never** report a refinery outage or well shut-in — thick clouds block VIIRS infrared.
- **Same ratio, opposite verdict — cloud decides.** `frp_vs_baseline_ratio` near 0.3 means nothing on its own: a Gulf Coast reading of 0.35 at 86% cloud is unreadable, while an Eagle Ford reading of 0.30 at 29% cloud is a genuine supply-down signal. Always quote the pair (ratio, cloud %) in the same sentence and only call a supply change when cloud < 55%.
- **Physical Supply vs Demand**:
  - Permian/Bakken freeze-off (`freeze_risk: true`) or sharp clear-sky flaring drop = **supply shock (bullish WTI)**.
  - US Gulf Coast refinery outage (`gulf_refineries` clear-sky `suppressed_or_potential_outage` or `storm_risk: true`) = **crude demand drop (bearish WTI, bullish crack spread)**.
- **Network path to FIRMS (verified on the Hermes VPS, 2026-12-05)**: `firms.modaps.eosdis.nasa.gov` cannot be reached directly — TCP 80 and 443 both time out, DNS is correct across 1.1.1.1 / 8.8.8.8 / 9.9.9.9, and `curl -4` fails too, so it is a routing/block issue, not MAP_KEY, UA, or DNS. `_fetch_text()` therefore falls back to the `https://r.jina.ai/` text relay and strips the `Title:/URL Source:/Markdown Content:` preamble; thermal works again through that path (~700 KB per 7-day US CSV, expect 30–60 s per sensor). Direct is still tried first so other hosts keep using the fast path.
- **Never read a missing thermal block as "no flares"**: if both direct and relay fail the CLI emits `thermal: {"error": ...}` and `scan` still returns weather + Copernicus + price. Report the feed as unreachable.
- **Harga WTI & Brent: Hyperliquid saja.** `market_context` mengambil `xyz:CL` (WTI) dan `xyz:BRENTOIL` (Brent) dari `metaAndAssetCtxs` dex `xyz` — satu venue, satu snapshot, jadi `wti_brent_spread` selalu koheren. Jangan campur dengan CL=F/BZ=F dari Yahoo: di sana `prev_day` Brent pernah stale sehingga muncul mustahil (WTI +0.8% vs Brent −4.2%). `flx:OIL` dan `km:USOIL` ada di HL tapi OI dan volume nol — jangan dipakai.
- Field yang bisa dikutip: `mark`, `prev_day`, `chg_pct`, `oracle`, `funding_apr_pct`, `open_interest_coins`, `day_notional_usd`. Kalau `market_context` berisi `error`, laporkan harga tidak tersedia — jangan ganti ke sumber lain tanpa izin.
- **Scope Limit**: Free public 10m–375m satellite data **cannot** measure weekly Cushing tank floating-roof height accurately enough to front-run Tuesday API or Wednesday EIA prints. Use this tool for physical disruption alerts and macro context only.

## Daily research digest (reporting contract)

Cron **WTI Satellite Watch** (`47ff65b143e1`, 07:00 WIB daily) runs `scan --with-price` and pushes one
Telegram digest. Keep the shape fixed so days are comparable:

1. Per hub with a `thermal_regime`: detections, `frp_vs_baseline_ratio`, `latest_cloud_cover_pct` — and
   the regime word only after the cloud gate passes.
2. Weather: list only hubs where `freeze_risk` or `storm_risk` is true; otherwise one line saying none.
3. Price: WTI and Brent plus the spread, with the stale-quote gate applied (divergent signs = one quote
   is stale, do not draw a conclusion from the spread).
4. Last Sentinel-1/2 passes per hub, with cloud cover for the optical pass.
5. Close with exactly one line: `bias fisik WTI: bullish/bearish/netral` + the single reason.

Around 1,100 characters, bullets only, no tables. A digest that omits the cloud number or the bias line
is incomplete — those two are what make it decision-useful rather than a data dump.
