#!/usr/bin/env python3
"""USD macro release watcher: advance reminders + actual-vs-consensus alerts.

Single source: Nasdaq economic calendar API (per-day JSON), cached 30 min per day.
ForexFactory is avoided on purpose — it rate-limits (HTTP 429) under polling.

Design notes:
  - The Nasdaq day payload can pre-fill `actual` for events whose clock time has
    not arrived yet. Every release is therefore gated by the scheduled clock, never
    by the mere presence of an actual value.
  - Impact is classified locally from the event title (HIGH_KEYWORDS), because the
    feed ships no impact field.
  - State file dedupes both reminders and releases.

Output: one JSON object with unseen items, or the constant NO_NEW_RELEASE so a
Hermes cron `monitor` skips the agent while nothing changes.

Usage:
  macro_release_watch.py            # cron mode
  macro_release_watch.py --peek     # show what is due right now, no dedupe
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

ET = ZoneInfo("America/New_York")
CACHE = os.path.expanduser("~/.hermes/cache/macro_release")
STATE = os.path.join(CACHE, "seen.json")
HEAD = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36",
        "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9"}
NQ = "https://api.nasdaq.com/api/calendar/economicevents?date={d}"

TIERS = {"high": [24 * 60, 2 * 60, 30], "medium": [2 * 60]}
BAND = 6               # polling band (minutes) — matches a 5-minute cron
DAY_TTL = 30 * 60      # seconds a cached day payload stays fresh
LOOKAHEAD_DAYS = 7

HIGH_KEYS = (
    "nonfarm", "unemployment rate", "unemployment change", "cpi", "consumer price",
    "core pce", "pce", "fomc", "federal funds", "fed chair", "powell", "interest rate decision",
    "gdp", "ppi", "producer price", "retail sales", "ism", "adp", "jolts",
    "jobless claims", "consumer confidence", "crude oil inventories", "durable goods",
    "housing starts", "building permits", "existing home sales", "new home sales",
    "philly fed", "philadelphia fed", "empire state", "challenger", "trade balance",
    "average hourly earnings", "participation rate", "michigan consumer",
)
SKIP_KEYS = ("auction", "speaks", "speech", "holiday")

NUM = re.compile(r"(-?\d+(?:\.\d+)?)")


def num(s) -> float | None:
    if not s:
        return None
    t = str(s).replace("\u00a0", " ").strip()
    if t in ("", "\u2014", "-"):
        return None
    m = NUM.search(t.replace(",", ""))
    if not m:
        return None
    v = float(m.group(1))
    tl = t.lower()
    if "b" in tl and "k" not in tl:
        v *= 1e9
    elif "m" in tl and "k" not in tl:
        v *= 1e6
    elif "k" in tl:
        v *= 1e3
    return v


def clean(s) -> str:
    return (s or "").replace("\u00a0", " ").replace("&nbsp;", " ").strip()


def classify(title: str, consensus: str) -> str:
    t = title.lower()
    if any(k in t for k in SKIP_KEYS):
        return "skip"
    if any(k in t for k in HIGH_KEYS):
        return "high"
    return "medium" if consensus else "low"


def day_rows(day: datetime, refresh: bool = False) -> list[dict]:
    p = os.path.join(CACHE, f"day_{day.strftime('%Y-%m-%d')}.json")
    if not refresh and os.path.exists(p) and time.time() - os.path.getmtime(p) < DAY_TTL:
        try:
            return json.load(open(p))
        except Exception:
            pass
    try:
        r = requests.get(NQ.format(d=day.strftime("%Y-%m-%d")), headers=HEAD, timeout=20)
        r.raise_for_status()
        rows = (r.json().get("data") or {}).get("rows") or []
        os.makedirs(CACHE, exist_ok=True)
        json.dump(rows, open(p, "w"))
        return rows
    except Exception:
        if os.path.exists(p):
            try:
                return json.load(open(p))
            except Exception:
                return []
        return []


def load_state() -> dict:
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--peek", action="store_true")
    ap.add_argument("--max-age-min", type=int, default=240)
    ap.add_argument("--refresh", action="store_true", help="ignore day cache")
    a = ap.parse_args(argv)

    now = datetime.now(ET)
    state = load_state()
    items = []
    events = []

    for off in range(-1, LOOKAHEAD_DAYS + 1):
        day = (now + timedelta(days=off)).date()
        for row in day_rows(datetime(day.year, day.month, day.day), refresh=a.refresh):
            if clean(row.get("country")) not in ("United States", "USA", "US"):
                continue
            t = clean(row.get("gmt"))
            if not re.match(r"^\d{2}:\d{2}$", t):
                continue
            hh, mm = map(int, t.split(":"))
            ts = datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET)
            title = clean(row.get("eventName"))
            cons = clean(row.get("consensus"))
            prev = clean(row.get("previous"))
            actual = clean(row.get("actual"))
            impact = classify(title, cons)
            if impact not in ("high", "medium"):   # user scope: USD high + medium only
                continue
            events.append({"ts": ts, "title": title, "impact": impact,
                           "cons": cons, "prev": prev, "actual": actual})

    # dedupe: same event can appear twice (e.g. a % row and a K row) — keep the richest
    uniq = {}
    for e in events:
        k = (e["ts"], e["title"])
        if k not in uniq or (not uniq[k]["cons"] and e["cons"]):
            uniq[k] = e
    events = sorted(uniq.values(), key=lambda e: (e["ts"], 0 if e["impact"] == "high" else 1))

    # ---------- reminders (future only) ----------
    for e in events:
        eta = (e["ts"] - now).total_seconds() / 60.0
        if eta <= 0:
            continue
        for tier in TIERS[e["impact"]]:
            if not (tier - BAND <= eta <= tier):
                continue
            key = f'rem{tier}|{e["ts"]:%Y-%m-%d}|{e["title"]}'
            if not a.peek and key in state:
                continue
            hrs = eta / 60.0
            items.append({
                "kind": "reminder", "event": e["title"], "impact": e["impact"],
                "time_et": e["ts"].strftime("%Y-%m-%d %H:%M ET"),
                "eta_min": round(eta),
                "eta_human": f"{hrs:.1f} jam" if hrs >= 1 else f"{round(eta)} menit",
                "forecast": e["cons"], "previous": e["prev"], "tier_min": tier,
                "_key": key,
            })

    # ---------- releases (clock-gated) ----------
    for e in events:
        if e["ts"] > now or (now - e["ts"]) > timedelta(minutes=a.max_age_min):
            continue
        if not e["actual"] or e["actual"] in ("-", "\u2014"):
            continue
        key = f'rel|{e["ts"]:%Y-%m-%d}|{e["title"]}'
        if not a.peek and key in state:
            continue
        av, cv = num(e["actual"]), num(e["cons"])
        surprise = round((av - cv) / abs(cv) * 100, 2) if av is not None and cv not in (None, 0) else None
        items.append({
            "kind": "release", "event": e["title"], "impact": e["impact"],
            "time_et": e["ts"].strftime("%Y-%m-%d %H:%M ET"),
            "actual": e["actual"], "consensus": e["cons"], "previous": e["prev"],
            "surprise_pct": surprise,
            "direction": None if surprise is None else ("above_consensus" if surprise > 0 else "below_consensus"),
            "_key": key,
        })

    if items:
        items.sort(key=lambda i: (0 if i["kind"] == "release" else 1,
                                  0 if i["impact"] == "high" else 1,
                                  i.get("time_et", "")))
        items = items[:8]
        for it in items:                      # only what we actually deliver is marked seen
            state[it.pop("_key")] = now.isoformat(timespec="seconds")
        if not a.peek:
            os.makedirs(CACHE, exist_ok=True)
            json.dump(state, open(STATE, "w"), indent=1)
        print(json.dumps({"ok": True, "asof": now.isoformat(timespec="seconds"),
                          "count": len(items), "items": items}, ensure_ascii=False))
    else:
        print("NO_NEW_RELEASE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
