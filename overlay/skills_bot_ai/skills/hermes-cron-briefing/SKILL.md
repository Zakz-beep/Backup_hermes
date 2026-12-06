---
name: hermes-cron-briefing
description: Scheduled Hermes cron job workflows for Telegram market briefings (Macro + Kalman/ORB + Hyperliquid + Alpaca Options) using a single-shot aggregator CLI.
---

# Hermes Cron Job Briefing Skill

Schedule with the deferred tool **`cronjob_manage`** (`tool_search` → `tool_describe` → `tool_call`; actions `create`, `list`, `update`, `pause`, `resume`, `remove`, `run`, `cancel`). There is no `schedule_cronjob` / `list_cronjobs` / `remove_cronjob` tool — reaching for those names costs a turn. Pair it with `tools/cron_briefing_cli.py` so each briefing runs in **one** tool call.

## Aggregator Command (Used Inside Cron Prompts)

```bash
cd __HOME__/skills_bot_ai && .venv/bin/python tools/cron_briefing_cli.py --options-symbol SPY --orb-symbols SPY,BTC --hl-top 5
```

One call, ~13s, ~4 KB JSON with top-level keys `macro`, `graph_intel`, `hyperliquid_top`, `kalman_orb`, `options` — `options` already bundles GEX + skew + term, so a full cross-asset briefing needs no second fetch. Add `--no-options` when Alpaca keys are missing or the options leg errors.

## Creating a Briefing Job

- **`schedule` + `timezone`.** Set `timezone='Asia/Jakarta'` and write the wall clock directly (`0 9 * * *`); do UTC math only when explaining the job. 09:00 WIB = 02:00 UTC = 21:00 ET the previous day — that is a US-close recap plus the overnight session, **not** a pre-Asia brief. Say so when confirming, or the user will expect the wrong content.
- **`deliver='origin'`** for the chat it was created from. `attach_to_session=True` when the user may reply to the briefing (conversational recaps); omit for pure alerts.
- **`enabled_toolsets=['terminal']`** — the job only shells out to the CLI, and the full toolset is re-paid every run.
- **`wrap_response='off'`** so the delivery is the briefing itself instead of a "Cronjob Response:" frame.
- **`prompt` must be fully self-contained.** Cron fires in a fresh session with zero chat context: restate the exact command, the section order, the format ceilings (no pipe tables, no `#` headings, no LaTeX, ≤1,800 chars), the `--no-options` fallback, and "if it fails, name the failing part — never invent numbers". Declare that the final output *is* the message (no preamble, no closing filler).
- **Verify with one fire.** `action='run'` right after creating proves end-to-end delivery on this host; the run happens in the background and arrives as its own message, so do not poll.
- **Match the schedule to the instrument's calendar.** Cash equities and bond ETFs do not print on weekends: use `1-5` for a 09:00 WIB brief that reads daily closes, and keep `* * *` only for crypto/perp content. A weekday-only job also stops the same unchanged numbers being re-delivered every Saturday.
- **List before creating.** Run `cronjob_manage(action='list')` first; this profile already carries a daily 09:00 WIB market brief (`f561aaa3f46f`) and a weekday credit-spread job (`36a4e7d78754`). Update the existing job rather than stacking a near-duplicate.
- **Stagger jobs that would fire in the same minute.** Two 09:00 WIB jobs arrive as consecutive messages and read as one broken briefing; offset the second to `5 9 * * 1-5` and say so, or ask the user which ordering they want.
- **Sizing expectation.** A daily 09:00 WIB recap is ~6 sections; keep each to 2–4 bullets or the 1,800-char ceiling truncates the analysis, not the fluff.

## Rolling market context (monitor mode)

`tools/market_context.py` captures the completed session into `~/.hermes/cache/market_context/` (`daily.jsonl` one line per session date, `last7.md` rolling digest, `week_macro.md`). Cron `16a227685c2f` runs it 04:10 WIB Tue–Sat.

Rules that matter:
- **One line per session date**: the writer drops any existing line with the same session date before appending, so a re-run or a backfill replaces rather than duplicates.
- **Monitor output must be stable**: print `MARKET_CONTEXT_OK` on success and JSON only when the capture is incomplete (`len(prices) < 4`). Never put timestamps or counts in the success path or every tick looks changed.
- **Price sources in order**: Alpaca IEX bars → Stooq CSV → Yahoo. Yahoo 429s hard from a VPS IP, so it cannot be primary; cache each ticker 10 minutes.
- **HIP-3 covers only GOLD/SILVER/AMD** among the watchlist — GLD, SLV, USO, QQQ, SPY exist only as ETFs, so never quote a Hyperliquid price for them.

## Monitor-Gated Alert Jobs (event watchdogs)

