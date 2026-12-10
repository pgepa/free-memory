"""The memory window: gauge, history, and the programs using RAM."""

from __future__ import annotations

import math
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, Gtk, Pango, PangoCairo

from free_memory.memory import (
    HISTORY_SECONDS,
    History,
    Program,
    Snapshot,
    classify,
    displayed_percent,
    format_gb,
    format_mb,
    format_size,
)
from free_memory.theme import LEVEL_RGB, USED_RGB, level_css

ICON = Path(__file__).resolve().parents[1] / "data" / "io.local.FreeMemory.svg"


def build_css(dark: bool) -> str:
    swap = "#f5c211" if dark else "#9a6700"
    return f"""
    .dim {{ opacity: 0.68; }}
    .section-title {{ font-weight: 600; font-size: 13px; }}
    .stat-value {{ font-weight: 600; }}
    .percent-line {{ font-size: 16px; font-weight: 600; }}
    .footer {{ font-size: 12px; opacity: 0.62; }}
    .memory-alert, .memory-alert-critical {{
        border-radius: 12px;
        padding: 12px 14px;
    }}
    .memory-alert {{ background-color: #c64600; }}
    .memory-alert-critical {{ background-color: #a51d2d; }}
    .memory-alert label, .memory-alert-critical label {{ color: #ffffff; }}
    .swap-note {{ color: {swap}; }}
    {level_css(dark)}
    """


class Theme:
    def __init__(self) -> None:
        self.provider = Gtk.CssProvider()
        self.dark: bool | None = None
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            self.provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def sync(self, widget: Gtk.Widget) -> None:
        dark = is_dark(widget)
        if dark == self.dark:
            return
        self.dark = dark
        self.provider.load_from_data(build_css(dark).encode())


def is_dark(widget: Gtk.Widget) -> bool:
    found, color = widget.get_style_context().lookup_color("theme_bg_color")
    if not found:
        return True
    luminance = 0.2126 * color.red + 0.7152 * color.green + 0.0722 * color.blue
    return luminance < 0.5


def foreground(widget: Gtk.Widget) -> tuple[float, float, float, float]:
    found, color = widget.get_style_context().lookup_color("theme_fg_color")
    if not found:
        return (1, 1, 1, 1)
    return (color.red, color.green, color.blue, color.alpha)


def set_level(widget: Gtk.Widget, level: str) -> None:
    style = widget.get_style_context()
    for name in ("level-ok", "level-warn", "level-critical"):
        style.remove_class(name)
    style.add_class(f"level-{level}")


def rounded_rect(cr: cairo.Context, x: float, y: float, width: float, height: float, radius: float) -> None:
    radius = min(radius, width / 2, height / 2)
    cr.new_sub_path()
    cr.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
    cr.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
    cr.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
    cr.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
    cr.close_path()


def paint_text(
    widget: Gtk.Widget,
    cr: cairo.Context,
    text: str,
    x: float,
    y: float,
    color: tuple[float, float, float, float],
    size: int,
    weight: str = "normal",
) -> tuple[int, int]:
    layout = widget.create_pango_layout(text)
    layout.set_font_description(Pango.FontDescription.from_string(f"Sans {weight} {size}"))
    width, height = layout.get_pixel_size()
    cr.set_source_rgba(*color)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, layout)
    return width, height


