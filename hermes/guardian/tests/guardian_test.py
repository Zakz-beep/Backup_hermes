#!/usr/bin/env python3
import json
import sys
from pathlib import Path

def evaluate(data):
    alerts = []

    ram = data["memory"]["used_percent"]
    disk = data["disk_root"]["used_percent"]
    load = data["cpu"]["load_average_1_5_15"][0]
    cores = data["cpu"]["cores"]

    if ram >= 90:
        alerts.append("CRITICAL: RAM")
    elif ram >= 85:
        alerts.append("WARNING: RAM")

    if disk >= 95:
        alerts.append("CRITICAL: DISK")
    elif disk >= 85:
        alerts.append("WARNING: DISK")

    load_per_core = load / cores if cores else load
    if load_per_core >= 1.5:
        alerts.append("CRITICAL: CPU")
    elif load_per_core >= 1.0:
        alerts.append("WARNING: CPU")

    for service, status in data["services"].items():
        if status != "active":
            alerts.append(f"CRITICAL: {service}")

    if any(item.startswith("CRITICAL") for item in alerts):
        return "CRITICAL", alerts
    if alerts:
        return "WARNING", alerts
    return "HEALTHY", alerts

def main():
    base = Path(__file__).parent
    filename = sys.argv[1] if len(sys.argv) > 1 else "healthy.json"
    source = base / filename

    if source.parent != base or not source.is_file():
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
    except Exception as exc:
        print("TEST ERROR:", exc)
        return 1

    print("ARUNA GUARDIAN TEST")
    print("File:", source.name)
    print("Expected:", expected or "NOT DEFINED")
    print("Actual:", status)

    for alert in alerts:
        print(alert)

    passed = expected is not None and status == expected
    print("RESULT:", "PASS" if passed else "FAIL")
    return 0 if passed else 1

if __name__ == "__main__":
    sys.exit(main())
