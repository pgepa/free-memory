"""Read the same memory figures that `free` prints."""

from __future__ import annotations

import os
from collections import deque
from dataclasses import dataclass


HISTORY_SECONDS = 15 * 60
SAMPLE_MS = 2000
CRITICAL_RATIO = 0.10
SWAP_PRESSURE = 0.90
NOTIFY_HYSTERESIS = 0.03

# Resident memory is summed per program. Browsers and Electron apps spawn
# many processes that belong to one application the user can close.
APP_NAMES = {
    "firefox": "Firefox",
    "firefox-bin": "Firefox",
    "chrome": "Google Chrome",
    "chromium": "Chromium",
    "chromium-browser": "Chromium",
    "google-chrome": "Google Chrome",
    "grokbuild": "Cursor",
    "code": "Visual Studio Code",
    "code-oss": "Visual Studio Code",
    "electron": "Electron",
    "gnome-shell": "GNOME Shell",
    "gnome-terminal": "Terminal",
    "gnome-terminal.real": "Terminal",
    "nautilus": "Files",
    "soffice.bin": "LibreOffice",
    "snap-store": "App Center",
    "gnome-software": "Software",
    "update-manager": "Software Updater",
    "xdg-desktop-portal": "Desktop portal",
    "pipewire": "PipeWire",
    "wireplumber": "WirePlumber",
}

SCRIPT_NAMES = {
    "update-manager": "Software Updater",
}

# Firefox renames its child processes. They still belong to Firefox.
FIREFOX_COMMS = {
    "WebExtensions",
    "Web Content",
    "Isolated Web Co",
    "Privileged Cont",
    "Socket Process",
    "Utility Process",
    "RDD Process",
    "GMP Process",
}


@dataclass(frozen=True)
class Snapshot:
    total_kib: int
    free_kib: int
    available_kib: int
    buffers_kib: int
    cache_kib: int
    shared_kib: int
    swap_total_kib: int
    swap_free_kib: int

    @property
    def used_kib(self) -> int:
        # procps `free` defines used as total - available.
        return max(self.total_kib - self.available_kib, 0)

    @property
    def buff_cache_kib(self) -> int:
        return self.buffers_kib + self.cache_kib

    @property
    def available_ratio(self) -> float:
        if self.total_kib <= 0:
            return 0.0
        return self.available_kib / self.total_kib

    @property
    def swap_used_kib(self) -> int:
        return max(self.swap_total_kib - self.swap_free_kib, 0)

    @property
    def swap_used_ratio(self) -> float:
        if self.swap_total_kib <= 0:
            return 0.0
        return self.swap_used_kib / self.swap_total_kib


@dataclass(frozen=True)
class Program:
    name: str
    rss_kib: int
    count: int


def read_meminfo() -> dict[str, int]:
    info: dict[str, int] = {}
    with open("/proc/meminfo", encoding="ascii") as handle:
        for line in handle:
            key, _, rest = line.partition(":")
            info[key] = int(rest.split()[0])
    return info


def read_memory() -> Snapshot:
    info = read_meminfo()
    available = info.get("MemAvailable")
    if available is None:
        available = (
            info.get("MemFree", 0)
            + info.get("Buffers", 0)
            + info.get("Cached", 0)
        )
    return Snapshot(
        total_kib=info.get("MemTotal", 0),
        free_kib=info.get("MemFree", 0),
        available_kib=available,
        buffers_kib=info.get("Buffers", 0),
        cache_kib=info.get("Cached", 0) + info.get("SReclaimable", 0),
        shared_kib=info.get("Shmem", 0),
        swap_total_kib=info.get("SwapTotal", 0),
        swap_free_kib=info.get("SwapFree", 0),
    )


def classify(snapshot: Snapshot, threshold: float) -> str:
    """Return ok, warn, or critical for the current sample."""
    available = snapshot.available_ratio
    swap_full = (
        snapshot.swap_total_kib > 0 and snapshot.swap_used_ratio >= SWAP_PRESSURE
    )
    if available < CRITICAL_RATIO or (available < threshold and swap_full):
        return "critical"
    if available < threshold:
        return "warn"
    return "ok"


def displayed_percent(ratio: float) -> int:
    """Whole percent, truncated so 24.9% does not display as 25%."""
    return max(0, min(100, int(ratio * 100)))


def format_gb(kib: int) -> str:
    return f"{kib / 1024 / 1024:.1f} GB"


def format_mb(kib: int) -> str:
    """Integer mebibytes, matching `free -m`."""
    return f"{kib // 1024} MB"


