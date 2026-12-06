---
name: skills-repo-maintenance
description: Audit, update, and discover new tools/MCPs/skills/context docs in ~/skills_bot_ai after a pull — diff classification, deps check, parallel subagent smoke tests, OpenViking sync, and MEMORY.md update.
version: 2.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [maintenance, tooling, market-data, repo-update, openviking]
    related_skills: [quant-research-playbook, quant-subagent-orchestration, alpaca-options-quant, hyperliquid-ohlcv, yfinance-ohlcv]
---

# Skills Repo Maintenance v2.0

`__HOME__/skills_bot_ai` is the local toolkit backing Hermes's quantitative research skills. Upstream is authored on a Windows machine and pulled onto this Linux VPS, so every update can introduce new CLIs, MCP servers, skills, context docs, Python dependencies, or Windows-only path commands.

Always use the automated auditor `__HOME__/.hermes/scripts/skills_repo_diff.py` (also bound to Telegram quick command `/repodiff`) so you never miss what changed or what tools are new.

## When to Use

- Alviansyah asks to update/pull `skills_bot_ai`, check for updates, or ask *"ada tool/fitur baru apa?"*.
- Any skill command fails with a Windows path, missing Python module, or unknown flag.
- Periodically to verify `unmapped_tools` or unindexed `context/*.md` docs.

## Standard Update & New-Tool Discovery Pipeline

### 1. Pre-Pull Baseline & Overlap Check
Capture the current `HEAD` before pulling, then preview upstream changes:
```bash
OLD_HEAD=$(git -C __HOME__/skills_bot_ai rev-parse --short HEAD)
__HOME__/skills_bot_ai/.venv/bin/python __HOME__/.hermes/scripts/skills_repo_diff.py --fetch --format compact
```
Inspect the JSON output:
- `commits_in_range`: how many commits `HEAD` is behind `origin/main` + commit subjects.
- `safe_ff_pull`: `true` if `overlap_files` is empty.
- If `overlap_files` is non-empty, inspect the diff on those overlapping files before stashing/committing local Linux fixes (`git stash push -m "local-linux-fixes"` or commit as `chore: linux paths`).

### 2. Pull Safely & Classify What Just Arrived
If `commits_in_range > 0` and `safe_ff_pull == true`:
```bash
git -C __HOME__/skills_bot_ai pull --ff-only
__HOME__/skills_bot_ai/.venv/bin/python __HOME__/.hermes/scripts/skills_repo_diff.py --since "$OLD_HEAD" --format compact
```
Read `changes` and `inventory_audit` from the post-pull report:
- `new_tools` / `modified_tools`: newly added or updated `tools/*.py` / `*_cli.py`
- `new_mcp_servers` / `modified_mcp_servers`: new/changed `*mcp.py` servers
- `new_skills` / `modified_skills`: new/changed `skills/*/SKILL.md`
- `new_context_docs` / `modified_context_docs` (`openviking_reingest_needed: true`): new/updated `context/*.md`, `AGENTS.md`, or `research/*/README.md`
- `dependency_files_changed` & `missing_venv_imports`: any third-party module imported in repo Python files that is missing in `__HOME__/skills_bot_ai/.venv`
- `windows_path_hits`: any `d:\Pribadi` or `powershell` leftovers in `skills/` or `context/`
- `unmapped_tools`: CLIs under `tools/` not yet referenced in `MEMORY.md` or `quant-research-playbook/SKILL.md`

### 3. Fix Portability & Dependencies (If Flagged)
- **Missing deps**: If `missing_venv_imports` is non-empty, check `pyproject.toml` and install into `__HOME__/skills_bot_ai/.venv/bin/pip` (ask before heavy system packages if needed).
- **Windows paths**: If `windows_path_hits_count > 0`, find lines with `grep -rn -iE 'd:\\Pribadi|powershell' __HOME__/skills_bot_ai/skills __HOME__/skills_bot_ai/context`, rewrite them to Linux bash (`cd __HOME__/skills_bot_ai && .venv/bin/python tools/<cli>.py <args>`), and check for twin `SKILL.md` copies (`repo root` vs `skills/<name>/`).

