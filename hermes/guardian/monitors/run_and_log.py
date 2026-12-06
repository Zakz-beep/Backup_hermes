#!/usr/bin/env python3
import json
import subprocess
from pathlib import Path

BASE = Path.home() / ".hermes" / "guardian"
MONITOR = BASE / "monitors" / "system_check.py"
LOG = BASE / "logs" / "system_check_clean.jsonl"

def main():
    result = subprocess.run(
        [str(MONITOR)],
        capture_output=True,
        text=True,
        timeout=30,
        check=True
    )

    report = json.loads(result.stdout)

    with LOG.open("a", encoding="utf-8") as file:
        file.write(json.dumps(report, separators=(",", ":")) + "\n")

    print("Pemeriksaan berhasil dicatat.")
    print("Timestamp:", report["timestamp_utc"])
    print("Log:", LOG)

if __name__ == "__main__":
    main()
