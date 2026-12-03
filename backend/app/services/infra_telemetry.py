"""Linux reports visible to this container. Network counters are bytes since interface creation."""

import os
from pathlib import Path


def system_sample():
    sample = {}
    try:
        sample["load_1m"] = os.getloadavg()[0]
        sample["uptime_seconds"] = int(float(Path("/proc/uptime").read_text().split()[0]))
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                sample["ram_available_bytes"] = int(line.split()[1]) * 1024
        interfaces = [p for p in Path("/sys/class/net").iterdir() if p.name != "lo"]
        for counter in ("rx_bytes", "tx_bytes"):
            sample[counter] = sum(int((p / "statistics" / counter).read_text()) for p in interfaces)
    except (OSError, ValueError, AttributeError):
        pass
    return sample
