#!/usr/bin/env python3
"""ticker_level_map — compact, multi-methodology key-level map for AI subagents.

One symbol in, one small JSON out. Underlying price comes from Hyperliquid when
the ticker is listed there (24/7, freshest), otherwise from Yahoo daily bars.
Options analytics come from Alpaca (single fetch via analyze_all).

Usage:
  ticker_level_map.py AMD
  ticker_level_map.py QQQ --top 8 --max-dte 45
  ticker_level_map.py NVDA --register          # also arm the level-alert watchlist
  ticker_level_map.py AMD --format json --no-options

Design rules (keep it cheap for subagents):
  - one HTTP round trip per venue, no per-strike calls
  - output stays under ~2.5 KB in compact mode
  - every level carries method + kind + note; nothing invented
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from statistics import mean, pstdev

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/126 Safari/537.36", "Content-Type": "application/json"}
HL_INFO = "https://api.hyperliquid.xyz/info"
YH = "https://query1.finance.yahoo.com/v8/finance/chart/{s}"
WATCH = os.path.expanduser("~/.hermes/cache/levels/watchlist.json")


def post_hl(payload: dict):
    r = requests.post(HL_INFO, headers=UA, json=payload, timeout=20)
    r.raise_for_status()
    return r.json()


def hl_has_dex_coin(coin: str) -> bool:
    try:
        meta = post_hl({"type": "meta", "dex": "xyz"})
        return any(u["name"] == coin for u in meta.get("universe", []))
    except Exception:
        return False


IVL_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000,
          "4h": 14_400_000, "1d": 86_400_000}


def hl_candles(coin: str, interval="1h", limit=240):
    """Hyperliquid candleSnapshot requires startTime/endTime — a bare `limit` returns a non-JSON error."""
    try:
        end = int(time.time() * 1000)
        start = end - IVL_MS.get(interval, 3_600_000) * (limit + 2)
        rows = post_hl({"type": "candleSnapshot",
                        "req": {"coin": coin, "interval": interval, "startTime": start, "endTime": end}})
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def hl_book(coin: str):
    try:
        d = post_hl({"type": "l2Book", "coin": coin})
        bids, asks = d["levels"][0], d["levels"][1]
        mid = (float(bids[0]["px"]) + float(asks[0]["px"])) / 2
        bsz = sum(float(b["sz"]) for b in bids[:10]); asz = sum(float(a["sz"]) for a in asks[:10])
        return {"mid": mid, "spread_bps": (float(asks[0]["px"]) - float(bids[0]["px"])) / mid * 1e4,
                "imbalance": (bsz - asz) / (bsz + asz) if bsz + asz else 0.0}
    except Exception:
        return {}


YCACHE = os.path.expanduser("~/.hermes/cache/levels")


def _yahoo_rows(res):
    q = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
    rows = []
    for i, t in enumerate(res["timestamp"]):
        if q["close"][i] is None:
            continue
        rows.append({"t": time.strftime("%Y-%m-%d", time.gmtime(t)), "o": q["open"][i], "h": q["high"][i],
                     "l": q["low"][i], "c": adj[i] if adj[i] else q["close"][i], "v": q["volume"][i] or 0})
    return rows


def _stooq_daily(sym: str, days: int = 260):
    """Fallback daily bars: stooq CSV, no auth, generous limits."""
    try:
        r = requests.get(f"https://stooq.com/q/d/l/?s={sym.lower()}.us&i=d", headers=UA, timeout=25)
        out = []
        for ln in r.text.strip().splitlines()[1:]:
            p = ln.split(",")
            if len(p) < 6 or not p[4]:
                continue
            try:
                out.append({"t": p[0], "o": float(p[1]), "h": float(p[2]),
                            "l": float(p[3]), "c": float(p[4]), "v": float(p[5] or 0)})
            except ValueError:
                continue
        return out[-days:]
    except Exception:
        return []


def _alpaca_daily(sym: str, days: int = 260):
    """Primary daily bars: Alpaca IEX (we already hold keys in .env)."""
    try:
        env = {}
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
        if os.path.exists(p):
            for ln in open(p):
                if "=" in ln and not ln.strip().startswith("#"):
                    k, v = ln.strip().split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=int(days * 1.6))
        r = requests.get(f"https://data.alpaca.markets/v2/stocks/{sym}/bars",
                         params={"timeframe": "1Day", "start": start.strftime("%Y-%m-%d"),
                                 "end": end.strftime("%Y-%m-%d"), "feed": "iex", "limit": 4000, "adjustment": "split"},
                         headers={"APCA-API-KEY-ID": env.get("APCA_API_KEY_ID", ""),
                                  "APCA-API-SECRET-KEY": env.get("APCA_API_SECRET_KEY", "")},
                         timeout=25)
        bars = (r.json() or {}).get("bars") or []
        return [{"t": b["t"][:10], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "v": b.get("v", 0)}
                for b in bars][-days:]
    except Exception:
        return []


def yahoo_daily(sym: str, rng="1y", ttl=600):
    """Daily bars with a 10-min disk cache — Yahoo 429s quickly under repeated calls.

    Source order: Alpaca IEX → Stooq → Yahoo. A VPS IP gets 429'd by Yahoo almost
    immediately, so Yahoo is a last resort and its cache is the final fallback.
    """
    cache = os.path.join(YCACHE, f"y_{sym}_{rng}.json")
    if os.path.exists(cache) and time.time() - os.path.getmtime(cache) < ttl:
        try:
            return json.load(open(cache))
        except Exception:
            pass

    rows = _alpaca_daily(sym) or _stooq_daily(sym)
    if rows:
        os.makedirs(YCACHE, exist_ok=True)
        json.dump(rows, open(cache, "w"))
        return rows

    last_err = None
    for attempt in range(3):
        try:
            r = requests.get(YH.format(s=sym), params={"range": rng, "interval": "1d"}, headers=UA, timeout=20)
            if r.status_code == 429:
                time.sleep(2 + 3 * attempt)
                last_err = "yahoo 429"
                continue
            res = r.json()["chart"]["result"][0]
            break
        except Exception as e:
            last_err = str(e)[:80]
            time.sleep(1 + 2 * attempt)
    else:
        if os.path.exists(cache):
            return json.load(open(cache))
        raise RuntimeError(f"yahoo fetch failed for {sym}: {last_err}")
    rows = _yahoo_rows(res)
    if rows:
        os.makedirs(YCACHE, exist_ok=True)
        json.dump(rows, open(cache, "w"))
    return rows


def options_block(sym: str, max_dte: int, top: int):
    try:
        from alpaca_options_quant import analyze_all
        d = analyze_all(sym, max_dte=max_dte, top_gex_strikes=top)
        g = d.get("gex", {}).get("summary", {}) if "summary" in d.get("gex", {}) else {}
        return {
            "spot": d.get("provenance", {}).get("spot"),
            "contracts": d.get("provenance", {}).get("eligible_contracts"),
            "expiries": d.get("provenance", {}).get("expiries_count"),
            "gex": {k: g.get(k) for k in ("net_gex_usd_1pct", "regime", "gamma_flip", "call_wall", "put_wall")},
            "strikes": [{"k": s["strike"], "g": s["net_gex_usd_1pct"]} for s in d.get("gex", {}).get("top_strikes", [])],
            "skew": {k: d.get("iv_skew", {}).get("metrics", {}).get(k)
                     for k in ("atm_iv_pct", "rr_25d_vol_pts", "bf_25d_vol_pts")},
            "term": d.get("term_surface", {}).get("term_summary"),
        }
    except Exception as e:
        return {"error": str(e)[:120]}


def indicators(rows):
    if len(rows) < 30:
        return {}
    c = [r["c"] for r in rows]; h = [r["h"] for r in rows]; l = [r["l"] for r in rows]
    g = [max(c[i] - c[i - 1], 0) for i in range(1, len(c))]
    ls = [max(c[i - 1] - c[i], 0) for i in range(1, len(c))]
    ag, al = mean(g[-14:]), mean(ls[-14:])
    rsi = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    tr = [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
    atr = mean(tr[-14:])
    m, s = mean(c[-20:]), pstdev(c[-20:])
    return {"rsi14": round(rsi, 1), "atr14": round(atr, 2),
            "boll": [round(m, 2), round(m + 2 * s, 2), round(m - 2 * s, 2)],
            "ret5": round((c[-1] / c[-6] - 1) * 100, 2), "ret20": round((c[-1] / c[-21] - 1) * 100, 2)}


def profile(rows, bins=48):
    lo, hi = min(r["l"] for r in rows), max(r["h"] for r in rows)
    step = (hi - lo) / bins
    vol = [0.0] * bins
    for r in rows:
        b0 = int((r["l"] - lo) / step); b1 = min(int((r["h"] - lo) / step), bins - 1)
        n = max(1, b1 - b0 + 1)
        for b in range(b0, b1 + 1):
            vol[b] += (r.get("v") or 0) / n
    tot = sum(vol) or 1
    poc = vol.index(max(vol))
    order = sorted(range(bins), key=lambda i: -vol[i]); acc = 0; sel = set()
    for i in order:
        sel.add(i); acc += vol[i]
        if acc >= 0.7 * tot:
            break
    return round(lo + (poc + 0.5) * step, 2), round(lo + min(sel) * step, 2), round(lo + (max(sel) + 1) * step, 2)


def swings(rows, k=3):
    hs, ls = [], []
    for i in range(k, len(rows) - k):
        w = rows[i - k:i + k + 1]
        if rows[i]["h"] >= max(x["h"] for x in w):
            hs.append(rows[i]["h"])
        if rows[i]["l"] <= min(x["l"] for x in w):
            ls.append(rows[i]["l"])
    return hs[-2:], ls[-2:]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ticker_level_map")
    ap.add_argument("symbol")
    ap.add_argument("--max-dte", type=int, default=60)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--format", choices=("compact", "json"), default="compact")
    ap.add_argument("--no-options", action="store_true")
    ap.add_argument("--register", action="store_true", help="arm the level-alert watchlist with top levels")
    ap.add_argument("--iv", action="store_true", help="add IV-surface levels (delta anchors, straddle BE, vol walls, max pain)")
    ap.add_argument("--levels", type=int, default=6, help="how many levels to keep per side")
    a = ap.parse_args(argv)

    sym = a.symbol.strip().upper()
    out = {"symbol": sym, "asof": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    lv = []
    add = lambda p, m, k, n="": lv.append({"price": round(float(p), 2), "method": m, "kind": k, "note": n}) if p else None

    # ---- price source ----
    coin = f"xyz:{sym}"
    hl_rows = hl_candles(coin, "1h", 240) if hl_has_dex_coin(coin) else []
    if hl_rows:
        rows = [{"t": time.strftime("%Y-%m-%d", time.gmtime(r["t"] / 1000)), "o": float(r["o"]), "h": float(r["h"]),
                 "l": float(r["l"]), "c": float(r["c"]), "v": float(r["v"])} for r in hl_rows]
        spot = rows[-1]["c"]
        out["source"] = {"venue": "hyperliquid", "coin": coin, "book": hl_book(coin)}
    else:
        rows = yahoo_daily(sym)
        if not rows:
            print(json.dumps({"error": f"no price data for {sym}"})); return 2
        spot = rows[-1]["c"]
        out["source"] = {"venue": "yahoo", "bars": len(rows)}
    out["spot"] = round(spot, 2)

    # ---- options ----
    opt = {} if a.no_options else options_block(sym, a.max_dte, min(a.top, 12))
    if opt and not opt.get("error"):
        out["options"] = {k: opt[k] for k in ("spot", "contracts", "expiries", "gex", "skew", "term") if k in opt}
        g = opt.get("gex") or {}
        if g.get("gamma_flip"): add(g["gamma_flip"], "GEX", "flip", "")
        if g.get("call_wall"): add(g["call_wall"], "GEX", "wall", "call wall")
        if g.get("put_wall"): add(g["put_wall"], "GEX", "wall", "put wall")
        for s in opt.get("strikes", []):
            add(s["k"], "GEX", "node", f'{s["g"]/1e6:+.0f}M')
    elif opt:
        out["options"] = {"error": opt["error"]}

    # ---- IV-surface levels (delta anchors, straddle BE, sigma envelope, vol walls, max pain) ----
    if a.iv:
        try:
            from iv_levels import build as iv_build
            ivres = iv_build(sym, dte_target=30, max_dte=a.max_dte, spot_override=spot)
            out["iv"] = {"expiry": ivres["expiry"], "dte": ivres["dte"], "atm_iv_pct": ivres["atm_iv_pct"],
                         "max_pain": ivres["max_pain"], "smile": ivres["smile"]}
            for l in ivres["levels"]:
                add(l["px"], f'IV:{l["method"]}', l["kind"], l["note"])
        except Exception as e:
            out["iv"] = {"error": str(e)[:100]}

    # ---- structure ----
    ind = indicators(rows)
    out["indicators"] = ind
    poc, val, vah = profile(rows[-60:])
    out["profile"] = {"poc": poc, "vah": vah, "val": val}
    add(poc, "VolProfile60", "POC", "")
    add(vah, "VolProfile60", "VAH", "")
    add(val, "VolProfile60", "VAL", "")
    hs, ls = swings(rows)
    for p in hs: add(p, "SwingHigh", "resistance", "")
    for p in ls: add(p, "SwingLow", "support", "")
    add(rows[-1]["h"], "PriorHigh", "resistance", "")
    add(rows[-1]["l"], "PriorLow", "support", "")
    if ind.get("atr14"):
        add(spot + ind["atr14"], "ATR14", "resistance", "")
        add(spot - ind["atr14"], "ATR14", "support", "")

    # ---- IV envelope (anchored at live spot) ----
    atm = (opt.get("skew") or {}).get("atm_iv_pct") if opt else None
    if atm:
        iv = atm / 100
        for lbl, d in (("1d", 1), ("1w", 5), ("1m", 21)):
            sd = spot * iv * math.sqrt(d / 252)
            add(spot + sd, f"IV1s{lbl}", "resistance", "")
            add(spot - sd, f"IV1s{lbl}", "support", "")

    for step in (10, 25, 50):
        add(round(spot / step) * step, f"Round{step}", "psych", "")

    # ---- confluence ----
    lv = [x for x in lv if abs(x["price"] - spot) / spot < 0.35]
    lv.sort(key=lambda x: x["price"])
    cl = []
    for x in lv:
        for c in cl:
            if abs(c["price"] - x["price"]) / spot <= 0.005:
                c["members"].append(x); c["price"] = round(mean([m["price"] for m in c["members"]]), 2); break
        else:
            cl.append({"price": x["price"], "members": [x]})
    for c in cl:
        c["methods"] = sorted({m["method"] for m in c["members"]})
        c["score"] = len(c["methods"])
    above = sorted([c for c in cl if c["price"] > spot], key=lambda c: c["price"])[:a.levels]
    below = sorted([c for c in cl if c["price"] <= spot], key=lambda c: -c["price"])[:a.levels]
    out["resistance"] = [{"px": c["price"], "score": c["score"], "how": c["methods"]} for c in above]
    out["support"] = [{"px": c["price"], "score": c["score"], "how": c["methods"]} for c in below]

    # ---- watchlist registration ----
    if a.register:
        os.makedirs(os.path.dirname(WATCH), exist_ok=True)
        wl = json.load(open(WATCH)) if os.path.exists(WATCH) else []
        wl = [w for w in wl if w["symbol"] != sym]
        for c in above[:3]:
            wl.append({"symbol": sym, "coin": coin if hl_rows else None, "level": c["price"], "side": "above",
                       "note": f'{c["score"]}x {",".join(c["methods"])[:44]}', "created": out["asof"], "triggered": None})
        for c in below[:3]:
            wl.append({"symbol": sym, "coin": coin if hl_rows else None, "level": c["price"], "side": "below",
                       "note": f'{c["score"]}x {",".join(c["methods"])[:44]}', "created": out["asof"], "triggered": None})
        json.dump(wl, open(WATCH, "w"), indent=1)
        out["registered"] = len(wl)

    print(json.dumps(out, indent=2 if a.format == "json" else None, separators=None if a.format == "json" else (",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