For "tell me the moment X happens" jobs, do **not** run the agent every tick. Use `monitor=<script>`: the script runs each tick, its stdout is hashed byte-for-byte, and an unchanged hash skips the agent entirely (no tokens spent). Two rules make this work:

- **`monitor` takes a bare filename under `~/.hermes/scripts/`** — an absolute path is rejected at create time. Put the wrapper there and keep the real logic in the project:

```bash
#!/usr/bin/env bash   # ~/.hermes/scripts/<name>.sh
set -u
exec __HOME__/skills_bot_ai/.venv/bin/python \
  __HOME__/skills_bot_ai/tools/<watcher>.py "$@"
```

The wrapper matters: monitors are launched by Hermes, not by the project venv, so the shebang route (/usr/bin/env bash) plus an explicit venv interpreter is the only reliable way to reach project packages.
- **Output must be byte-stable when nothing happened.** Print one constant sentinel line (`NO_NEW_RELEASE`), never a timestamp, duration, or unsorted dict — any per-tick variation makes every tick look changed and the agent fires forever. Put the volatile fields (`asof`, etc.) only inside the branch that actually emits an event.
- **Keep the fired-set on disk, not in the output.** A small JSON state file keyed by event identity (`date|event`, `rem{tier}|date|event`) suppresses duplicates across ticks and restarts; the monitor's own hash comparison only covers consecutive ticks. Verify with two back-to-back runs: the first emits, the second prints the sentinel.
- **Write state only for items that survive the final trim.** Collected events are routinely sorted and capped (e.g. 8 per message) to stay readable; marking each one seen while collecting means everything past the cap is recorded as delivered and never sent — a release burst silently loses the tail. Attach the key to each item, truncate first, then persist state for the emitted list only.
- **A threshold-crossing alert needs a dead band and a cooldown.** A naive "sign changed versus the previous tick" test fires on every wobble: three indices sitting within a few tenths of their gamma flips produced a dozen `regime_flip` messages in one session, which trains the user to ignore the job. Switch state only when the value clears the threshold by a dead band (~0.5% of price, or one strike), keep a per-symbol per-direction flag so a re-cross inside the same session stays silent unless it clears the band on the other side, and group symbols that fire together into one message rather than one per name.
- **Separate "the price crossed" from "the level moved".** Thresholds recomputed from live data (gamma flips, max pain, VWAP bands) drift on their own as open interest and expiries change. Persist the previous threshold and compare all three — price, threshold, sign. When the threshold travelled further than the price did, report *level shifted* and give the new value; do not narrate a regime change the market never made.
- **The first tick always runs as baseline** even with nothing to report, so the prompt must say "if there is no item, return an empty response" — otherwise the job greets the user with a stray message on creation.
- **Alert prompts still need the anti-fabrication clause.** Ask for actual/consensus/previous verbatim, and forbid naming market direction unless the job actually ran a quote tool first.

## Recommended Cron Schedules (WIB / UTC+7)
- **US Market Open Briefing (20:35 WIB Mon-Fri)**: `35 20 * * 1-5`
  - Prompt: *"Run cron_briefing_cli.py for SPY and BTC, then send a concise, mobile-clean Telegram summary (no tables, bold key levels, highlight GEX flip, Kalman/ORB state, and VIX)."*
- **Crypto 4h Funding & ORB Pulse**: `0 */4 * * *`
  - Prompt: *"Run cron_briefing_cli.py --no-options --orb-symbols BTC,ETH,SOL and flag any extreme funding APR (>30% or <-15%) or ORB breakouts."*
- **US Close Recap (04:05 WIB Tue-Sat)**: `5 4 * * 2-6`

## Guardrails
- **Cron runs on `model.default` from config.yaml, never on the chat's per-session model override.** A job that fails instantly with "no credits remaining" / 401 before any API call means the config default points at a dead provider (e.g. `openai-api` with an exhausted key) while the interactive chat is happily running on another provider. Diagnose with `hermes config get model.default; hermes config get model.provider`, fix with `hermes config set model.default <model>` + `model.provider <provider>` + `model.base_url <url>`, back up `~/.hermes/config.yaml` first, then prove the route with `hermes -z 'Reply with exactly: OK'` before re-firing the job. Never "fix" this by rewriting the job prompt — the prompt is fine.
- **A manual `cronjob(action='run')` transient `prompt` is context, not guaranteed output.** It can be dropped by the job's own briefing format; verify state with `hermes cron list` (`last_status: ok`, "recovered since") instead of expecting the marker text in the delivered message.
- Always deliver to `TELEGRAM_HOME_CHANNEL` (or current Telegram chat).
- Follow Telegram clean-formatting rules: no pipe tables, no `#` headers, no LaTeX, keep under 1,800 chars.
