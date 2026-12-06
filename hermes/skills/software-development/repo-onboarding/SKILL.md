---
name: repo-onboarding
description: "Clone, install, verify, and summarize an unfamiliar repo."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [repository, install, setup, venv, docs, onboarding]
    related_skills: [codebase-inspection, github]
---

# Repo Onboarding: Clone, Install, Verify, Summarize

Use when the user hands over a repo URL with "install this", "set this up", "read the docs", or "what does this project do". The deliverable is an installed, smoke-tested tree plus a doc digest — not a description of what you would install.

## When to Use

- User pastes a GitHub/GitLab URL and says install, clone, set up, or "read the .md files"
- You need to evaluate an unfamiliar toolkit before adopting any of it
- A repo ships CLI tools and you must prove they run in this environment

## Procedure

1. **Clone shallow into a predictable place.** `git clone --depth 1 <url> ~/<repo>`; skip full history unless the task needs it. Remove a stale checkout first (`rm -rf`) so leftovers don't mask results.
2. **Map the tree before running anything.** `find . -path ./.git -prune -o -type f -print | sort` — gives entrypoints, tool dirs, tests, and every doc in one shot.
3. **Read the docs in authority order:** README (setup + usage) -> AGENTS.md / CONTRIBUTING (agent rules, read-only guarantees, token rules) -> root SKILL.md -> `context/` or `docs/` -> per-skill/per-module `SKILL.md`. These often carry guardrails ("no synthetic data", "read-only", "compact format") that override your defaults.
4. **Isolate the environment.** `python3 -m venv .venv` inside the repo, then install into `.venv/bin/pip`. Never install into the system interpreter.
5. **Install dependencies before the package.** Try `pip install -e .`; if packaging is broken (see pitfalls), install the declared runtime deps explicitly and run entrypoints as files. Working beats editable.
6. **Smoke-test every entrypoint that needs no credentials**, with real, tiny calls (`--help`, a 1-symbol quote, `list` on an empty dir). Unauthenticated paths prove the install without secrets.
7. **Run the test suite** (`pip install -q pytest; python -m pytest -q`) — passing tests are the strongest install evidence. Report the count, not just "tests pass".
8. **Report in the user's language**, in three blocks: STATUS (what is installed/verified, exact venv path, failing step + why), DOC SUMMARY (one short paragraph per .md, keeping formulas, conventions, and guardrail rules intact), NOTES (what is blocked and what needs a key/env var, plus any offer to register bundled skills).

## Pitfalls

- **`pip install -e .` fails on flat-layout repos** with "Multiple top-level packages/modules discovered in flat-layout" — setuptools refuses to guess when several importable modules sit at the root next to `tools/`, `tests/`. Do not spend time doctoring packaging: install deps into the venv and invoke scripts directly (`python tools/x_cli.py ...`), which is how such READMEs tell you to run them anyway. Only add `[tool.setuptools] py-modules = [...]` if the user actually wants the console scripts.
- **README commands are often the author's machine**: Windows `d:\...\python.exe` paths, PowerShell `&` call operator, or personal project dirs. Translate to repo-relative commands and say you did; do not copy them verbatim into a bash session.
- **Bundled `skills/` are not installed skills.** A repo with `skills/<name>/SKILL.md` just ships text. Do not silently copy them into `~/.hermes/skills` (their commands point at the author's paths); offer, and on acceptance rewrite paths to the local venv and repo root.
- **Don't call it installed when a subsystem needs credentials.** Separate "verified with live calls" from "blocked on APCA_API_KEY_ID / token / login", name the missing env var, and check for one with `env | grep -c <VAR>` before asking the user.
- **Don't pad the doc digest with preamble.** The user asked what the repo is; lead with the status of the install, then the docs. Skip narrating tool calls.

## Verification Checklist

- [ ] venv path exists and deps import (`python -c "import numpy, scipy"`)
- [ ] at least one live call per credential-free CLI returned real data
- [ ] test suite run, count reported
- [ ] every .md read and summarized, guardrails surfaced
- [ ] blocked paths named with the exact env var required
