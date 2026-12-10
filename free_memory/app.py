"""Run the monitor in the top bar and warn when memory runs low."""

from __future__ import annotations

import json
import subprocess
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Notify", "0.7")
from gi.repository import Gio, GLib, Gtk, Notify

from free_memory.indicator import Tray
from free_memory.memory import (
    SAMPLE_MS,
    History,
    Program,
    Snapshot,
    classify,
    displayed_percent,
    format_gb,
    read_memory,
    top_programs,
)
from free_memory.memory import NOTIFY_HYSTERESIS
from free_memory.window import MemoryWindow

ROOT = Path(__file__).resolve().parents[1]
ICON = ROOT / "data" / "io.local.FreeMemory.svg"
LAUNCHER = ROOT / "free-memory"
CONFIG = Path.home() / ".config" / "free-memory" / "settings.json"
APPLICATIONS = Path.home() / ".local" / "share" / "applications" / "io.local.FreeMemory.desktop"
AUTOSTART = Path.home() / ".config" / "autostart" / "io.local.FreeMemory.desktop"
SERVICE = Path.home() / ".config" / "systemd" / "user" / "free-memory.service"

HELP = """\
Usage: free-memory [--background]

Show available memory in the Ubuntu top bar and warn before the system freezes.

  --background   start in the top bar without opening the window
  --help         show this help

The number in the top bar is available memory, the same figure as free -m,
refreshed every 2 seconds. Click the icon for a summary. Choose
"Show chart and programs" for the full window. Middle-click opens that
window directly. The icon turns amber below 25% and red when memory is
critically low. Closing the window leaves the monitor running.
"""


@dataclass
class Settings:
    threshold_percent: int = 25
    notify: bool = True
    autostart: bool = True

    @property
    def threshold(self) -> float:
        return self.threshold_percent / 100


def load_settings() -> Settings:
    try:
        raw = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    try:
        percent = int(raw.get("threshold_percent", 25))
    except (TypeError, ValueError):
        percent = 25
    notify = raw.get("notify", True)
    autostart = raw.get("autostart", True)
    return Settings(
        threshold_percent=min(50, max(10, percent)),
        notify=notify if isinstance(notify, bool) else True,
        autostart=autostart if isinstance(autostart, bool) else True,
    )


def save_settings(settings: Settings) -> None:
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "threshold_percent": settings.threshold_percent,
        "notify": settings.notify,
        "autostart": settings.autostart,
    }
    CONFIG.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def desktop_text(*, background: bool) -> str:
    command = str(LAUNCHER)
    if background:
        command += " --background"
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        "Name=Memory Monitor",
        "GenericName=Memory",
        "Comment=Show available memory and warn before the system runs out",
        f"Exec={command}",
        f"Icon={ICON}",
        "Terminal=false",
        "Categories=System;Monitor;Utility;",
        "Keywords=memory;ram;free;swap;",
        "StartupWMClass=io.local.FreeMemory",
        f"StartupNotify={'false' if background else 'true'}",
    ]
    if background:
        lines.append("X-GNOME-Autostart-enabled=true")
        lines.append("X-GNOME-Autostart-Delay=8")
    return "\n".join(lines) + "\n"


def service_text() -> str:
    return f"""[Unit]
Description=Memory Monitor
After=graphical-session-pre.target
PartOf=graphical-session.target

[Service]
Type=exec
ExecStartPre=/bin/sleep 8
ExecStart={LAUNCHER} --background
Restart=on-failure
RestartSec=5

[Install]
WantedBy=graphical-session.target
"""


def install_launchers(settings: Settings) -> None:
    APPLICATIONS.parent.mkdir(parents=True, exist_ok=True)
    AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
    SERVICE.parent.mkdir(parents=True, exist_ok=True)
    application = desktop_text(background=False)
    if not APPLICATIONS.exists() or APPLICATIONS.read_text(encoding="utf-8") != application:
        APPLICATIONS.write_text(application, encoding="utf-8")
    unit = service_text()
    unit_changed = not SERVICE.exists() or SERVICE.read_text(encoding="utf-8") != unit
    if unit_changed:
        SERVICE.write_text(unit, encoding="utf-8")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
    if settings.autostart:
        autostart = desktop_text(background=True)
        if not AUTOSTART.exists() or AUTOSTART.read_text(encoding="utf-8") != autostart:
            AUTOSTART.write_text(autostart, encoding="utf-8")
        subprocess.run(["systemctl", "--user", "enable", "free-memory.service"], check=False)
    else:
        if AUTOSTART.exists():
            AUTOSTART.unlink()
        subprocess.run(["systemctl", "--user", "disable", "free-memory.service"], check=False)


