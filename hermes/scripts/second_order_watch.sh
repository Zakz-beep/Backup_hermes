#!/usr/bin/env bash
# Cron monitor wrapper: second-order greeks (vanna / charm / volga) state changes.
set -u
exec __HOME__/skills_bot_ai/.venv/bin/python \
  __HOME__/skills_bot_ai/tools/second_order_watch.py --symbols SPY,QQQ,AMD "$@"
