#!/usr/bin/env python3
"""market_context — rolling memory of what the market did, per session.

Writes three artifacts under ~/.hermes/cache/market_context/:
  daily.jsonl   one compact JSON line per session (append-only)
  last7.md      rolling 7-session human/agent readable digest
  week_macro.md macro releases for the current week (from the release watcher cache)

Sources: Yahoo daily bars, Alpaca GEX (SPY/QQQ/AMD), Nasdaq calendar cache.

Usage:
  market_context.py                 # capture the latest completed session
  market_context.py --show          # print last7.md
  market_context.py --tickers GLD,SLV,USO,QQQ,SPY,AMD
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

DIR = os.path.expanduser("~/.hermes/cache/market_context")
DAILY = os.path.join(DIR, "daily.jsonl")
LAST7 = os.path.join(DIR, "last7.md")
WEEKM = os.path.join(DIR, "week_macro.md")
NQ_CACHE = os.path.expanduser("~/.hermes/cache/macro_release")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/126"}

DEFAULT = ["GLD", "SLV", "USO", "QQQ", "SPY", "AMD"]


def yahoo_last(sym: str, ttl: int = 600) -> dict | None:
    """Daily close with a 10-min disk cache — Yahoo 429s fast under polling."""
    cache = os.path.join(DIR, f"y_{sym}.json")
    if os.path.exists(cache) and time.time() - os.path.getmtime(cache) < ttl:
        try:
            return json.load(open(cache))
        except Exception:
            pass
    for attempt in range(3):
        try:
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
                             params={"range": "1mo", "interval": "1d"}, headers=UA, timeout=20)
            if r.status_code == 429:
                time.sleep(2 + 3 * attempt)
                continue
            res = r.json()["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
            rows = [(time.strftime("%Y-%m-%d", time.gmtime(t)), q["close"][i], adj[i])
                    for i, t in enumerate(res["timestamp"]) if q["close"][i] is not None]
            if len(rows) < 2:
                return None
            d, c, a = rows[-1]
            prev = rows[-2][2] or rows[-2][1]
            out = {"date": d, "close": round(float(a or c), 2),
                   "chg_pct": round((float(a or c) / float(prev) - 1) * 100, 2)}
            os.makedirs(DIR, exist_ok=True)
            json.dump(out, open(cache, "w"))
            return out
        except Exception:
            time.sleep(1 + attempt)


def _alpaca_headers() -> dict:
    env = {}
    p = os.path.join(ROOT, ".env")
    if os.path.exists(p):
        for ln in open(p):
            if "=" in ln and not ln.strip().startswith("#"):
                k, v = ln.strip().split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return {"APCA-API-KEY-ID": env.get("APCA_API_KEY_ID", os.getenv("APCA_API_KEY_ID", "")),
            "APCA-API-SECRET-KEY": env.get("APCA_API_SECRET_KEY", os.getenv("APCA_API_SECRET_KEY", ""))}


def alpaca_last(sym: str) -> dict | None:
    """Primary close source: Alpaca daily bars (IEX on the paper account)."""
    try:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=12)
        r = requests.get(f"https://data.alpaca.markets/v2/stocks/{sym}/bars",
                         params={"timeframe": "1Day", "start": start.strftime("%Y-%m-%d"),
                                 "end": end.strftime("%Y-%m-%d"), "feed": "iex", "limit": 30},
                         headers=_alpaca_headers(), timeout=20)
        bars = (r.json() or {}).get("bars") or []
        if len(bars) < 2:
            return None
        d, pv = bars[-1], bars[-2]
        return {"date": d["t"][:10], "close": round(float(d["c"]), 2),
                "chg_pct": round((float(d["c"]) / float(pv["c"]) - 1) * 100, 2)}
    except Exception:
        return None


def stooq_last(sym: str) -> dict | None:
    """Fallback: stooq CSV, generous limits."""
    try:
        r = requests.get(f"https://stooq.com/q/d/l/?s={sym.lower()}.us&i=d", headers=UA, timeout=20)
        rows = [x.split(",") for x in r.text.strip().splitlines()[1:] if x.count(",") >= 4]
        if len(rows) < 2:
            return None
        d, pv = rows[-1], rows[-2]
        return {"date": d[0], "close": round(float(d[4]), 2),
                "chg_pct": round((float(d[4]) / float(pv[4]) - 1) * 100, 2)}
    except Exception:
        return None


def hl_last(coin: str) -> dict | None:
    """24/7 Hyperliquid mark for HIP-3 tickers (GOLD, SILVER, AMD)."""
    try:
        end = int(time.time() * 1000)
        r = requests.post("https://api.hyperliquid.xyz/info", headers={"Content-Type": "application/json"},
                          json={"type": "candleSnapshot",
                                "req": {"coin": coin, "interval": "1d", "startTime": end - 5 * 86400000, "endTime": end}},
                          timeout=20)
        rows = r.json()
        if not isinstance(rows, list) or len(rows) < 2:
            return None
        c = float(rows[-1]["c"]); prev = float(rows[-2]["c"])
        return {"cost": coin, "close": round(c, 2), "chg_pct": round((c / prev - 1) * 100, 2),
                "date": time.strftime("%Y-%m-%d", time.gmtime(rows[-1]["t"] / 1000))}
    except Exception:
        return None


def gex_brief(sym: str) -> dict | None:
    try:
        from alpaca_options_quant import analyze_all
        d = analyze_all(sym, max_dte=60, top_gex_strikes=4)
        g = d["gex"]["summary"]
        return {"regime": g["regime"], "flip": g["gamma_flip"],
                "call_wall": g["call_wall"], "put_wall": g["put_wall"],
                "net_gex_m": round(g["net_gex_usd_1pct"] / 1e6, 0)}
    except Exception:
        return None


def macro_today() -> list:
    out = []
    today = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
    day_paths = [os.path.join(NQ_CACHE, f"day_{today}.json")]
    for p in day_paths:
        if not os.path.exists(p):
            continue
        try:
            for row in json.load(open(p)):
                if (row.get("country") or "").strip() != "United States":
                    continue
                act = (row.get("actual") or "").replace("&nbsp;", "").strip()
                if not act:
                    continue
                out.append({"t": row.get("gmt"), "event": row.get("eventName"),
                            "actual": act, "cons": (row.get("consensus") or "").strip()})
        except Exception:
            pass
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", default=",".join(DEFAULT))
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--no-gex", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)

    if a.show:
        print(open(LAST7).read() if os.path.exists(LAST7) else "no context yet")
        return 0

    os.makedirs(DIR, exist_ok=True)
    syms = [s.strip().upper() for s in a.tickers.split(",") if s.strip()]

    entry = {"asof": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "prices": {}, "gex": {}}
    for s in syms:
        y = alpaca_last(s) or stooq_last(s) or yahoo_last(s)
        if y:
            entry["prices"][s] = y
    # HIP-3 perps: gold/silver trade 24/7 and lead the ETF at the Sunday open
    for coin in ("xyz:GOLD", "xyz:SILVER", "xyz:AMD"):
        h = hl_last(coin)
        if h:
            entry.setdefault("hl", {})[coin.split(":")[1]] = h
    if not a.no_gex:
        for s in [x for x in ("SPY", "QQQ", "AMD") if x in syms]:
            g = gex_brief(s)
            if g:
                entry["gex"][s] = g
    entry["macro_released"] = macro_today()

    # one line per session date: newer capture replaces the older one (e.g. a backfill)
    sess = (entry["prices"].get("SPY") or {}).get("date") or entry["asof"][:10]
    kept = []
    if os.path.exists(DAILY):
        for ln in open(DAILY).read().strip().splitlines():
            try:
                old = json.loads(ln)
                od = (old.get("prices", {}).get("SPY") or {}).get("date") or old.get("asof", "")[:10]
                if od != sess:
                    kept.append(old)
            except Exception:
                pass
    kept.append(entry)
    with open(DAILY, "w") as fh:
        for e in kept:
            fh.write(json.dumps(e) + "\n")

    # rolling digest
    lines = open(DAILY).read().strip().splitlines()[-7:]
    md = ["# Market context — 7 sesi terakhir", ""]
    for ln in reversed(lines):
        e = json.loads(ln)
        d = (e["prices"].get("SPY") or {}).get("date") or e["asof"][:10]
        md.append(f"## {d}")
        px = ", ".join(f'{s} {v["close"]} ({v["chg_pct"]:+.1f}%)' for s, v in e["prices"].items())
        md.append(f"- Harga: {px}")
        if e.get("hl"):
            h = ", ".join(f'{k} {v["close"]} ({v["chg_pct"]:+.1f}%)' for k, v in e["hl"].items())
            md.append(f"- HL 24/7: {h}")
        if e.get("gex"):
            g = ", ".join(f'{s} {v["regime"]} flip {v["flip"]}' for s, v in e["gex"].items())
            md.append(f"- Gamma: {g}")
        if e.get("macro_released"):
            m = "; ".join(f'{x["event"]} {x["actual"]} (kons {x["cons"] or "n/a"})' for x in e["macro_released"][:6])
            md.append(f"- Rilis USD: {m}")
        md.append("")
    open(LAST7, "w").write("\n".join(md))

    # week macro
    wk = ["# Macro minggu ini (USD)", ""]
    seen = set()
    for i in range(7):
        day = (datetime.now(timezone.utc) - timedelta(days=i)).strftime("%Y-%m-%d")
        p = os.path.join(NQ_CACHE, f"day_{day}.json")
        if not os.path.exists(p):
            continue
        try:
            for row in json.load(open(p)):
                if (row.get("country") or "").strip() != "United States":
                    continue
                act = (row.get("actual") or "").replace("&nbsp;", "").strip()
                if not act:
                    continue
                key = (day, row.get("eventName"))
                if key in seen:
                    continue
                seen.add(key)
                wk.append(f'- {day} {row.get("gmt")} · {row.get("eventName")} · actual {act} vs kons {(row.get("consensus") or "n/a").strip()}')
        except Exception:
            pass
    open(WEEKM, "w").write("\n".join(wk) if len(wk) > 2 else "# Macro minggu ini\n\n(belum ada data)")

    ok = len(entry["prices"]) >= 4
    if ok and not a.verbose:
        # cron monitor: stay silent when the capture succeeded
        print("NO_MARKET_CONTEXT" if False else "MARKET_CONTEXT_OK")
        return 0
    print(json.dumps({"ok": ok, "session_date": (entry["prices"].get("SPY") or {}).get("date"),
                      "tickers": list(entry["prices"]), "gex": list(entry.get("gex", {})),
                      "macro_items": len(entry["macro_released"]),
                      "files": {"last7": LAST7, "week": WEEKM}}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
