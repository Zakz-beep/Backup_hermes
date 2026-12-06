#!/usr/bin/env python3
"""second_order_watch — state-change alerts on dealer second-order greeks.

Each tick it recomputes vanna / charm / volga exposure per symbol and compares against
the previous stored state. Emits JSON only when something *changed*:

  vanna_flip    sign of net vanna exposure flipped (rally fuel ↔ drag)
  regime_flip   spot crossed the gamma flip (dampening ↔ amplification)
  accel_enter   spot came within 0.5% of a high |dGEX/dK| zone
  vanna_rally   vanna score crossed from <=0.5 to >0.5 with falling IV

Nothing changed → prints NO_SECOND_ORDER_EVENT so a Hermes cron `monitor` skips the agent.

Usage:
  second_order_watch.py                     # default universe SPY,QQQ
  second_order_watch.py --symbols SPY,QQQ,AMD
  second_order_watch.py --peek              # print current state, no alerts, no writes
  second_order_watch.py --reset             # forget stored state
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from alpaca_options_quant import _extract_contract_arrays, load_alpaca_snapshot  # noqa: E402
from second_order_greeks import greeks  # noqa: E402

STATE_DIR = os.path.expanduser("~/.hermes/cache/second_order")
STATE = os.path.join(STATE_DIR, "state.json")


def snapshot(sym: str, min_dte=1, max_dte=60) -> dict:
    snap = load_alpaca_snapshot(sym, min_dte=min_dte, max_dte=max_dte)
    arr = _extract_contract_arrays(snap, min_dte=min_dte, max_dte=max_dte)
    S = float(arr["spot"])
    by_k, rows = {}, []
    for k, iv, oi, t, c in zip(arr["strike"], arr["iv"], arr["oi"], arr["T"], arr["is_call"]):
        if oi <= 0:
            continue
        g = greeks(S, float(k), float(t), float(iv), bool(c))
        if not g:
            continue
        sign = 1.0 if c else -1.0
        mult = oi * 100 * sign
        gex = g["gamma"] * mult * S * S * 0.01
        by_k[float(k)] = by_k.get(float(k), 0.0) + gex
        rows.append({"k": float(k), "iv": float(iv), "gex": gex,
                     "vex": g["vanna"] / 100 * mult * S,
                     "cex": g["charm"] / 365 * mult * S})
    if not rows:
        return {}
    ks = sorted(by_k)
    crossings = []
    for i in range(len(ks) - 1):
        a, b = by_k[ks[i]], by_k[ks[i + 1]]
        if a == 0:
            crossings.append(ks[i])
        elif a * b < 0:
            crossings.append(ks[i] + a / (a - b) * (ks[i + 1] - ks[i]))
    flip = round(min(crossings, key=lambda k: abs(k - S)), 2) if crossings else ks[-1]

    speeds = []
    for i in range(1, len(ks) - 1):
        d = (by_k[ks[i + 1]] - by_k[ks[i - 1]]) / (ks[i + 1] - ks[i - 1])
        speeds.append((abs(d), ks[i]))
    speeds.sort(reverse=True)
    accel = sorted({round(k, 2) for _, k in speeds[:3]})

    # ATM IV from the strike closest to spot
    atm = min(rows, key=lambda r: abs(r["k"] - S))
    return {
        "spot": round(S, 2),
        "atm_iv": round(atm["iv"] * 100, 2),
        "gex_usd": round(sum(r["gex"] for r in rows) / 1e6, 2),
        "vex_usd": round(sum(r["vex"] for r in rows) / 1e6, 2),
        "cex_usd": round(sum(r["cex"] for r in rows) / 1e6, 2),
        "flip": flip,
        "accel": accel,
        "regime": "above_flip" if S >= flip else "below_flip",
    }


def load_state() -> dict:
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="SPY,QQQ")
    ap.add_argument("--max-dte", type=int, default=60)
    ap.add_argument("--peek", action="store_true")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args(argv)

    if a.reset:
        if os.path.exists(STATE):
            os.unlink(STATE)
        print("state cleared")
        return 0

    syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
    state = load_state()
    alerts, current = [], {}

    for sym in syms:
        try:
            cur = snapshot(sym, max_dte=a.max_dte)
        except Exception as e:
            alerts.append({"sym": sym, "kind": "error", "detail": str(e)[:90]})
            continue
        if not cur:
            continue
        current[sym] = cur
        prev = state.get(sym, {})

        # vanna sign flip
        if prev.get("vex_usd") is not None and cur["vex_usd"] * prev["vex_usd"] < 0:
            alerts.append({"sym": sym, "kind": "vanna_flip", "from": prev["vex_usd"],
                           "to": cur["vex_usd"], "spot": cur["spot"],
                           "detail": "dealer vanna berbalik arah — bahan bakar rally berubah jadi drag (atau sebaliknya)"})

        # regime flip across the gamma flip
        if prev.get("regime") and prev["regime"] != cur["regime"]:
            alerts.append({"sym": sym, "kind": "regime_flip", "to": cur["regime"],
                           "spot": cur["spot"], "flip": cur["flip"],
                           "detail": "spot melewati gamma flip — hedging berubah dari meredam jadi memperkuat"})

        # enter acceleration zone
        for z in cur["accel"]:
            if abs(cur["spot"] / z - 1) <= 0.005 and z not in prev.get("accel_hit", []):
                alerts.append({"sym": sym, "kind": "accel_enter", "zone": z, "spot": cur["spot"],
                               "detail": "harga masuk zona di mana GEX berubah paling cepat per poin"})

        # vanna rally with a real IV change (needs history from a previous day)
        hist = prev.get("iv_hist", [])
        today = time.strftime("%Y-%m-%d", time.gmtime())
        old = next((h for h in reversed(hist) if h["date"] != today), None)
        if old:
            div = cur["atm_iv"] - old["iv"]
            score = -math.copysign(1, cur["vex_usd"]) * div if cur["vex_usd"] else 0
            pscore = prev.get("vanna_score")
            cur["vanna_score"] = round(score, 2)
            if pscore is not None and pscore <= 0.5 < score:
                alerts.append({"sym": sym, "kind": "vanna_rally", "score": round(score, 2),
                               "iv_change": round(div, 2), "spot": cur["spot"],
                               "detail": "vol turun + dealer vanna positif = mereka terpaksa beli underlying"})

        cur["accel_hit"] = [z for z in cur["accel"] if abs(cur["spot"] / z - 1) <= 0.005]
        cur["iv_hist"] = (hist + [{"date": today, "iv": cur["atm_iv"]}])[-30:]
        cur["asof"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        state[sym] = cur

    if a.peek:
        print(json.dumps({"state": current}, indent=1))
        return 0

    os.makedirs(STATE_DIR, exist_ok=True)
    json.dump(state, open(STATE, "w"), indent=1)

    if alerts:
        print(json.dumps({"ok": True, "asof": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                          "count": len(alerts), "alerts": alerts}, ensure_ascii=False))
    else:
        print("NO_SECOND_ORDER_EVENT")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