class RingGauge(Gtk.DrawingArea):
    def __init__(self) -> None:
        super().__init__()
        self.set_size_request(152, 152)
        self.fraction = 0.0
        self.threshold = 0.25
        self.level = "ok"
        self.number = "—"
        self.unit = ""
        self.connect("draw", self._draw)

    def _draw(self, widget: Gtk.Widget, cr: cairo.Context) -> bool:
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        if width < 20 or height < 20:
            return True
        cx = width / 2
        cy = height / 2
        stroke = 12
        radius = min(width, height) / 2 - stroke
        cr.set_line_width(stroke)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.arc(cx, cy, radius, 0, math.tau)
        cr.set_source_rgba(1, 1, 1, 0.10 if is_dark(widget) else 0)
        if not is_dark(widget):
            cr.set_source_rgba(0, 0, 0, 0.10)
        cr.stroke()

        fraction = min(1.0, max(0.0, self.fraction))
        if fraction > 0.004:
            cr.arc(cx, cy, radius, -math.pi / 2, -math.pi / 2 + math.tau * fraction)
            cr.set_source_rgb(*LEVEL_RGB[self.level])
            cr.stroke()

        angle = -math.pi / 2 + math.tau * self.threshold
        inner = radius - stroke / 2 - 3
        outer = radius + stroke / 2 + 3
        fg = foreground(widget)
        cr.set_line_width(2)
        cr.set_source_rgba(fg[0], fg[1], fg[2], 0.9)
        cr.move_to(cx + math.cos(angle) * inner, cy + math.sin(angle) * inner)
        cr.line_to(cx + math.cos(angle) * outer, cy + math.sin(angle) * outer)
        cr.stroke()

        number_size = 22
        unit_size = 11
        number_layout = widget.create_pango_layout(self.number)
        number_layout.set_font_description(Pango.FontDescription.from_string(f"Sans bold {number_size}"))
        unit_layout = widget.create_pango_layout(self.unit)
        unit_layout.set_font_description(Pango.FontDescription.from_string(f"Sans {unit_size}"))
        number_w, number_h = number_layout.get_pixel_size()
        unit_w, unit_h = unit_layout.get_pixel_size()
        block = number_h + unit_h - 2
        cr.set_source_rgba(*fg)
        cr.move_to(cx - number_w / 2, cy - block / 2)
        PangoCairo.show_layout(cr, number_layout)
        cr.set_source_rgba(fg[0], fg[1], fg[2], 0.65)
        cr.move_to(cx - unit_w / 2, cy - block / 2 + number_h - 2)
        PangoCairo.show_layout(cr, unit_layout)
        return True


class MemoryBar(Gtk.DrawingArea):
    def __init__(self) -> None:
        super().__init__()
        self.set_size_request(-1, 22)
        self.set_hexpand(True)
        self.available = 0.0
        self.threshold = 0.25
        self.level = "ok"
        self.connect("draw", self._draw)

    def _draw(self, widget: Gtk.Widget, cr: cairo.Context) -> bool:
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        if width < 10:
            return True
        bar_h = 12
        y = (height - bar_h) / 2
        available = min(1.0, max(0.0, self.available))
        used = 1 - available
        rounded_rect(cr, 0, y, width, bar_h, bar_h / 2)
        cr.clip()
        cr.rectangle(0, y, width * used, bar_h)
        cr.set_source_rgb(*USED_RGB)
        cr.fill()
        cr.rectangle(width * used, y, width * available + 1, bar_h)
        cr.set_source_rgb(*LEVEL_RGB[self.level])
        cr.fill()
        cr.reset_clip()

        mark = width * (1 - self.threshold)
        fg = foreground(widget)
        cr.set_line_width(2)
        cr.set_source_rgba(fg[0], fg[1], fg[2], 0.92)
        cr.move_to(mark, y - 4)
        cr.line_to(mark, y + bar_h + 4)
        cr.stroke()
        return True


class SwapBar(Gtk.DrawingArea):
    def __init__(self) -> None:
        super().__init__()
        self.set_size_request(-1, 12)
        self.set_hexpand(True)
        self.fraction = 0.0
        self.connect("draw", self._draw)

    def _draw(self, widget: Gtk.Widget, cr: cairo.Context) -> bool:
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        if width < 10:
            return True
        bar_h = 10
        y = (height - bar_h) / 2
        fraction = min(1.0, max(0.0, self.fraction))
        if fraction >= 0.90:
            color = LEVEL_RGB["critical"]
        elif fraction >= 0.70:
            color = LEVEL_RGB["warn"]
        else:
            color = (0.384, 0.627, 0.918)
        track = (1, 1, 1, 0.10) if is_dark(widget) else (0, 0, 0, 0.10)
        rounded_rect(cr, 0, y, width, bar_h, bar_h / 2)
        cr.set_source_rgba(*track)
        cr.fill()
        rounded_rect(cr, 0, y, width, bar_h, bar_h / 2)
        cr.clip()
        cr.rectangle(0, y, width * fraction, bar_h)
        cr.set_source_rgb(*color)
        cr.fill()
        return True