def format_panel(kib: int) -> str:
    if kib >= 1024 * 1024:
        return f"{kib / 1024 / 1024:4.1f} GB"
    return f"{kib // 1024:4d} MB"


def format_size(kib: int) -> str:
    if kib >= 10 * 1024 * 1024:
        return f"{kib / 1024 / 1024:.0f} GB"
    if kib >= 1024 * 1024:
        return f"{kib / 1024 / 1024:.1f} GB"
    return f"{kib // 1024} MB"


def _script_arg(argv: list[str]) -> str | None:
    for arg in argv[1:]:
        if arg in {"-c", "-m"}:
            return None
        if arg.startswith("-"):
            continue
        return arg
    return None


def executable_name(argv0: str) -> str:
    # Some programs replace the null separators in /proc/pid/cmdline with spaces,
    # so the whole command line arrives as a single field.
    token = argv0.split(" ", 1)[0]
    return os.path.basename(token) or token


def tidy_name(name: str) -> str:
    name = name.strip().rstrip(":")
    if name.lower().startswith("tsserver"):
        return "TypeScript"
    if len(name) > 32:
        return name[:31] + "…"
    return name or "Unknown"


def program_name(comm: str, argv: list[str]) -> str:
    exe = executable_name(argv[0]) if argv else ""
    exe_key = exe.lower()
    comm_key = comm.lower()
    if exe_key in APP_NAMES:
        return APP_NAMES[exe_key]
    if comm_key in APP_NAMES:
        return APP_NAMES[comm_key]

    blob = " ".join(argv).lower()
    if "firefox" in blob or (comm in FIREFOX_COMMS and "chrome" not in blob):
        return "Firefox"
    if "google/chrome" in blob or blob.startswith("chrome ") or exe_key == "chrome":
        return "Google Chrome"

    if exe_key.startswith("python") or comm_key.startswith("python"):
        script = _script_arg(argv)
        if script:
            return tidy_name(SCRIPT_NAMES.get(os.path.basename(script), os.path.basename(script)))
        return "Python"
    if exe_key in {"node", "nodejs"} or comm_key in {"node", "nodejs", "mainthread"}:
        script = _script_arg(argv)
        if script:
            return tidy_name(SCRIPT_NAMES.get(os.path.basename(script), os.path.basename(script)))
        return "Node"
    if exe and " " not in exe:
        return tidy_name(SCRIPT_NAMES.get(exe, exe))
    if comm:
        return tidy_name(comm)
    return tidy_name(exe)


def top_programs(limit: int = 6) -> list[Program]:
    grouped: dict[str, int] = {}
    counts: dict[str, int] = {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            comm = ""
            rss = 0
            with open(f"/proc/{entry.name}/status", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if line.startswith("Name:"):
                        comm = line.split(":", 1)[1].strip()
                    elif line.startswith("VmRSS:"):
                        rss = int(line.split()[1])
            if rss <= 0:
                continue
            with open(f"/proc/{entry.name}/cmdline", "rb") as handle:
                raw = handle.read()
            if not raw.strip(b"\0"):
                continue
            argv = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
        except (OSError, ValueError, IndexError):
            continue
        name = program_name(comm, argv)
        grouped[name] = grouped.get(name, 0) + rss
        counts[name] = counts.get(name, 0) + 1
    ranked = sorted(grouped.items(), key=lambda item: item[1], reverse=True)[:limit]
    return [Program(name, rss, counts[name]) for name, rss in ranked]


class History:
    def __init__(self) -> None:
        self.samples: deque[tuple[float, float]] = deque()

    def add(self, when: float, available_ratio: float) -> None:
        self.samples.append((when, available_ratio))
        cutoff = when - HISTORY_SECONDS
        while self.samples and self.samples[0][0] < cutoff:
            self.samples.popleft()


if __name__ == "__main__":
    current = read_memory()
    print(
        f"total {format_mb(current.total_kib)}  "
        f"used {format_mb(current.used_kib)}  "
        f"free {format_mb(current.free_kib)}  "
        f"shared {format_mb(current.shared_kib)}  "
        f"buff/cache {format_mb(current.buff_cache_kib)}  "
        f"available {format_mb(current.available_kib)}"
    )
    print(
        f"swap {format_mb(current.swap_used_kib)} / {format_mb(current.swap_total_kib)}  "
        f"level {classify(current, 0.25)}"
    )
    for program in top_programs():
        extra = f" x{program.count}" if program.count > 1 else ""
        print(f"  {format_size(program.rss_kib):>8}  {program.name}{extra}")
