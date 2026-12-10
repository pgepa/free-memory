"""Top-bar icon and click menu."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3, Gtk

from free_memory.icons import panel_icon
from free_memory.memory import Snapshot, classify, displayed_percent, format_gb, format_mb, format_panel


class Tray:
    def __init__(self, on_open: Callable[[], None], on_quit: Callable[[], None]) -> None:
        self._icon_key = ""
        self.indicator = AyatanaAppIndicator3.Indicator.new(
            "free-memory",
            "utilities-system-monitor",
            AyatanaAppIndicator3.IndicatorCategory.SYSTEM_SERVICES,
        )
        self.indicator.set_title("Memory Monitor")
        self.indicator.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE)

        self.summary = self._item("Reading memory…", on_open)
        self.used = self._item("Used", on_open)
        self.cache = self._item("Buff/cache", on_open)
        self.swap = self._item("Swap", on_open)
        self.warning = self._item("Warning", on_open)
        self.warning.set_no_show_all(True)
        self.warning.hide()

        menu = Gtk.Menu()
        for item in (self.summary, self.used, self.cache, self.swap, self.warning):
            menu.append(item)
        menu.append(Gtk.SeparatorMenuItem())
        show = self._item("Show chart and programs", on_open)
        menu.append(show)
        menu.append(Gtk.SeparatorMenuItem())
        quit_item = Gtk.MenuItem.new_with_label("Quit")
        quit_item.connect("activate", lambda *_args: on_quit())
        menu.append(quit_item)
        menu.show_all()
        self.warning.hide()

        self.indicator.set_menu(menu)
        self.indicator.set_secondary_activate_target(show)
        self.indicator.set_label(" … ", "00.0 GB")

    def update(self, snapshot: Snapshot, threshold: float) -> None:
        level = classify(snapshot, threshold)
        percent = displayed_percent(snapshot.available_ratio)
        key = f"{level}-{percent}"
        if key != self._icon_key:
            self.indicator.set_icon_full(
                panel_icon(snapshot.available_ratio, level),
                "Available memory",
            )
            self._icon_key = key

        self.indicator.set_label(format_panel(snapshot.available_kib), "00.0 GB")
        self.indicator.set_title(
            f"Memory, {format_gb(snapshot.available_kib)} available, {percent} percent"
        )
        self.summary.set_label(
            f"{format_gb(snapshot.available_kib).strip()} available  ·  {percent}%"
        )
        self.used.set_label(f"Used  ·  {format_mb(snapshot.used_kib)}")
        self.cache.set_label(f"Buff/cache  ·  {format_mb(snapshot.buff_cache_kib)}")
        if snapshot.swap_total_kib <= 0:
            self.swap.set_label("Swap  ·  none")
        else:
            state = "full" if snapshot.swap_used_ratio >= 0.90 else f"{int(round(snapshot.swap_used_ratio * 100))}%"
            self.swap.set_label(
                f"Swap  ·  {format_mb(snapshot.swap_used_kib)} of {format_mb(snapshot.swap_total_kib)}  ·  {state}"
            )
        if level == "ok":
            self.warning.hide()
        else:
            line = int(round(threshold * 100))
            if level == "critical":
                self.warning.set_label(f"Critical  ·  under the {line}% line")
            else:
                self.warning.set_label(f"Warning  ·  under the {line}% line")
            self.warning.show()

    def _item(self, label: str, callback: Callable[[], None]) -> Gtk.MenuItem:
        item = Gtk.MenuItem.new_with_label(label)
        item.connect("activate", lambda *_args: callback())
        return item