class Alerter:
    def __init__(self, present) -> None:
        self._present = present
        self._note = None
        self._shown = False
        self._latched = False
        self._last = 0.0
        self._ready = False
        try:
            Notify.init("Memory Monitor")
            self._ready = True
        except Exception:
            traceback.print_exc()

    def update(self, snapshot: Snapshot, settings: Settings) -> None:
        level = classify(snapshot, settings.threshold)
        if level == "ok":
            self._close()
            if snapshot.available_ratio >= settings.threshold + NOTIFY_HYSTERESIS:
                self._latched = False
            return
        if not settings.notify or not self._ready:
            self._close()
            return
        now = time.monotonic()
        repeat = 300 if level == "critical" else 600
        if self._latched and now - self._last < repeat:
            return
        self._show(snapshot, level, settings)
        self._latched = True
        self._last = now

    def _show(self, snapshot: Snapshot, level: str, settings: Settings) -> None:
        title, body = notification_copy(snapshot, level, settings.threshold_percent)
        icon = "dialog-error" if level == "critical" else "dialog-warning"
        if self._note is None:
            self._note = Notify.Notification.new(title, body, icon)
            try:
                self._note.add_action("open", "Open monitor", self._clicked, None)
            except Exception:
                traceback.print_exc()
        else:
            self._note.update(title, body, icon)
        urgency = Notify.Urgency.CRITICAL if level == "critical" else Notify.Urgency.NORMAL
        self._note.set_urgency(urgency)
        timeout = Notify.EXPIRES_NEVER if level == "critical" else 15000
        self._note.set_timeout(timeout)
        try:
            self._note.show()
            self._shown = True
        except Exception:
            traceback.print_exc()

    def _clicked(self, *_args) -> None:
        GLib.idle_add(self._present)

    def _close(self) -> None:
        if not self._shown or self._note is None:
            return
        self._shown = False
        try:
            self._note.close()
        except Exception:
            pass


def notification_copy(snapshot: Snapshot, level: str, threshold_percent: int) -> tuple[str, str]:
    percent = displayed_percent(snapshot.available_ratio)
    amount = format_gb(snapshot.available_kib)
    title = "Memory is critically low" if level == "critical" else "Memory is low"
    swap_full = snapshot.swap_total_kib > 0 and snapshot.swap_used_ratio >= 0.90
    if swap_full:
        body = (
            f"Only {amount} is available ({percent}% of total), under the {threshold_percent}% line. "
            "Swap is full, so the machine can freeze suddenly."
        )
    else:
        body = (
            f"Only {amount} is available ({percent}% of total), under the {threshold_percent}% line. "
            "Close a program before the system freezes."
        )
    return title, body


class MemoryApp(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id="io.local.FreeMemory",
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.settings = load_settings()
        self.window: MemoryWindow | None = None
        self.tray: Tray | None = None
        self.alerter: Alerter | None = None
        self.history = History()
        self.snapshot = read_memory()
        self.programs: list[Program] = []
        self._show_on_start = True
        self._built = False

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        self.hold()
        action = Gio.SimpleAction.new("quit", None)
        action.connect("activate", lambda *_args: self.quit())
        self.add_action(action)
        self.set_accels_for_action("app.quit", ["<primary>q"])

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        arguments = command_line.get_arguments()[1:]
        background = "--background" in arguments
        if self._built:
            if not background:
                self.present_window()
            return 0
        self._show_on_start = not background
        self.activate()
        return 0

    def do_activate(self) -> None:
        if self._built:
            if self._show_on_start:
                self.present_window()
            return
        self._built = True
        GLib.set_application_name("Memory Monitor")
        install_launchers(self.settings)
        self.window = MemoryWindow(self, self.settings, self._settings_changed, self.quit)
        self.add_window(self.window)
        try:
            self.tray = Tray(self.present_window, self.quit)
        except Exception:
            traceback.print_exc()
            self.tray = None
            self._show_on_start = True
        self.alerter = Alerter(self.present_window)
        self._tick()
        GLib.timeout_add(SAMPLE_MS, self._tick)
        if self._show_on_start or self.tray is None:
            self.present_window()

    def present_window(self) -> None:
        if self.window is None:
            return
        self.programs = top_programs()
        self.window.show_all()
        self._push()
        self.window.present()

    def _settings_changed(self) -> None:
        save_settings(self.settings)
        install_launchers(self.settings)
        self._push()

    def _tick(self) -> bool:
        try:
            self.snapshot = read_memory()
            self.history.add(time.monotonic(), self.snapshot.available_ratio)
            if self.window is not None and self.window.get_visible():
                self.programs = top_programs()
            self._push()
        except Exception:
            traceback.print_exc()
        return True

    def _push(self) -> None:
        if self.tray is not None:
            self.tray.update(self.snapshot, self.settings.threshold)
        if self.window is not None:
            self.window.refresh(self.snapshot, self.history, self.programs)
        if self.alerter is not None:
            self.alerter.update(self.snapshot, self.settings)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    if "--help" in args or "-h" in args:
        print(HELP)
        return 0
    GLib.set_prgname("io.local.FreeMemory")
    return MemoryApp().run(args)
