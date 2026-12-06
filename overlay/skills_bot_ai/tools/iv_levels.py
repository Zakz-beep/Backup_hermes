#!/usr/bin/env python3
"""iv_levels — price levels derived from the implied-volatility surface itself.

Complements ticker_level_map.py (GEX/structure) with levels that exist because of how
IV is distributed across strikes:

  delta anchors   strike where |delta| = 0.40 / 0.25 / 0.10 (put & call) — where flow sits
  straddle BE     spot +/- ATM straddle premium (target expiry)
  sigma envelope  spot +/- k * ATM_IV * sqrt(T) for k = 1, 2
  vol walls       strikes deviating most from the fitted smile (rich = dealers sell,
                  cheap = dealers buy); needs >= 5 OTM points
  max pain        nearest expiry settlement that minimises option payout
  IVxOI wall      strike with the largest IV-weighted open interest per side

Usage:
  iv_levels.py AMD                 # 30d expiry, compact JSON
  iv_levels.py AMD --dte 7 --spot 462.3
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


def delta(S, K, T, sig, is_call):
    if sig <= 0 or T <= 0:
        return 0.0
    d1 = (math.log(S / K) + (R + 0.5 * sig * sig) * T) / (sig * math.sqrt(T))
    return float(norm.cdf(d1) if is_call else norm.cdf(d1) - 1)


def build(sym: str, dte_target: int = 30, max_dte: int = 60, spot_override: float | None = None) -> dict:
    sym = sym.upper()
    snap = load_alpaca_snapshot(sym, min_dte=0, max_dte=max_dte)
    arr = _extract_contract_arrays(snap, min_dte=0, max_dte=max_dte)
    S = float(spot_override or arr["spot"])
    expiries = sorted(set(arr["expiry"].tolist()))
    dtes = {e: int(arr["dte"][arr["expiry"] == e][0]) for e in expiries}

    cand = [e for e in expiries if dtes[e] >= 1] or expiries
    exp = min(cand, key=lambda e: abs(dtes[e] - dte_target))
    dte = dtes[exp]
    T = max(dte, 1) / 365.0
    m = arr["expiry"] == exp

    K = arr["strike"][m]; IV = arr["iv"][m]; OI = arr["oi"][m]
    CALL = arr["is_call"][m]; MID = (arr["bid"][m] + arr["ask"][m]) / 2
    DELTA = np.array([delta(S, k, T, v, bool(c)) for k, v, c in zip(K, IV, CALL)])

    levels = []
    add = lambda px, meth, kind, note="": levels.append(
        {"px": round(float(px), 2), "method": meth, "kind": kind, "note": note})

    # delta anchors
    for target in (0.40, 0.25, 0.10):
        for side, sel in (("put", ~CALL), ("call", CALL)):
            mask = sel & (np.abs(DELTA) > 0.01) & (np.abs(DELTA) < 0.9)
            if not mask.any():
                continue
            kk = K[mask]; dd = np.abs(DELTA[mask]); vv = IV[mask]; oo = OI[mask]
            i = int(np.argmin(np.abs(dd - target)))
            add(kk[i], f"{side}{int(target*100)}D", "anchor",
                f"d {dd[i]:.2f} IV {vv[i]*100:.0f}% OI {int(oo[i])}")

    # ATM straddle breakevens
    atm_i = int(np.argmin(np.abs(K - S)))
    atm_iv = float(IV[atm_i]); k_atm = K[atm_i]
    cm = CALL & (K == k_atm); pm = (~CALL) & (K == k_atm)
    if cm.any() and pm.any():
        prem = float(MID[cm][0] + MID[pm][0])
        if prem > 0:
            add(S + prem, "StraddleBE", "resistance", f"premium {prem:.2f} {dte}d")
            add(S - prem, "StraddleBE", "support", f"premium {prem:.2f} {dte}d")

    # sigma envelope
    for k_mult in (1.0, 2.0):
        sd = S * atm_iv * math.sqrt(T) * k_mult
        add(S + sd, f"IV{k_mult:.0f}s", "resistance", f"ATM {atm_iv*100:.1f}% {dte}d")
        add(S - sd, f"IV{k_mult:.0f}s", "support", f"ATM {atm_iv*100:.1f}% {dte}d")

    # smile residual -> vol-rich / vol-cheap strikes
    otm = (CALL & (K > S)) | ((~CALL) & (K < S))
    resid_info = None
    if otm.sum() >= 5:
        x = np.log(K[otm] / S); y = IV[otm]
        fit = np.polyval(np.polyfit(x, y, 2), x)
        res = y - fit
        order = np.argsort(res); kk = K[otm]
        for i in order[:2]:
            add(kk[i], "VolCheap", "support", f"IV {y[i]*100:.0f}% vs fit {res[i]*100:+.1f}pts")
        for i in order[-2:]:
            add(kk[i], "VolRich", "resistance", f"IV {y[i]*100:.0f}% vs fit {res[i]*100:+.1f}pts")
        resid_info = {"fit_rmse_vol_pts": round(float(np.std(res)) * 100, 1), "points": int(otm.sum())}

    # IV x OI wall per side
    for side, sel in (("call", CALL), ("put", ~CALL)):
        w = sel & (OI > 0)
        if w.any():
            score = IV[w] * OI[w]; kk = K[w]
            add(kk[int(np.argmax(score))], f"{side}IVxOI", "wall", "IV-weighted OI terbesar")

    # max pain, nearest expiry
    near = min(expiries, key=lambda e: dtes[e])
    mn = arr["expiry"] == near
    Kn, OIn, CALLn = arr["strike"][mn], arr["oi"][mn], arr["is_call"][mn]
    pain = []
    for settle in np.unique(Kn):
        cp = np.where(CALLn, np.maximum(settle - Kn, 0), 0) * OIn
        pp = np.where(~CALLn, np.maximum(Kn - settle, 0), 0) * OIn
        pain.append((float(cp.sum() + pp.sum()), float(settle)))
    max_pain = min(pain)[1]
    add(max_pain, "MaxPain", "pivot", f"expiry {near} ({dtes[near]}d)")

    levels = [l for l in levels if l["px"] > 0]
    return {"symbol": sym, "expiry": exp, "dte": dte, "spot_used": round(S, 2),
            "atm_iv_pct": round(atm_iv * 100, 2), "smile": resid_info, "max_pain": max_pain,
            "levels": sorted(levels, key=lambda x: x["px"])}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol")
    ap.add_argument("--dte", type=int, default=30)
    ap.add_argument("--max-dte", type=int, default=60)
    ap.add_argument("--spot", type=float, default=None)
    ap.add_argument("--format", choices=("compact", "json"), default="compact")
    a = ap.parse_args(argv)
    out = build(a.symbol, a.dte, a.max_dte, a.spot)
    print(json.dumps(out, indent=2 if a.format == "json" else None,
                     separators=None if a.format == "json" else (",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