class HistoryChart(Gtk.DrawingArea):
    def __init__(self) -> None:
        super().__init__()
        self.set_size_request(-1, 118)
        self.set_hexpand(True)
        self.samples: list[tuple[float, float]] = []
        self.threshold = 0.25
        self.level = "ok"
        self.connect("draw", self._draw)

    def _draw(self, widget: Gtk.Widget, cr: cairo.Context) -> bool:
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        if width < 20 or height < 20:
            return True
        fg = foreground(widget)
        left, right = 10, width - 10
        top, bottom = 10, height - 24
        plot_h = max(1, bottom - top)
        rounded_rect(cr, 0, 0, width, height, 12)
        cr.set_source_rgba(1, 1, 1, 0.04 if is_dark(widget) else 0)
        if not is_dark(widget):
            cr.set_source_rgba(0, 0, 0, 0.04)
        cr.fill()

        cr.set_line_width(1)
        cr.set_source_rgba(fg[0], fg[1], fg[2], 0.12)
        for frac in (0.5, 1.0):
            y = bottom - frac * plot_h
            cr.move_to(left, y)
            cr.line_to(right, y)
            cr.stroke()

        threshold_y = bottom - self.threshold * plot_h
        cr.set_dash([4, 3], 0)
        cr.set_line_width(1.5)
        cr.set_source_rgba(fg[0], fg[1], fg[2], 0.55)
        cr.move_to(left, threshold_y)
        cr.line_to(right, threshold_y)
        cr.stroke()
        cr.set_dash([], 0)
        label = f"{int(round(self.threshold * 100))}%"
        text_w, _text_h = paint_text(widget, cr, label, 0, -100, (*fg[:3], 0), 11)
        paint_text(
            widget,
            cr,
            label,
            right - text_w,
            max(top, threshold_y - 16),
            (*fg[:3], 0.7),
            11,
        )

        samples = self.samples
        if len(samples) < 2:
            message = "Collecting history…"
            message_w, message_h = paint_text(widget, cr, message, 0, -100, (*fg[:3], 0), 12)
            paint_text(
                widget,
                cr,
                message,
                (width - message_w) / 2,
                (top + bottom - message_h) / 2,
                (*fg[:3], 0.6),
                12,
            )
            return True

        start, end = samples[0][0], samples[-1][0]
        span = end - start
        if span >= HISTORY_SECONDS - 2:
            start = end - HISTORY_SECONDS
            span = HISTORY_SECONDS
        span = max(span, 1.0)

        def x_of(when: float) -> float:
            return left + (when - start) / span * (right - left)

        def y_of(ratio: float) -> float:
            ratio = min(1.0, max(0.0, ratio))
            return bottom - ratio * plot_h

        cr.new_path()
        cr.move_to(x_of(samples[0][0]), bottom)
        for when, ratio in samples:
            cr.line_to(x_of(when), y_of(ratio))
        cr.line_to(x_of(samples[-1][0]), bottom)
        cr.close_path()
        red, green, blue = LEVEL_RGB[self.level]
        cr.set_source_rgba(red, green, blue, 0.18)
        cr.fill()

        cr.set_line_width(2.2)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        for (t0, r0), (t1, r1) in zip(samples, samples[1:]):
            if r1 < 0.10:
                color = LEVEL_RGB["critical"]
            elif r1 < self.threshold:
                color = LEVEL_RGB["warn"]
            else:
                color = LEVEL_RGB["ok"]
            cr.set_source_rgb(*color)
            cr.move_to(x_of(t0), y_of(r0))
            cr.line_to(x_of(t1), y_of(r1))
            cr.stroke()

        cr.arc(x_of(samples[-1][0]), y_of(samples[-1][1]), 3.4, 0, math.tau)
        cr.set_source_rgb(*LEVEL_RGB[self.level])
        cr.fill()

        if span < 45:
            ago = "just started"
        else:
            ago = f"{max(1, int(round(span / 60)))} min ago"
        paint_text(widget, cr, ago, left, bottom + 4, (*fg[:3], 0.55), 11)
        now_w, _now_h = paint_text(widget, cr, "now", 0, -100, (*fg[:3], 0), 11)
        paint_text(widget, cr, "now", right - now_w, bottom + 4, (*fg[:3], 0.55), 11)
        return True


