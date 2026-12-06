#!/usr/bin/env bash
# Daily WTI physical-supply research digest (NASA VIIRS thermal via relay, weather, STAC, price).
set -u
exec __HOME__/skills_bot_ai/.venv/bin/python \
  __HOME__/skills_bot_ai/tools/wti_satellite_eye_cli.py scan --with-price
