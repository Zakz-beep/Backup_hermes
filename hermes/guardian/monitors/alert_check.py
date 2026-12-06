#!/usr/bin/env python3
import json
import sys
from pathlib import Path

BASE = Path.home() / ".hermes" / "guardian"
LOG = BASE / "logs" / "system_check_clean.jsonl"

sys.path.insert(0, str(BASE / "monitors"))
from guardian_rules import evaluate

def main():
    if not LOG.exists():
        print("ERROR: File log tidak ditemukan.")
        return 1

    lines = LOG.read_text(encoding="utf-8").splitlines()
    if not lines:
        print("ERROR: File log kosong.")
        return 1

    try:
        data = json.loads(lines[-1])
        status, alerts = evaluate(data)
    except (json.JSONDecodeError, KeyError, IndexError, TypeError, ZeroDivisionError) as exc:
        print("ERROR: Data tidak valid:", exc)
        return 1

    print("ARUNA SYSTEM GUARDIAN")
    print("Timestamp:", data.get("timestamp_utc", "unknown"))
    print("STATUS:", status)

    if not alerts:
        print("Tidak ditemukan kondisi abnormal.")
    else:
        for severity, message in alerts:
            print(f"[{severity}] {message}")

    print("Mode: READ-ONLY")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
