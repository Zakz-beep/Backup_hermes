#!/usr/bin/env python3
import json
import sys
from pathlib import Path

BASE = Path.home() / ".hermes" / "guardian"
TEST_DIR = BASE / "tests"
sys.path.insert(0, str(BASE / "monitors"))

from guardian_rules import evaluate

def main():
    filename = sys.argv[1] if len(sys.argv) > 1 else "healthy.json"
    source = TEST_DIR / filename

    if source.parent != TEST_DIR or not source.is_file():
        print("TEST ERROR: File simulasi tidak ditemukan atau tidak valid.")
        return 1

    expected = {
        "healthy.json": "HEALTHY",
        "warning.json": "WARNING",
        "critical.json": "CRITICAL"
    }.get(source.name)

    try:
        data = json.loads(source.read_text(encoding="utf-8"))
        status, alerts = evaluate(data)
    except (json.JSONDecodeError, KeyError, IndexError, TypeError, ZeroDivisionError) as exc:
        print("TEST ERROR:", exc)
        return 1

    print("ARUNA GUARDIAN TEST V2")
    print("File:", source.name)
    print("Expected:", expected or "NOT DEFINED")
    print("Actual:", status)

    for severity, message in alerts:
        print(f"{severity}: {message}")

    passed = expected is not None and status == expected
    print("RESULT:", "PASS" if passed else "FAIL")
    return 0 if passed else 1

if __name__ == "__main__":
    sys.exit(main())