### 4. Verify Health & Parallel Smoke-Test New Tools
Run `--help` sweep and unit tests:
```bash
cd __HOME__/skills_bot_ai
for c in alpaca_options_cli.py tools/*.py; do .venv/bin/python "$c" --help >/dev/null 2>&1 && echo "OK   $c" || echo "FAIL $c"; done
.venv/bin/python -m pytest -q test_alpaca_options_quant.py test_skills_tools.py
```
If `new_tools` or `modified_tools` has `≥ 2` tools, use `delegate_task` (shared `group: "repo_smoke"`, see `quant-subagent-orchestration`) to run live smoke tests on each new tool in parallel and read the new `SKILL.md` + `context/*.md` guardrails, capturing 2–3 real live values per tool as proof.

### 5. Sync OpenViking Knowledge Base (`openviking_reingest_needed`)
Whenever `new_context_docs` or `modified_context_docs` is non-empty, index the new/updated files into `viking://resources/skills_bot_ai/`:
- For new files in `context/`:
  `__HOME__/.local/bin/ov add-resource __HOME__/skills_bot_ai/context/<file>.md --to viking://resources/skills_bot_ai/context/<file>.md --tags "domain=quant,source=skills_bot_ai,type=context" --wait`
- For updated existing files (already at a target URI), remove the old resource URI first with `__HOME__/.local/bin/ov rm <uri>` (confirm exact URI via `ov tree viking://resources/skills_bot_ai`), then re-add with `--wait`, or add new `research/<study>/README.md` to `viking://resources/skills_bot_ai/research/<study>.md`.
- Verify with `__HOME__/.local/bin/ov find "<new topic keywords>" --compact true`.

### 5b. Propose Realtime Event Triggers for New Tools (`event_engine` MCP)
Whenever `new_tools` is non-empty after a pull:
1. Run `--help` + one live `--format compact` call on each new tool to inspect its JSON schema and key signals (`regime`, `zscore`, `signal`, `prob`, `price`, etc.).
2. Design **1–2 concrete `cli_probe` rule specs** (with `interval_seconds >= 300`, `market_hours_only` when US equity/options-specific, `extract_path`, and `trigger_mode: "on_change"` or `"threshold"`).
3. Validate each proposed spec via `event_rule_test(rule_spec)` (proving `extract_path` resolves cleanly), and present the proposed trigger(s) in your *"What's New"* Telegram report so Alviansyah can confirm (*"oke pasang"*) before calling `event_rule_add`.

### 6. Sync Hermes Map & Report "What's New"
1. If `new_mcp_servers` appeared, test its stdio JSON-RPC handshake (`initialize` + `tools/list`) and ask Alviansyah before adding a new `mcp_servers` entry to `~/.hermes/config.yaml` (and restarting `hermes-gateway`).
2. Update `__HOME__/.hermes/memories/MEMORY.md` and `__HOME__/.hermes/skills/quant/quant-research-playbook/SKILL.md` so `unmapped_tools` stays empty and new skills/commands are routed properly.
3. Reply to Alviansyah grouped by **What's New** (capabilities, runnable commands, live smoke-test numbers, OpenViking/MCP sync status, and explicit caveats for read-only/delayed feeds).

## Pitfalls
- **Separate "feed unreachable" from "feed misconfigured"**: If a live test times out, test `curl -4` vs IPv6 and a control host before editing keys. Treat missing upstream blocks (e.g. NASA FIRMS direct TCP timeout) as *no data*, never *zero events*.
- **`.env` holds live credentials**: Mode `0600`, gitignored — never `git add` or print secret values.
- **Verify `chg_pct` & `--tail` defaults**: `quote`-style `chg_pct` fields lag and default `--tail` truncates windows; cross-check before quoting numbers as fact.
