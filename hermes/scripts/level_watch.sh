#!/usr/bin/env bash
# Cron monitor wrapper for the level-alert watchlist.
# Emits JSON when a level is crossed, otherwise NO_LEVEL_HIT (stable output → agent skipped).
set -u
exec __HOME__/skills_bot_ai/.venv/bin/python \
  __HOME__/skills_bot_ai/tools/level_alert.py "$@"
