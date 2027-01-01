"""Host/cgroup RAM availability shared by CLI adapters; standard library only."""
import os
from pathlib import Path
import re
import subprocess
import sys


def _macos_available_mib():
    """Estimate reclaimable RAM from a single Darwin VM snapshot."""
    try:
        output = subprocess.run(
            ["/usr/bin/vm_stat"], check=True, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, encoding="ascii", timeout=2,
            env={**os.environ, "LC_ALL": "C"},
        ).stdout
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None

    size = re.search(r"page size of ([1-9][0-9]*) bytes", output)
    counters = dict(re.findall(
        r"^Pages (free|inactive):[ \t]*([0-9]+)\.?[ \t]*$", output, re.MULTILINE))
    if not size or len(counters) != 2:
        return None
    # Other counters (e.g. purgeable pages) can overlap these queues.
    pages = int(counters["free"]) + int(counters["inactive"])
    return pages * int(size.group(1)) / (1024 * 1024)


def available_memory_mib(meminfo_path=Path("/proc/meminfo"),
                         cgroup_root=Path("/sys/fs/cgroup")):
    """Best-effort available physical memory without another dependency."""
    candidates = []
    try:
        values = {}
        for line in meminfo_path.read_text(encoding="ascii").splitlines():
            key, separator, value = line.partition(":")
            if separator:
                values[key] = int(value.strip().split()[0]) / 1024
        if "MemAvailable" in values:
            candidates.append(values["MemAvailable"])
    except (OSError, ValueError, IndexError):
        pass

    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        if not candidates and pages > 0 and page_size > 0:
            candidates.append(pages * page_size / (1024 * 1024))
    except (AttributeError, OSError, ValueError):
        pass

    if not candidates and sys.platform == "darwin":
        available = _macos_available_mib()
        if available is not None:
            candidates.append(available)

    for limit_path, usage_path in (
        (cgroup_root / "memory.max", cgroup_root / "memory.current"),
        (cgroup_root / "memory" / "memory.limit_in_bytes",
         cgroup_root / "memory" / "memory.usage_in_bytes"),
    ):
        try:
            limit_text = limit_path.read_text(encoding="ascii").strip()
            if limit_text == "max":
                continue
            limit = int(limit_text)
            usage = int(usage_path.read_text(encoding="ascii").strip())
            # Some cgroup-v1 hosts expose an enormous sentinel for no limit.
            if 0 < limit < 1 << 60:
                candidates.append(max(0, limit - usage) / (1024 * 1024))
                break
        except (OSError, ValueError):
            continue
    return round(min(candidates), 2) if candidates else None
