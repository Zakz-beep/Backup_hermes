#!/usr/bin/env bash
# Cron monitor wrapper: runs the macro release watcher with the repo venv.
# Prints JSON when something is due, otherwise the constant NO_NEW_RELEASE,
# which the Hermes cron monitor treats as "unchanged" and skips the agent.
set -u
exec __HOME__/skills_bot_ai/.venv/bin/python \
  __HOME__/skills_bot_ai/tools/macro_release_watch.py "$@"
