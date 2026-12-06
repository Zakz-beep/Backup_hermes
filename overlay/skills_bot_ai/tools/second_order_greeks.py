#!/usr/bin/env python3
"""second_order_greeks — dealer vanna / charm / volga exposure and acceleration zones.

Every Alpaca chain gives IV + OI per strike, so the second-order greeks can be
aggregated into dollar exposures that explain moves gamma alone cannot:

  GEX    gamma   — USD per 1% spot move (dampens or amplifies)
  VEX    vanna   — USD delta change per 1 vol-point move (the "vanna rally" engine)
  CEX    charm   — USD delta drift per day (expiry-week pinning / drift)
  VOGEX  volga   — USD vega change per 1 vol point (vol-of-vol convexity)

Sign convention matches the repo toolkit: call OI positive, put OI negative
(dealer long calls / short puts). It is a model of positioning, not observed inventory.

Usage:
  second_order_greeks.py AMD
  second_order_greeks.py SPY --max-dte 45 --format json
  second_order_greeks.py AMD --iv-change -2.5    # manual 3d IV change for the vanna score
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

import numpy as np
from scipy.stats import norm

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from alpaca_options_quant import _extract_contract_arrays, load_alpaca_snapshot  # noqa: E402

R = 0.03


def greeks(S, K, T, sig, is_call):
    """Analytic BSM second-order greeks. Returns per-unit values."""
    if T <= 0 or sig <= 0 or K <= 0 or S <= 0:
        return None
    sq = math.sqrt(T)
    d1 = (math.log(S / K) + (R + 0.5 * sig * sig) * T) / (sig * sq)
    d2 = d1 - sig * sq
    pdf = norm.pdf(d1)
    disc = math.exp(-R * T)
    gamma = disc * pdf / (S * sig * sq)
    vega = S * disc * pdf * sq                     # per 1.00 vol
    vanna = -disc * pdf * d2 / sig                 # d(delta)/d(vol)
    charm = -disc * pdf * ((R) / (sig * sq) - d2 / (2 * T))   # d(delta)/dT (per year)
    volga = vega * d1 * d2 / sig
    delta = disc * (norm.cdf(d1) if is_call else norm.cdf(d1) - 1)
    return {"delta": delta, "gamma": gamma, "vega": vega, "vanna": vanna,
            "charm": charm, "volga": volga}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="second_order_greeks")
    ap.add_argument("symbol")
    ap.add_argument("--max-dte", type=int, default=60)
    ap.add_argument("--min-dte", type=int, default=1,
                    help="skip 0DTE by default: T→0 makes ATM gamma explode and flips the sign")
    ap.add_argument("--format", choices=("compact", "json"), default="compact")
    ap.add_argument("--iv-change", type=float, default=None,
                    help="observed 3-day IV change in vol points (for the vanna score)")
    ap.add_argument("--top", type=int, default=8)
    a = ap.parse_args(argv)

    sym = a.symbol.upper()
    snap = load_alpaca_snapshot(sym, min_dte=a.min_dte, max_dte=a.max_dte)
    arr = _extract_contract_arrays(snap, min_dte=a.min_dte, max_dte=a.max_dte)
    S = float(arr["spot"])

    K = arr["strike"]; IV = arr["iv"]; OI = arr["oi"]; T = arr["T"]
    CALL = arr["is_call"]; EXP = arr["expiry"]

    rows = []
    for k, iv, oi, t, c, e in zip(K, IV, OI, T, CALL, EXP):
        if oi <= 0:
            continue
        g = greeks(S, float(k), float(t), float(iv), bool(c))
        if not g:
            continue
        sign = 1.0 if c else -1.0                      # dealer convention
        mult = oi * 100 * sign
        rows.append({
            "k": float(k), "iv": float(iv), "oi": float(oi), "t": float(t), "exp": str(e),
            "call": bool(c), "delta": g["delta"],
            "gex": g["gamma"] * mult * S * S * 0.01,       # USD per 1% spot
            "vex": g["vanna"] / 100 * mult * S,            # USD per 1 vol pt
            "cex": g["charm"] / 365 * mult * S,            # USD per day
            "vogex": g["volga"] / 100 * mult * S,          # USD per 1 vol pt
        })
    if not rows:
        print(json.dumps({"error": "no eligible contracts"}))
        return 2

    def agg(key):
        return float(sum(r[key] for r in rows))

    net = {k: agg(k) for k in ("gex", "vex", "cex", "vogex")}

    # gamma flip via cumulative GEX by strike
    by_k = {}
    for r in rows:
        by_k[r["k"]] = by_k.get(r["k"], 0.0) + r["gex"]
    ks = sorted(by_k)
    # zero crossings of the per-strike GEX profile (same definition as alpaca_options_cli gex),
    # linearly interpolated between adjacent strikes
    crossings = []
    for i in range(len(ks) - 1):
        a_, b_ = by_k[ks[i]], by_k[ks[i + 1]]
        if a_ == 0:
            crossings.append(ks[i])
        elif a_ * b_ < 0:
            w = a_ / (a_ - b_)
            crossings.append(ks[i] + w * (ks[i + 1] - ks[i]))
    flip = round(min(crossings, key=lambda k: abs(k - S)), 2) if crossings else min(ks, key=lambda k: abs(k - S))

    # acceleration zones: |dGEX/dK| peaks (= where hedging flips fastest as spot moves)
    speeds = []
    for i in range(1, len(ks) - 1):
        d = (by_k[ks[i + 1]] - by_k[ks[i - 1]]) / (ks[i + 1] - ks[i - 1])
        speeds.append((abs(d), ks[i], d))
    speeds.sort(reverse=True)
    accel = [{"px": k, "dgex_per_usd_m": round(d / 1e6, 2)} for _, k, d in speeds[:5]]

    # top strikes per second-order metric
    def top(key, n=5):
        s = sorted(rows, key=lambda r: -abs(r[key]))[:n]
        return [{"k": r["k"], "v": round(r[key] / 1e6, 2), "exp": r["exp"],
                 "side": "call" if r["call"] else "put", "iv": round(r["iv"] * 100, 1)} for r in s]

    # vanna score: falling IV + positive net vanna => dealers buy => rally fuel
    iv_change = a.iv_change
    vanna_score = None
    if iv_change is not None:
        vanna_score = round(-math.copysign(1, net["vex"]) * iv_change, 2)
    verdict = None
    if vanna_score is not None:
        verdict = ("vanna rally supportive" if vanna_score > 0.5 else
                   "vanna drag" if vanna_score < -0.5 else "neutral")

    out = {
        "symbol": sym,
        "spot_chain": round(S, 2),
        "contracts": len(rows),
        "net_usd": {k: round(v / 1e6, 2) for k, v in net.items()},
        "units": {"gex": "USD per 1% spot", "vex": "USD per 1 vol pt", "cex": "USD per day",
                  "vogex": "USD per 1 vol pt"},
        "gamma_flip": flip,
        "accel_zones": accel,
        "top_gex": top("gex"), "top_vex": top("vex"), "top_cex": top("cex"),
        "vanna": {"iv_change_3d": iv_change, "score": vanna_score, "verdict": verdict},
        "convention": "call OI +, put OI − (dealer long calls / short puts)",
    }
    print(json.dumps(out, indent=2 if a.format == "json" else None,
                     separators=None if a.format == "json" else (",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
