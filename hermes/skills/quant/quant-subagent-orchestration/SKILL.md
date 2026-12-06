---
name: quant-subagent-orchestration
description: Orchestrate parallel and hierarchical quant subagents via delegate_task (batch sweeps, structured output_schema, grouping, live steer/continue, depth-2 leads).
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [subagents, delegation, quant, parallel, orchestration]
    related_skills: [quant-research-playbook, skills-repo-maintenance]
---

# Quant Subagent Orchestration (`delegate_task`)

Configured gateway limits in `~/.hermes/config.yaml`:
- `max_concurrent_children: 6`
- `max_spawn_depth: 2` (`orchestrator_enabled: true` — depth-1 leads can spawn depth-2 leaf workers)
- `prefix_stagger_seconds: 5` (siblings wait briefly for the first child's stream to warm prompt cache)
- `independent_completions: true` (`group` is required on each task in a batch)
- `max_iterations: 100`, `child_timeout_seconds: 600` (inactivity cap, not wall-clock), `gateway_mode: auto`

## When to Delegate vs Run Directly

- **Delegate (`delegate_task`)**: Multi-desk morning/evening synthesis, multi-ticker sweeps (`≥ 3` tickers), parallel parameter/backtest experiments, or post-pull multi-tool smoke testing + OpenViking audit.
- **Do NOT delegate**: Single CLI calls, 1-2 quick lookups, or mechanical loops with no reasoning (`execute_code` or direct terminal is faster and cheaper).

## Non-Negotiable Dispatch Rules

1. **Self-contained `context`**: Children see ZERO parent history. Always include:
   - Exact Python path: `__HOME__/skills_bot_ai/.venv/bin/python`
   - Repo path: `__HOME__/skills_bot_ai`
   - Output style (`--format compact`, concise numbers + provenance, Indonesian/English as needed)
   - Relevant quant guardrails (e.g., never fabricate prices, quote causal HMM `causal_state_probs`, distinguish `indicative` vs `opra`, never confuse `xyz:GOLD` with `GLD` spot).
2. **Choose `group` intentionally**:
   - **Shared `group`** (e.g., `"group": "morning_desk"` on every task): Use when synthesizing one unified reply. Returns **one** consolidated completion message after all tasks finish — avoids burning extra parent turns.
   - **Distinct `group`** (e.g., `"group": "spy"`, `"group": "qqq"`): Use ONLY when you will immediately act on or forward each item the instant it lands.
3. **Use compact `output_schema`** when aggregating numeric results across children so the parent merges clean JSON without parsing prose.
4. **Background turn discipline**: After dispatching a background batch on Telegram, output a crisp 1-line status (*"Lagi jalanin 3 subagent paralel buat macro, options, dan oil/crypto — sebentar."*) and **END YOUR TURN**. Never poll transcript files.
5. **Verify self-reports**: If a child claims it wrote a file, created a chart PNG, or ingested a doc into OpenViking, verify the absolute path or URI before reporting success to Alviansyah.

## Ready-to-Use Quant Batch Templates

### 1. Multi-Desk Morning Synthesis (3 Parallel Children, Shared Group)
```json
{
  "tasks": [
    {
      "group": "desk_brief",
      "goal": "Run macro + SPX SURE + HYG/LQD credit spread check and summarize causal regime",
      "context": "Run via __HOME__/skills_bot_ai/.venv/bin/python in __HOME__/skills_bot_ai: tools/macro_cli.py --format compact, tools/spx_regime_cli.py regime --source live --range 2y --tail 3 --format compact, tools/credit_spread_cli.py --format compact. Check ~/.hermes/cache/market_context/last7.md if present. Return exact numbers and provenance.",
      "output_schema": {
        "type": "object",
        "properties": {
          "vix": {"type": "number"},
          "us10y": {"type": "number"},
          "spx_regime": {"type": "string"},
          "sure_70_30_pct": {"type": "number"},
          "credit_band": {"type": "string"},
          "key_risk": {"type": "string"}
        },
        "required": ["spx_regime", "sure_70_30_pct", "credit_band", "key_risk"]
      }
    },
    {
      "group": "desk_brief",
      "goal": "Analyze SPY & QQQ options dealer flow and key levels",
      "context": "Use alpaca_options_full_analysis MCP tool for SPY and QQQ (or alpaca_options_cli.py analyze), plus __HOME__/skills_bot_ai/.venv/bin/python tools/ticker_level_map.py SPY --iv. Note indicative vs opra provenance, net GEX, gamma flip, call/put walls, RR25, and Heston Feller status.",
      "output_schema": {
        "type": "object",
        "properties": {
          "spy_spot": {"type": "number"},
          "spy_net_gex": {"type": "string"},
          "spy_flip": {"type": "number"},
          "qqq_flip": {"type": "number"},
          "flags": {"type": "array", "items": {"type": "string"}}
        },
        "required": ["spy_net_gex", "flags"]
      }
    },
    {
      "group": "desk_brief",
      "goal": "Check joint Oil HMM causal regime + Hyperliquid BTC/xyz:GOLD/xyz:SILVER positioning",
      "context": "Run __HOME__/skills_bot_ai/.venv/bin/python tools/oil_hmm_cli.py regime --instrument joint --interval 1d --range 2y --format compact and tools/hyperliquid_cli.py markets --format compact. Quote causal_state_probs and next_bar_forecast_probs; flag funding APR >+30% or <-15%.",
      "output_schema": {
        "type": "object",
        "properties": {
          "oil_state": {"type": "string"},
          "oil_prob": {"type": "number"},
          "btc_price": {"type": "number"},
          "crowded_funding": {"type": "array", "items": {"type": "string"}}
        },
        "required": ["oil_state", "oil_prob"]
      }
    }
  ]
}
```

### 2. Multi-Ticker Watchlist Level & Kalman/ORB Sweep (Up to 6 Parallel Children)
- Fan out 1 task per ticker (`SPY`, `QQQ`, `AMD`, `GLD`, `SLV`, `USO`) with shared `"group": "watchlist_sweep"` calling `ticker_level_map.py <SYM> --iv` and `kalman_orb_cli.py <SYM>`. Keep `max_concurrent_children <= 6`.

### 3. Depth-2 Hierarchical Research (`max_spawn_depth: 2`)
- Use ONLY when a problem naturally splits into 2 leads that each fan out 2–3 sub-tasks (e.g., Lead A = Equities/Vol research across SPY/QQQ/IWM; Lead B = Energy/Metals research across CL/BZ/NG/GLD).
- Budget discipline: 2 leads × 2–3 leaf children = 4–6 total leaves. Tell depth-1 leads explicitly in `context` to aggregate their workers' JSON and return a single verified synthesis.

### 4. Post-Repo-Update Parallel Smoke-Test Fleet
- After pulling `skills_bot_ai` with multiple new tools, dispatch parallel children (shared `"group": "repo_audit"`): one to run `pytest` + `--help` checks, and 1–2 others to live smoke-test new CLIs and inspect new `context/*.md` guardrails.

## Live Control Actions (`delegate_task`)

- `{"action": "list"}` — inspect running `subagent_id`s, status, and live transcript paths (`~/.hermes/cache/delegation/live/<id>/task-<n>.log`).
- `{"action": "steer", "subagent_id": "...", "message": "..."}` — redirect a live child at its next checkpoint without discarding prior tool calls.
- `{"action": "stop", "subagent_id": "..."}` — interrupt a runaway child cleanly (partial output still returns).
- `{"action": "continue", "subagent_id": "...", "message": "..."}` — follow up on a finished child reusing its saved transcript & route (e.g., *"now plot a PNG chart from those calibrated Heston params and verify with vision_analyze"*).
