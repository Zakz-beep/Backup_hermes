def evaluate(data):
    alerts = []

    ram = data["memory"]["used_percent"]
    disk = data["disk_root"]["used_percent"]
    load = data["cpu"]["load_average_1_5_15"][0]
    cores = data["cpu"]["cores"]

    if ram >= 90:
        alerts.append(("CRITICAL", f"RAM terpakai {ram}%"))
    elif ram >= 85:
        alerts.append(("WARNING", f"RAM terpakai {ram}%"))

    if disk >= 95:
        alerts.append(("CRITICAL", f"Disk terpakai {disk}%"))
    elif disk >= 85:
        alerts.append(("WARNING", f"Disk terpakai {disk}%"))

    load_per_core = load / cores if cores else load
    if load_per_core >= 1.5:
        alerts.append(("CRITICAL", f"CPU load per core {load_per_core:.2f}"))
    elif load_per_core >= 1.0:
        alerts.append(("WARNING", f"CPU load per core {load_per_core:.2f}"))

    for service, status in data["services"].items():
        if status != "active":
            alerts.append(("CRITICAL", f"{service} berstatus {status}"))

    if any(level == "CRITICAL" for level, _ in alerts):
        status = "CRITICAL"
    elif alerts:
        status = "WARNING"
    else:
        status = "HEALTHY"

    return status, alerts
