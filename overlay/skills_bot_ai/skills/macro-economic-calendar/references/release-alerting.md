# Scheduled-release alerting (economic calendar)

Goal: tell the user *before* a data release and *when* the actual prints, with actual vs consensus vs previous — not a narrative of what might happen.

Working implementation: `tools/macro_release_watch.py`, gated by a Hermes cron `monitor` (see the `hermes-cron-briefing` skill for the job wiring).

## Source selection (tested, in order of usability)

- **Nasdaq calendar API — primary.** `https://api.nasdaq.com/api/calendar/economicevents?date=YYYY-MM-DD` returns `rows[]` with `gmt` (ET clock time), `country`, `eventName`, `actual`, `consensus`, `previous`. One HTTP call per day; cache each day file ~30 min (`~/.hermes/cache/macro_release/day_*.json`) or a 5-minute cron becomes 8 calls every tick. Needs a browser-like User-Agent; without one you get an HTML challenge.
- **ForexFactory weekly JSON — avoid under polling.** `ff_calendar_thisweek.json` returns schedule/forecast/previous/impact but **no actuals at all**, it answers **HTTP 429** once you poll it every few minutes, and `ff_calendar_nextweek.json` 404s. It is fine for a one-shot human read, not for a watchdog.
- Investing.com / TradingView calendar endpoints: 403 from a datacenter IP. Do not build on them.

## The trap that makes naive alerts lie

The Nasdaq day payload **pre-fills `actual` for events whose clock time has not arrived** (observed: tomorrow's Initial Jobless Claims already populated, and 14:00 ET events filled at 10:20 ET). Presence of an `actual` string therefore proves nothing.

Rule: **gate every release on the scheduled clock** — `datetime(day, HH, MM, tz=ET) <= now` — and never on `actual` being non-empty. Otherwise the job announces figures that have not been published yet, which is worse than staying silent.

Second consequence: the same relaxed payload is useful for the *schedule* (future days come back with empty `&nbsp;` actuals), so one source can serve both reminders and releases.

## Impact classification

The Nasdaq feed has no impact field. Classify locally from the title:

- `high`: nonfarm, unemployment rate, CPI, PCE, FOMC, Fed chair/Powell, rate decision, GDP, PPI, retail sales, ISM, ADP, JOLTS, jobless claims, consumer confidence, crude oil inventories, durable goods, housing starts, existing/new home sales, Philly Fed, Empire State, Challenger, average hourly earnings, participation rate, Michigan consumer, trade balance.
- `medium`: anything else that carries a consensus.
- `skip`: auction, speaks/speech, holiday — these flood the feed and carry no surprise.

## Newsroom rules the script must enforce

- **Dedupe by `(date, time, title)`.** The feed ships the same event twice with different units (e.g. a % row and a K row); keep the row that carries a consensus.
- **Cap the payload** (~6–8 items per tick, sorted release-first then high-impact-first). A busy 08:30 ET slot can emit a dozen sub-components (ISM business activity / employment / new orders / prices) and one message per line is spam.
- **Surprise %** = `(actual - consensus)/|consensus|`, only when consensus parses and is non-zero. Empty consensus ⇒ report actual vs previous, never a fake 0% surprise.
- **Parse units before comparing**: `76K`, `3.288M`, `1.730B`, `5.6%` must be normalised (`k/m/b` suffix) or the surprise is off by 1000x.

## Reminder tiers that stayed useful

- high impact: T-24h, T-2h, T-30m
- medium: T-2h

Fire inside a band slightly wider than the poll interval (a 6-minute band for a 5-minute cron) so a tick is never skipped over, and store `rem{tier}|date|event` in the state file so each tier fires exactly once.
