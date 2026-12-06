#!/usr/bin/env bash
# Cron monitor wrapper: capture the completed session + weekly macro into the rolling context.
set -u
exec __HOME__/skills_bot_ai/.venv/bin/python \
  __HOME__/skills_bot_ai/tools/market_context.py --tickers GLD,SLV,USO,QQQ,SPY,AMD "$@"
