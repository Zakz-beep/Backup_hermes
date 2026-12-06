#!/usr/bin/env python3
"""level_alert — watchlist price-level monitor that gates a Hermes cron `monitor`.

Reads ~/.hermes/cache/levels/watchlist.json (written by ticker_level_map.py --register),
fetches every price in ONE request per venue, and emits a JSON alert only for levels
that have just been crossed. Otherwise prints the constant NO_LEVEL_HIT so the cron
skips the agent.

Modes:
  level_alert.py                 # alert once per level, then it stays triggered
  level_alert.py --peek          # show every level currently beyond its trigger
  level_alert.py --list          # dump the watchlist and exit
  level_alert.py --reset         # re-arm all levels (clear triggered flags)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(ROOT, "tools") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "tools"))

WATCH = os.path.expanduser("~/.hermes/cache/levels/watchlist.json")
HL_INFO = "https://api.hyperliquid.xyz/info"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/126", "Content-Type": "application/json"}


def hl_mids() -> dict:
    try:
        r = requests.post(HL_INFO, headers=UA, json={"type": "allMids", "dex": "xyz"}, timeout=15)
        d = r.json()
        return {k: float(v) for k, v in d.items() if k.startswith("xyz:")}
    except Exception:
        return {}


def cash_quotes(syms: list[str]) -> dict:
    if not syms:
        return {}
    try:
        from yfinance_cli import fetch_quotes
        d = fetch_quotes(syms)
        return {q["symbol"]: float(q["price"]) for q in d.get("quotes", []) if q.get("price")}
    except Exception:
        return {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--peek", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args(argv)

    if not os.path.exists(WATCH):
        print("NO_LEVEL_HIT")
        return 0
    wl = json.load(open(WATCH))

    if a.list:
        print(json.dumps({"count": len(wl), "levels": wl}, indent=1))
        return 0
    if a.reset:
        for w in wl:
            w["triggered"] = None
        json.dump(wl, open(WATCH, "w"), indent=1)
        print(f"re-armed {len(wl)} levels")
        return 0

    coins = sorted({w["coin"] for w in wl if w.get("coin")})
    syms = sorted({w["symbol"] for w in wl if not w.get("coin")})
    mids = hl_mids() if coins else {}
    quotes = cash_quotes(syms) if syms else {}

    hits = []
    for w in wl:
        px = mids.get(w["coin"]) if w.get("coin") else quotes.get(w["symbol"])
        if not px:
            continue
        crossed = (px >= w["level"]) if w["side"] == "above" else (px <= w["level"])
        if not crossed:
            continue
        if w.get("triggered") and not a.peek:
            continue
        w["triggered"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        hits.append({"symbol": w["symbol"], "level": w["level"], "side": w["side"],
                     "price": round(px, 2), "distance_pct": round((px / w["level"] - 1) * 100, 2),
                     "note": w.get("note", "")})

    if hits:
        json.dump(wl, open(WATCH, "w"), indent=1)
        print(json.dumps({"ok": True, "asof": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                          "count": len(hits), "hits": hits}, ensure_ascii=False))
    else:
        print("NO_LEVEL_HIT")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