class ProgramRow(Gtk.Box):
    def __init__(self) -> None:
        super().__init__(spacing=12)
        self.name = Gtk.Label(xalign=0)
        self.name.set_halign(Gtk.Align.START)
        self.name.set_hexpand(True)
        self.name.set_ellipsize(Pango.EllipsizeMode.END)
        self.name.set_max_width_chars(36)
        self.size = Gtk.Label(xalign=1)
        self.size.get_style_context().add_class("stat-value")
        self.pack_start(self.name, True, True, 0)
        self.pack_end(self.size, False, False, 0)


class MemoryWindow(Gtk.ApplicationWindow):
    def __init__(self, application: Gtk.Application, settings, on_settings, on_quit) -> None:
        super().__init__(application=application, title="Memory Monitor")
        self.settings = settings
        self._on_settings = on_settings
        self.theme = Theme()
        self.set_default_size(500, 700)
        self.set_border_width(0)
        self.connect("delete-event", self._hide)
        self.connect("style-updated", self._restyle)

        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title("Memory")
        header.set_subtitle("Checking available memory")
        self.header = header
        self.set_titlebar(header)

        gear = Gtk.MenuButton()
        gear.set_image(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        gear.set_tooltip_text("Settings")
        gear.set_popover(self._build_settings(on_quit))
        header.pack_end(gear)

        self.banner = Gtk.Revealer()
        self.banner.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.banner_box = Gtk.Box()
        self.banner_box.get_style_context().add_class("memory-alert")
        self.banner_label = Gtk.Label(xalign=0)
        self.banner_label.set_line_wrap(True)
        self.banner_label.set_max_width_chars(46)
        self.banner_label.set_halign(Gtk.Align.FILL)
        self.banner_box.pack_start(self.banner_label, True, True, 0)
        self.banner.add(self.banner_box)

        self.gauge = RingGauge()
        self.percent_label = Gtk.Label(label="Available memory", xalign=0)
        self.percent_label.set_halign(Gtk.Align.START)
        self.percent_label.get_style_context().add_class("percent-line")
        self.detail_label = Gtk.Label(label="Same figure as free", xalign=0)
        self.detail_label.set_halign(Gtk.Align.START)
        self.detail_label.get_style_context().add_class("dim")

        self.values: dict[str, Gtk.Label] = {}
        grid = Gtk.Grid(column_spacing=16, row_spacing=3)
        grid.set_margin_top(8)
        fields = (
            ("total", "Total"),
            ("used", "Used"),
            ("free", "Free"),
            ("cache", "Buff/cache"),
            ("shared", "Shared"),
            ("available", "Available"),
        )
        for row, (key, title) in enumerate(fields):
            name = Gtk.Label(label=title, xalign=0)
            name.set_halign(Gtk.Align.START)
            value = Gtk.Label(label="—", xalign=1)
            value.set_halign(Gtk.Align.END)
            value.set_hexpand(True)
            value.get_style_context().add_class("stat-value")
            if key != "available":
                name.get_style_context().add_class("dim")
            grid.attach(name, 0, row, 1, 1)
            grid.attach(value, 1, row, 1, 1)
            self.values[key] = value
        grid.set_tooltip_text("Megabytes match free -m. Used is total minus available.")

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info.pack_start(self.percent_label, False, False, 0)
        info.pack_start(self.detail_label, False, False, 0)
        info.pack_start(grid, False, False, 0)
        hero = Gtk.Box(spacing=16)
        hero.pack_start(self.gauge, False, False, 0)
        hero.pack_start(info, True, True, 0)

        self.memory_bar = MemoryBar()
        self.available_dot = Gtk.Label(label="●")
        self.mark_label = Gtk.Label(label="25% line")
        self.mark_label.get_style_context().add_class("dim")
        legend = Gtk.Box(spacing=14)
        legend.pack_start(self._legend("In use", "dot-used", USED_RGB), False, False, 0)
        legend.pack_start(self._available_legend(), False, False, 0)
        legend.pack_start(self.mark_label, False, False, 0)
        bar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        bar_box.pack_start(self.memory_bar, False, False, 0)
        bar_box.pack_start(legend, False, False, 0)

        self.swap_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        swap_title = Gtk.Label(label="Swap", xalign=0)
        swap_title.set_halign(Gtk.Align.START)
        swap_title.get_style_context().add_class("section-title")
        swap_title.set_hexpand(True)
        self.swap_value = Gtk.Label(label="—", xalign=1)
        self.swap_value.get_style_context().add_class("dim")
        swap_head = Gtk.Box()
        swap_head.pack_start(swap_title, True, True, 0)
        swap_head.pack_end(self.swap_value, False, False, 0)
        self.swap_bar = SwapBar()
        self.swap_note = Gtk.Label(xalign=0)
        self.swap_note.set_halign(Gtk.Align.START)
        self.swap_note.set_line_wrap(True)
        self.swap_note.set_max_width_chars(48)
        self.swap_note.get_style_context().add_class("swap-note")
        self.swap_box.pack_start(swap_head, False, False, 0)
        self.swap_box.pack_start(self.swap_bar, False, False, 0)
        self.swap_box.pack_start(self.swap_note, False, False, 0)

        chart_title = Gtk.Label(label="Available memory", xalign=0)
        chart_title.set_halign(Gtk.Align.START)
        chart_title.get_style_context().add_class("section-title")
        chart_title.set_hexpand(True)
        self.span_label = Gtk.Label(label="15 min", xalign=1)
        self.span_label.get_style_context().add_class("dim")
        chart_head = Gtk.Box()
        chart_head.pack_start(chart_title, True, True, 0)
        chart_head.pack_end(self.span_label, False, False, 0)
        self.chart = HistoryChart()
        chart_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        chart_box.pack_start(chart_head, False, False, 0)
        chart_box.pack_start(self.chart, False, False, 0)

        program_title = Gtk.Label(label="Largest programs", xalign=0)
        program_title.set_halign(Gtk.Align.START)
        program_title.get_style_context().add_class("section-title")
        program_hint = Gtk.Label(label="Resident memory, grouped by program.", xalign=0)
        program_hint.set_halign(Gtk.Align.START)
        program_hint.get_style_context().add_class("dim")
        self.program_rows = [ProgramRow() for _ in range(6)]
        self.empty_programs = Gtk.Label(label="Waiting for the process list.", xalign=0)
        self.empty_programs.set_halign(Gtk.Align.START)
        self.empty_programs.get_style_context().add_class("dim")
        programs = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        programs.pack_start(program_title, False, False, 0)
        programs.pack_start(program_hint, False, False, 0)
        programs.pack_start(self.empty_programs, False, False, 2)
        for row in self.program_rows:
            programs.pack_start(row, False, False, 0)

        footer = Gtk.Label(
            label="The top bar keeps showing available memory. Closing this window leaves the monitor running.",
            xalign=0,
        )
        footer.set_line_wrap(True)
        footer.set_max_width_chars(52)
        footer.set_halign(Gtk.Align.START)
        footer.get_style_context().add_class("footer")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        content.set_margin_start(18)
        content.set_margin_end(18)
        content.set_margin_top(14)
        content.set_margin_bottom(12)
        content.pack_start(hero, False, False, 0)
        content.pack_start(bar_box, False, False, 0)
        content.pack_start(self.swap_box, False, False, 0)
        content.pack_start(chart_box, False, False, 0)
        content.pack_start(programs, False, False, 0)
        content.pack_start(footer, False, False, 0)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.pack_start(self.banner, False, False, 0)
        root.pack_start(content, True, True, 0)
        self.add(root)

        try:
            self.set_icon(GdkPixbuf.Pixbuf.new_from_file(str(ICON)))
        except Exception:
            pass
        self.theme.sync(self)

    def refresh(self, snapshot: Snapshot, history: History, programs: list[Program]) -> None:
        level = classify(snapshot, self.settings.threshold)
        percent = displayed_percent(snapshot.available_ratio)
        number, unit = gauge_parts(snapshot.available_kib)
        self.gauge.fraction = snapshot.available_ratio
        self.gauge.threshold = self.settings.threshold
        self.gauge.level = level
        self.gauge.number = number
        self.gauge.unit = unit
        self.gauge.queue_draw()

        self.percent_label.set_text(f"{percent}% of {format_gb(snapshot.total_kib)}")
        set_level(self.percent_label, level)
        self.detail_label.set_text(f"{format_mb(snapshot.available_kib)} available, same as free -m")
        self.header.set_subtitle(subtitle(level, self.settings.threshold_percent))

        self.values["total"].set_text(format_mb(snapshot.total_kib))
        self.values["used"].set_text(format_mb(snapshot.used_kib))
        self.values["free"].set_text(format_mb(snapshot.free_kib))
        self.values["cache"].set_text(format_mb(snapshot.buff_cache_kib))
        self.values["shared"].set_text(format_mb(snapshot.shared_kib))
        self.values["available"].set_text(format_mb(snapshot.available_kib))
        set_level(self.values["available"], level)
        set_level(self.available_dot, level)

        self.memory_bar.available = snapshot.available_ratio
        self.memory_bar.threshold = self.settings.threshold
        self.memory_bar.level = level
        self.memory_bar.queue_draw()
        self.mark_label.set_text(f"{self.settings.threshold_percent}% line")

        if snapshot.swap_total_kib > 0:
            self.swap_box.show_all()
            self.swap_bar.fraction = snapshot.swap_used_ratio
            self.swap_bar.queue_draw()
            self.swap_value.set_text(
                f"{format_mb(snapshot.swap_used_kib)} of {format_mb(snapshot.swap_total_kib)}"
            )
            if snapshot.swap_used_ratio >= 0.90:
                self.swap_note.set_text("Swap is full. Another spike in memory use can freeze the machine.")
                self.swap_note.show()
            else:
                self.swap_note.hide()
        else:
            self.swap_box.hide()

        self.chart.samples = list(history.samples)
        self.chart.threshold = self.settings.threshold
        self.chart.level = level
        self.chart.queue_draw()
        self.span_label.set_text(span_label(history))

        for row, program in zip(self.program_rows, programs):
            count = f"  ·  {program.count}" if program.count > 1 else ""
            row.name.set_text(f"{program.name}{count}")
            row.size.set_text(format_size(program.rss_kib))
            row.show_all()
        for row in self.program_rows[len(programs):]:
            row.hide()
        self.empty_programs.set_visible(not programs)

        if level == "ok":
            self._show_banner(False)
        else:
            self.banner_label.set_text(banner_text(snapshot, level, self.settings.threshold_percent))
            style = self.banner_box.get_style_context()
            style.remove_class("memory-alert")
            style.remove_class("memory-alert-critical")
            style.add_class("memory-alert-critical" if level == "critical" else "memory-alert")
            self._show_banner(True)

    def _show_banner(self, visible: bool) -> None:
        self.banner.set_reveal_child(visible)
        self.banner.set_margin_top(14 if visible else 0)
        self.banner.set_margin_start(18 if visible else 0)
        self.banner.set_margin_end(18 if visible else 0)
        self.banner.set_margin_bottom(2 if visible else 0)

    def _legend(self, text: str, css_class: str, color: tuple[float, float, float]) -> Gtk.Box:
        box = Gtk.Box(spacing=6)
        dot = Gtk.Label(label="●")
        dot.get_style_context().add_class(css_class)
        # The used dot keeps a fixed color through a provider-independent override via markup-free CSS.
        dot_provider = Gtk.CssProvider()
        red, green, blue = (int(channel * 255) for channel in color)
        dot_provider.load_from_data(f".{css_class} {{ color: rgb({red}, {green}, {blue}); }}".encode())
        dot.get_style_context().add_provider(dot_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        label = Gtk.Label(label=text)
        label.get_style_context().add_class("dim")
        box.pack_start(dot, False, False, 0)
        box.pack_start(label, False, False, 0)
        return box

    def _available_legend(self) -> Gtk.Box:
        box = Gtk.Box(spacing=6)
        self.available_dot.get_style_context().add_class("level-ok")
        label = Gtk.Label(label="Available")
        label.get_style_context().add_class("dim")
        box.pack_start(self.available_dot, False, False, 0)
        box.pack_start(label, False, False, 0)
        return box

    def _build_settings(self, on_quit) -> Gtk.Popover:
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_start(14)
        box.set_margin_end(14)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_size_request(280, -1)

        caption = Gtk.Label(label="Warn when available memory is below", xalign=0)
        caption.set_halign(Gtk.Align.START)
        caption.set_line_wrap(True)
        scale_row = Gtk.Box(spacing=8)
        self.threshold_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 10, 50, 1)
        self.threshold_scale.set_draw_value(False)
        self.threshold_scale.set_hexpand(True)
        self.threshold_scale.set_value(self.settings.threshold_percent)
        self.threshold_value = Gtk.Label(label=f"{self.settings.threshold_percent}%")
        self.threshold_value.set_width_chars(4)
        scale_row.pack_start(self.threshold_scale, True, True, 0)
        scale_row.pack_start(self.threshold_value, False, False, 0)
        hint = Gtk.Label(
            label="The top bar turns amber, and a notification appears.",
            xalign=0,
        )
        hint.set_halign(Gtk.Align.START)
        hint.set_line_wrap(True)
        hint.set_max_width_chars(32)
        hint.get_style_context().add_class("dim")

        self.notify_check = Gtk.CheckButton.new_with_label("Show a notification")
        self.notify_check.set_active(self.settings.notify)
        self.autostart_check = Gtk.CheckButton.new_with_label("Start when I log in")
        self.autostart_check.set_active(self.settings.autostart)

        quit_button = Gtk.Button.new_with_label("Quit Memory Monitor")
        quit_button.set_halign(Gtk.Align.START)
        quit_button.connect("clicked", lambda *_args: on_quit())

        box.pack_start(caption, False, False, 0)
        box.pack_start(scale_row, False, False, 0)
        box.pack_start(hint, False, False, 0)
        box.pack_start(self.notify_check, False, False, 4)
        box.pack_start(self.autostart_check, False, False, 0)
        box.pack_start(Gtk.Separator(), False, False, 4)
        box.pack_start(quit_button, False, False, 0)
        popover.add(box)
        # The header-bar menu button does not show popover children on its own,
        # so the popup would open empty.
        box.show_all()

        self.threshold_scale.connect("value-changed", self._threshold_changed)
        self.notify_check.connect("toggled", self._notify_changed)
        self.autostart_check.connect("toggled", self._autostart_changed)
        return popover

    def _threshold_changed(self, scale: Gtk.Scale) -> None:
        percent = int(round(scale.get_value()))
        self.threshold_value.set_text(f"{percent}%")
        if percent == self.settings.threshold_percent:
            return
        self.settings.threshold_percent = percent
        self._on_settings()

    def _notify_changed(self, check: Gtk.CheckButton) -> None:
        self.settings.notify = check.get_active()
        self._on_settings()

    def _autostart_changed(self, check: Gtk.CheckButton) -> None:
        self.settings.autostart = check.get_active()
        self._on_settings()

    def _hide(self, *_args) -> bool:
        self.hide()
        return True

    def _restyle(self, *_args) -> None:
        self.theme.sync(self)
        self.queue_draw()


def gauge_parts(kib: int) -> tuple[str, str]:
    if kib >= 1024 * 1024:
        return f"{kib / 1024 / 1024:.1f}", "GB"
    return str(max(kib, 0) // 1024), "MB"


def subtitle(level: str, threshold_percent: int) -> str:
    if level == "critical":
        return "Available memory is critically low"
    if level == "warn":
        return f"Available memory is under the {threshold_percent}% line"
    return f"Available memory is above the {threshold_percent}% line"


def banner_text(snapshot: Snapshot, level: str, threshold_percent: int) -> str:
    percent = displayed_percent(snapshot.available_ratio)
    amount = format_gb(snapshot.available_kib)
    swap_full = snapshot.swap_total_kib > 0 and snapshot.swap_used_ratio >= 0.90
    if level == "critical" and swap_full:
        return (
            f"Available memory is {amount} ({percent}%), under the {threshold_percent}% line, "
            "and swap is full. Close a large program before the system freezes."
        )
    if level == "critical":
        return (
            f"Available memory is {amount} ({percent}%). "
            "Close a program before the system freezes."
        )
    return (
        f"Available memory is {amount} ({percent}%), under the {threshold_percent}% line. "
        "Close a program before the system runs out of memory."
    )


def span_label(history: History) -> str:
    if len(history.samples) < 2:
        return "collecting"
    span = history.samples[-1][0] - history.samples[0][0]
    if span >= HISTORY_SECONDS - 2:
        return "15 min"
    if span < 45:
        return "just started"
    return f"{max(1, int(round(span / 60)))} min"
