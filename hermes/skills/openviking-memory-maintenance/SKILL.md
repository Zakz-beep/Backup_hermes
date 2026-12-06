---
name: openviking-memory-maintenance
description: Audit, migrate, purge and verify OpenViking memories.
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [memory, openviking, purge, preferences]
    related_skills: [obsidian]
---

# OpenViking memory maintenance

## When to Use

Use when the user asks what you remember, asks you to forget or purge something, reports
a memory that is not theirs, or a preference looks stale or duplicated.

## Locate

Store root: `~/.openviking/data/viking/default/user/default/`

- `memories/profile.md` — identity, language, standing facts
- `memories/preferences/<name>/` — per-person preference files. The same person can have
  two folders that differ only by space vs underscore; check both before concluding a
  memory is missing.
- `memories/entities/`, `memories/events/<yyyy>/<mm>/<dd>/`, `memories/patterns/`
- `memories/peers/<platform>.<id>/` — memories scoped to one chat
- CLI: `openviking status`, `openviking reindex <uri> --mode semantic_and_vectors --wait true`

## Purging a memory

1. **Read every file before deleting it.** A misattributed folder usually contains this
   user's real preferences filed under the wrong name — migrating them costs two minutes,
   deleting them loses rules the user asked for and will ask for again.
2. Migrate anything still true into `preferences/<correct name>/`, merging into the
   existing file instead of creating a second copy of the same rule.
3. Delete the folder or file.
4. Fix stragglers: `grep -ril '<term>' memories/` — `profile.md` and `entities/*.md`
   routinely embed the name inside a sentence ("SPY is the ETF <name> analyses").
5. Reindex so the vectors stop returning the deleted text.
6. Verify both: the grep returns 0 and `openviking status` still reads Connected (Healthy).
7. Report what still matches, and why: `sessions/*/messages.jsonl` plus `task_store` hold
   conversation archives. Deleting those erases the record of the purge itself — ask
   before touching them, and never present a partial purge as complete.

## Pitfalls

- **`viking_remember` submits a source for extraction; it does not create a file.** Confirm
  with `viking_search` / `viking_read` before telling the user a fact is saved.
- **Server launch needs `env -u PYTHONPATH`** — Hermes's `mcp` 2.x shadows the venv's
  `mcp` 1.30 and the import fails with `ModuleNotFoundError: mcp.server.fastmcp`.
- **`~/.openviking/ovcli.conf` and `ovcli.conf.Akbar` must stay byte-identical**; the
  installer wrote one and Hermes reads the other, so a one-sided edit fails auth later.
- **Scope the reindex to `viking://user/default/memories`**, not the whole store — a full
  reindex re-embeds session archives and takes far longer for no benefit.
- **Prefer patching an entry over appending a second one.** Duplicated rules are how the
  store drifts out of sync with what the user actually said.
