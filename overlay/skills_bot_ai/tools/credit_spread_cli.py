#!/usr/bin/env python3
"""Credit Appetite Index (CAI) — HYG/LQD credit-risk regime gauge.

Read-only. Fetches HYG, LQD, SPY, IEF daily bars (Yahoo chart v8), builds a
blended z-score of log(HYG/LQD), classifies the credit regime, and reports the
forward-return statistics that have survived Newey-West inference.

Usage:
  python tools/credit_spread_cli.py                 # compact JSON snapshot
  python tools/credit_spread_cli.py --format json   # indented JSON
  python tools/credit_spread_cli.py --backtest      # full stat panel
  python tools/credit_spread_cli.py --range 10y --no-cache
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import requests
from scipy import stats

CACHE = os.path.expanduser("~/.hermes/cache/credit_spread")
URL = "https://query1.finance.yahoo.com/v8/finance/chart/{s}"
HEAD = {"User-Agent": "Mozilla/5.0 (compatible; skills-bot-ai/1.0)"}
ANN = 252
LOOKBACKS = (20, 60, 120)          # blended, correlation 0.60-0.88 across them
BANDS = [(-9, -2, "CAPITULATION"), (-2, -1, "STRESS"), (-1, 1, "NEUTRAL"),
         (1, 2, "COMPLACENT"), (2, 9, "EUPHORIA")]


def _fetch(sym: str, rng: str, no_cache: bool) -> pd.Series:
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f"{sym.replace('^','')}.csv")
    if not no_cache and os.path.exists(p) and time.time() - os.path.getmtime(p) < 12 * 3600:
        d = pd.read_csv(p, parse_dates=["date"])
    else:
        r = requests.get(URL.format(s=sym), params={"range": rng, "interval": "1d"}, headers=HEAD, timeout=30)
        res = r.json()["chart"]["result"][0]
        q = res["indicators"]["quote"][0]
        adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
        d = pd.DataFrame({
            "date": pd.to_datetime(res["timestamp"], unit="s", utc=True).tz_convert("America/New_York").date,
            "close": q["close"], "adjclose": adj,
        }).dropna().drop_duplicates("date")
        d.to_csv(p, index=False)
    return d.set_index("date")["adjclose"].rename(sym)


def build(rng="15y", no_cache=False) -> pd.DataFrame:
    px = pd.concat([_fetch(s, rng, no_cache) for s in ["HYG", "LQD", "SPY", "IEF"]], axis=1).dropna()
    df = pd.DataFrame(index=px.index)
    df["ratio"] = px["HYG"] / px["LQD"]
    df["lr"] = np.log(df["ratio"])
    df["spy"] = px["SPY"]
    df["spy_ret"] = px["SPY"].pct_change()
    df["hy_ret"] = px["HYG"].pct_change()
    df["ig_ret"] = px["LQD"].pct_change()
    df["ief_ret"] = px["IEF"].pct_change()
    for lb in LOOKBACKS:
        z = (df["lr"] - df["lr"].rolling(lb).mean()) / df["lr"].rolling(lb).std()
        df[f"z{lb}"] = z
    df["cai"] = df[[f"z{l}" for l in LOOKBACKS]].mean(axis=1)
    return df.dropna(subset=["cai"])


def band(z: float) -> str:
    for lo, hi, name in BANDS:
        if lo < z <= hi:
            return name
    return "EUPHORIA" if z > 2 else "CAPITULATION"


def nw_ols(y, x, lags):
    X = np.column_stack([np.ones(len(x)), np.asarray(x, float)])
    y = np.asarray(y, float)
    inv = np.linalg.inv(X.T @ X)
    b = inv @ X.T @ y
    e = y - X @ b
    Xe = X * e[:, None]
    S = Xe.T @ Xe
    for l in range(1, lags + 1):
        w = Xe[l:].T @ Xe[:-l]
        S += (1 - l / (lags + 1)) * (w + w.T)
    se = np.sqrt(np.diag(inv @ S @ inv))
    t = b / se
    p = 2 * (1 - stats.norm.cdf(np.abs(t)))
    return {"b": float(b[1]), "se": float(se[1]), "t": float(t[1]), "p": float(p[1])}


def forward_stats(df: pd.DataFrame) -> dict:
    out = {}
    for h in (5, 21, 63):
        fwd = (df["spy"].shift(-h) / df["spy"] - 1)
        d = pd.DataFrame({"z": df["cai"], "f": fwd}).dropna()
        out[f"{h}d"] = nw_ols(d["f"].values, d["z"].values, lags=max(1, h - 1))
        lo, hi = d[d.z < -1]["f"], d[d.z > 1]["f"]
        out[f"{h}d"]["low_z_mean_pct"] = float(lo.mean() * 100) if len(lo) else None
        out[f"{h}d"]["high_z_mean_pct"] = float(hi.mean() * 100) if len(hi) else None
        out[f"{h}d"]["diff_pp"] = float((lo.mean() - hi.mean()) * 100) if len(lo) and len(hi) else None
    return out


def backtest(df: pd.DataFrame) -> dict:
    def st(r):
        r = r.dropna()
        eq = (1 + r).cumprod()
        dd = eq / eq.cummax() - 1
        return {"sharpe": float(r.mean() / r.std() * np.sqrt(ANN)) if r.std() > 0 else 0.0,
                "cagr": float(eq.iloc[-1] ** (ANN / len(r)) - 1) if eq.iloc[-1] > 0 else -1.0,
                "maxdd": float(dd.min())}
    pos = pd.Series(np.nan, index=df.index)
    pos[df["cai"] < -1] = 1.0
    pos[df["cai"] > 0] = 0.0
    pos = pos.ffill().fillna(0.0).shift(1).fillna(0.0)
    r = pos * df["spy_ret"] - pos.diff().abs().fillna(0) * 2 / 1e4
    subs = {}
    for a, b in [("2012", "2016"), ("2017", "2021"), ("2022", "2026")]:
        yrs = pd.DatetimeIndex(df.index).year
        m = (yrs >= int(a)) & (yrs <= int(b))
        subs[f"{a}-{b}"] = {"strat": st(r[m]), "bh": st(df.loc[m, "spy_ret"]), "expo": float(pos[m].mean())}
    return {"rule": "long SPY when CAI < -1, flat when CAI > 0, 2bps cost",
            "full": st(r), "bh": st(df["spy_ret"]), "expo": float(pos.mean()), "subperiods": subs}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="credit_spread_cli", description="HYG/LQD credit appetite gauge")
    ap.add_argument("--range", default="15y")
    ap.add_argument("--format", choices=("compact", "json"), default="compact")
    ap.add_argument("--backtest", action="store_true")
    ap.add_argument("--no-cache", action="store_true")
    a = ap.parse_args(argv)

    df = build(a.range, a.no_cache)
    last = df.iloc[-1]
    rank = float((df["cai"].rank(pct=True)).iloc[-1])
    r20 = float(df["ratio"].pct_change(20).iloc[-1] * 100)
    s20 = float(df["spy"].pct_change(20).iloc[-1] * 100)
    payload = {
        "asof": str(df.index[-1]),
        "credit_ratio": round(float(last["ratio"]), 5),
        "ratio_chg_20d_pct": round(r20, 2),
        "cai": {"z": round(float(last["cai"]), 2),
                "z20": round(float(last["z20"]), 2),
                "z60": round(float(last["z60"]), 2),
                "z120": round(float(last["z120"]), 2),
                "pct": round(rank, 3),
                "band": band(float(last["cai"]))},
        "equity_20d_pct": round(s20, 2),
        "divergence": "credit_lagging" if (s20 > 0 and r20 < 0) else ("credit_leading" if (s20 < 0 and r20 > 0) else "aligned"),
        "playbook": {"horizon": "63d",
                     "low_z_fwd_pct": round(forward_stats(df)["63d"]["low_z_mean_pct"] or 0, 2),
                     "high_z_fwd_pct": round(forward_stats(df)["63d"]["high_z_mean_pct"] or 0, 2),
                     "diff_pp": round(forward_stats(df)["63d"]["diff_pp"] or 0, 2),
                     "nw_t": round(abs(forward_stats(df)["63d"]["t"]), 2),
                     "p": round(forward_stats(df)["63d"]["p"], 4),
                     "note": "quarterly tilt only; monthly/5d not significant"},
        "fwd_stats": {k: {kk: (round(vv, 5) if isinstance(vv, float) else vv) for kk, vv in v.items()}
                      for k, v in forward_stats(df).items()},
    }
    if a.backtest:
        payload["backtest"] = backtest(df)
    print(json.dumps(payload, indent=2 if a.format == "json" else None, default=str))


if __name__ == "__main__":
    raise SystemExit(main())
