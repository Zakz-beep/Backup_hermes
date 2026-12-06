#!/usr/bin/env python3
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone

def service_status(name):
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-active", name],
            capture_output=True, text=True, timeout=5
        )
        return result.stdout.strip() or "unknown"
    except Exception as exc:
        return f"check_error: {exc}"

def memory_info():
    values = {}
    with open("/proc/meminfo", "r") as file:
        for line in file:
            key, value = line.split(":", 1)
            values[key] = int(value.strip().split()[0]) * 1024

    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", 0)
    swap_total = values.get("SwapTotal", 0)
    swap_free = values.get("SwapFree", 0)

    return {
        "total_bytes": total,
        "available_bytes": available,
        "used_percent": round((total - available) / total * 100, 1) if total else None,
        "swap_total_bytes": swap_total,
        "swap_used_bytes": swap_total - swap_free
    }

def main():
    disk = shutil.disk_usage("/")
    try:
        load = os.getloadavg()
    except OSError:
        load = None

    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "cpu": {
            "cores": os.cpu_count(),
            "load_average_1_5_15": load
        },
        "memory": memory_info(),
        "disk_root": {
            "total_bytes": disk.total,
            "free_bytes": disk.free,
            "used_percent": round((disk.total - disk.free) / disk.total * 100, 1)
        },
        "services": {
            "hermes_gateway": service_status("hermes-gateway"),
            "openviking": service_status("openviking")
        }
    }

    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    main()
