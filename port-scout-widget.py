#!/usr/bin/env python3
"""Port Scout Desktop Widget
Shows active listening ports with process names and one-click kill.
Built by Boutabyte — https://boutabyte.com
"""

import json
import math
import os
import signal
import subprocess
from pathlib import Path

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib

APP_NAME = "Port Scout"
CONFIG_DIR = Path.home() / ".config" / "port-scout-widget"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
AUTOSTART_DIR = Path.home() / ".config" / "autostart"
AUTOSTART_FILE = AUTOSTART_DIR / "bb-port-scout.desktop"
WIDGET_SCRIPT = Path(__file__).resolve()
POLL_SECONDS = 5
WIDGET_W = 320
TITLE_H = 36
COG_SIZE = 20
ROW_H = 22
MAX_VISIBLE = 15

# Port Scout palette — cool blue/teal
C = {
    "bg":         (0.090, 0.110, 0.145),   # #171c25
    "accent":     (0.318, 0.702, 0.812),   # #51b3cf
    "cream":      (0.847, 0.878, 0.918),   # #d8e0ea
    "label":      (0.400, 0.447, 0.533),   # #667288
    "dim":        (0.200, 0.235, 0.302),   # #333c4d
    "bar_empty":  (0.161, 0.196, 0.259),   # #293242
    "amber":      (0.910, 0.733, 0.298),   # #e8bb4c
    "red":        (1.000, 0.373, 0.333),   # #ff5f55
    "green":      (0.400, 0.780, 0.467),   # #66c777
}


def load_settings():
    defaults = {"opacity": 0.90, "x": -1, "y": -1}
    if SETTINGS_FILE.exists():
        try:
            defaults.update(json.loads(SETTINGS_FILE.read_text()))
        except Exception:
            pass
    return defaults


def save_settings(settings):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings))


def get_listening_ports():
    """Get list of listening TCP ports with process info."""
    ports = []
    try:
        result = subprocess.run(
            ["ss", "-tlnp"],
            capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.strip().split("\n")[1:]:  # skip header
            parts = line.split()
            if len(parts) < 5:
                continue
            state = parts[0]
            local_addr = parts[3]

            # Parse port from address
            if ":" in local_addr:
                port_str = local_addr.rsplit(":", 1)[-1]
                try:
                    port = int(port_str)
                except ValueError:
                    continue
            else:
                continue

            # Parse process info
            proc_name = ""
            pid = 0
            for p in parts:
                if "users:" in p:
                    # Format: users:(("name",pid=123,fd=4))
                    try:
                        name_start = p.index('("') + 2
                        name_end = p.index('"', name_start)
                        proc_name = p[name_start:name_end]
                        pid_start = p.index("pid=") + 4
                        pid_end = p.index(",", pid_start)
                        pid = int(p[pid_start:pid_end])
                    except (ValueError, IndexError):
                        pass

            # Skip duplicate ports (keep first)
            if any(ep["port"] == port for ep in ports):
                continue

            ports.append({
                "port": port,
                "process": proc_name or "unknown",
                "pid": pid,
                "state": state,
            })
    except Exception:
        pass

    ports.sort(key=lambda x: x["port"])
    return ports


def rounded_rect(cr, x, y, w, h, r):
    r = min(r, h / 2, w / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def draw_cog(cr, cx, cy, radius, color, alpha=1.0):
    cr.save()
    cr.set_source_rgba(*color, alpha)
    teeth = 6
    outer = radius
    inner = radius * 0.55
    tooth_half = math.pi / teeth / 2.2
    cr.new_path()
    for i in range(teeth):
        angle = 2 * math.pi * i / teeth
        cr.line_to(cx + outer * math.cos(angle - tooth_half),
                   cy + outer * math.sin(angle - tooth_half))
        cr.line_to(cx + outer * math.cos(angle + tooth_half),
                   cy + outer * math.sin(angle + tooth_half))
        na = 2 * math.pi * (i + 0.5) / teeth
        cr.line_to(cx + inner * math.cos(na - tooth_half),
                   cy + inner * math.sin(na - tooth_half))
        cr.line_to(cx + inner * math.cos(na + tooth_half),
                   cy + inner * math.sin(na + tooth_half))
    cr.close_path()
    cr.fill()
    cr.set_source_rgba(*C["bg"], alpha)
    cr.arc(cx, cy, radius * 0.25, 0, 2 * math.pi)
    cr.fill()
    cr.restore()


class PortScoutWidget(Gtk.Window):
    def __init__(self):
        super().__init__(title=APP_NAME)
        self.settings = load_settings()
        self.alpha = self.settings["opacity"]
        self.ports = []
        self.drag_offset = None
        self.cog_hover = False
        self.kill_hover = -1  # index of hovered kill button
        self.scroll_offset = 0
        self.content_h = 200

        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_below(True)
        self.stick()
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual:
            self.set_visual(visual)
        self.set_app_paintable(True)

        if self.settings["x"] >= 0 and self.settings["y"] >= 0:
            self.move(self.settings["x"], self.settings["y"])
        else:
            display = Gdk.Display.get_default()
            mon = display.get_primary_monitor() or display.get_monitor(0)
            geom = mon.get_geometry()
            self.move(geom.x + geom.width - 360, geom.y + 340)

        overlay = Gtk.Overlay()
        self.add(overlay)

        self.canvas = Gtk.DrawingArea()
        self.canvas.set_size_request(WIDGET_W, 200)
        self.canvas.connect("draw", self.on_draw)
        self.canvas.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK |
            Gdk.EventMask.BUTTON_RELEASE_MASK |
            Gdk.EventMask.POINTER_MOTION_MASK |
            Gdk.EventMask.SCROLL_MASK
        )
        self.canvas.connect("button-press-event", self.on_press)
        self.canvas.connect("button-release-event", self.on_release)
        self.canvas.connect("motion-notify-event", self.on_motion)
        self.canvas.connect("scroll-event", self.on_scroll)
        overlay.add(self.canvas)

        # Popover anchor
        self.cog_anchor = Gtk.Label()
        self.cog_anchor.set_halign(Gtk.Align.END)
        self.cog_anchor.set_valign(Gtk.Align.START)
        self.cog_anchor.set_margin_end(10)
        self.cog_anchor.set_margin_top(10)
        self.cog_anchor.set_size_request(1, 1)
        overlay.add_overlay(self.cog_anchor)

        self._build_popover(screen)
        self.refresh_data()
        GLib.timeout_add_seconds(POLL_SECONDS, self.refresh_data)
        self.show_all()

    def _build_popover(self, screen):
        self.popover = Gtk.Popover()
        self.popover.set_relative_to(self.cog_anchor)
        self.popover.set_position(Gtk.PositionType.BOTTOM)
        self.popover.connect("closed", lambda _: setattr(self, '_pop_open', False))
        self._pop_open = False

        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        pop_box.set_margin_start(12)
        pop_box.set_margin_end(12)
        pop_box.set_margin_top(10)
        pop_box.set_margin_bottom(10)

        # Opacity
        lbl = Gtk.Label(label="Opacity")
        lbl.set_halign(Gtk.Align.START)
        pop_box.pack_start(lbl, False, False, 0)

        self.opacity_slider = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0.2, 1.0, 0.05
        )
        self.opacity_slider.set_value(self.alpha)
        self.opacity_slider.set_size_request(160, -1)
        self.opacity_slider.set_draw_value(True)
        self.opacity_slider.set_value_pos(Gtk.PositionType.RIGHT)
        self.opacity_slider.connect("value-changed", self.on_opacity_changed)
        pop_box.pack_start(self.opacity_slider, False, False, 0)

        # Autostart toggle
        auto_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        auto_lbl = Gtk.Label(label="Auto Start")
        auto_lbl.set_halign(Gtk.Align.START)
        auto_box.pack_start(auto_lbl, True, True, 0)
        self.auto_switch = Gtk.Switch()
        self.auto_switch.set_active(AUTOSTART_FILE.exists())
        self.auto_switch.connect("state-set", self.on_autostart_toggled)
        auto_box.pack_end(self.auto_switch, False, False, 0)
        pop_box.pack_start(auto_box, False, False, 0)

        # Attribution
        attr_btn = Gtk.LinkButton.new_with_label(
            "https://boutabyte.com", "Built by Boutabyte"
        )
        attr_btn.set_halign(Gtk.Align.CENTER)
        pop_box.pack_start(attr_btn, False, False, 4)

        quit_btn = Gtk.Button(label="Quit Widget")
        quit_btn.connect("clicked", lambda _: Gtk.main_quit())
        pop_box.pack_start(quit_btn, False, False, 4)

        self.popover.add(pop_box)
        self.popover.show_all()
        self.popover.hide()

        css = Gtk.CssProvider()
        css.load_from_data(b"""
            window { background-color: transparent; }
            popover, popover * { background-color: #171c25; color: #d8e0ea; }
            popover label { color: #667288; }
            scale trough { background-color: #293242; min-height: 4px; border-radius: 2px; }
            scale highlight { background-color: #51b3cf; min-height: 4px; border-radius: 2px; }
            scale slider { background-color: #d8e0ea; min-width: 14px; min-height: 14px; border-radius: 7px; }
            button { background-color: #333c4d; color: #d8e0ea; border: 1px solid #333c4d; border-radius: 4px; padding: 4px 12px; }
            button:hover { background-color: #51b3cf; color: #171c25; }
            *:link, button:link { color: #667288; background: transparent; border: none; padding: 0; font-size: 9px; }
            *:link:hover, button:link:hover { color: #51b3cf; background: transparent; }
            switch { background-color: #333c4d; border-radius: 12px; min-height: 20px; min-width: 40px; }
            switch:checked { background-color: #51b3cf; }
            switch slider { background-color: #d8e0ea; border-radius: 10px; min-height: 16px; min-width: 16px; }
        """)
        Gtk.StyleContext.add_provider_for_screen(
            screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    # ── Cog hit test ──
    def _cog_rect(self):
        return (WIDGET_W - 14 - COG_SIZE, 8, COG_SIZE, COG_SIZE)

    def _in_cog(self, x, y):
        cx, cy, cw, ch = self._cog_rect()
        return cx <= x <= cx + cw and cy <= y <= cy + ch

    def _kill_btn_rect(self, row_index):
        """Returns (x, y, w, h) for the kill button of a given visible row."""
        y_start = TITLE_H + 26 + row_index * ROW_H
        return (WIDGET_W - 14 - 16, y_start + 2, 16, 16)

    def _in_kill_btn(self, x, y, row_index):
        bx, by, bw, bh = self._kill_btn_rect(row_index)
        return bx <= x <= bx + bw and by <= y <= by + bh

    # ── Input ──
    def on_press(self, widget, event):
        if event.button == 1:
            if self._in_cog(event.x, event.y):
                self._pop_open = not self._pop_open
                if self._pop_open:
                    self.popover.popup()
                else:
                    self.popover.popdown()
                return True

            # Check kill buttons
            visible = self.ports[self.scroll_offset:self.scroll_offset + MAX_VISIBLE]
            for i, port_info in enumerate(visible):
                if self._in_kill_btn(event.x, event.y, i) and port_info["pid"] > 0:
                    try:
                        os.kill(port_info["pid"], signal.SIGTERM)
                    except Exception:
                        pass
                    GLib.timeout_add(500, self.refresh_data)
                    return True

            if event.y <= TITLE_H:
                self.drag_offset = (event.x_root, event.y_root,
                                    *self.get_position())
        return True

    def on_release(self, widget, event):
        if self.drag_offset:
            self.drag_offset = None
            x, y = self.get_position()
            self.settings["x"] = x
            self.settings["y"] = y
            save_settings(self.settings)
        return True

    def on_motion(self, widget, event):
        if self.drag_offset:
            ox, oy, wx, wy = self.drag_offset
            self.move(int(wx + event.x_root - ox),
                      int(wy + event.y_root - oy))
        else:
            was_cog = self.cog_hover
            self.cog_hover = self._in_cog(event.x, event.y)

            old_kill = self.kill_hover
            self.kill_hover = -1
            visible = self.ports[self.scroll_offset:self.scroll_offset + MAX_VISIBLE]
            for i in range(len(visible)):
                if self._in_kill_btn(event.x, event.y, i):
                    self.kill_hover = i
                    break

            if was_cog != self.cog_hover or old_kill != self.kill_hover:
                self.canvas.queue_draw()
        return True

    def on_scroll(self, widget, event):
        if event.direction == Gdk.ScrollDirection.DOWN:
            max_off = max(0, len(self.ports) - MAX_VISIBLE)
            self.scroll_offset = min(self.scroll_offset + 1, max_off)
        elif event.direction == Gdk.ScrollDirection.UP:
            self.scroll_offset = max(0, self.scroll_offset - 1)
        self.canvas.queue_draw()
        return True

    # ── Settings ──
    def on_opacity_changed(self, scale):
        self.alpha = round(scale.get_value(), 2)
        self.settings["opacity"] = self.alpha
        save_settings(self.settings)
        self.canvas.queue_draw()

    def on_autostart_toggled(self, switch, state):
        if state:
            AUTOSTART_DIR.mkdir(parents=True, exist_ok=True)
            AUTOSTART_FILE.write_text(
                f"[Desktop Entry]\nType=Application\n"
                f"Name=BB Widget: Port Scout\n"
                f"Comment=Active port monitor\n"
                f"Exec=python3 {WIDGET_SCRIPT}\n"
                f"Hidden=false\nNoDisplay=false\n"
                f"X-GNOME-Autostart-enabled=true\n"
                f"X-GNOME-Autostart-Delay=5\n"
            )
        else:
            if AUTOSTART_FILE.exists():
                AUTOSTART_FILE.unlink()
        return False

    # ── Data ──
    def refresh_data(self):
        self.ports = get_listening_ports()
        self.scroll_offset = min(self.scroll_offset,
                                  max(0, len(self.ports) - MAX_VISIBLE))
        self.canvas.queue_draw()
        return True

    # ── Drawing ──
    def on_draw(self, widget, cr):
        a = self.alpha
        alloc = widget.get_allocation()
        w = alloc.width

        visible_count = min(len(self.ports), MAX_VISIBLE)
        needed_h = TITLE_H + 26 + max(visible_count, 1) * ROW_H + 24
        if len(self.ports) == 0:
            needed_h = TITLE_H + 70

        # Clear
        cr.set_operator(0)
        cr.paint()
        cr.set_operator(2)

        # Background
        rounded_rect(cr, 0, 0, w, needed_h, 10)
        cr.set_source_rgba(*C["bg"], a)
        cr.fill()

        # Border
        rounded_rect(cr, 0.5, 0.5, w - 1, needed_h - 1, 10)
        cr.set_source_rgba(*C["dim"], a * 0.5)
        cr.set_line_width(1)
        cr.stroke()

        pad = 14
        y = 18

        # Title
        cr.select_font_face("JetBrains Mono", 0, 1)
        cr.set_font_size(13)
        cr.set_source_rgba(*C["accent"], a)
        cr.move_to(pad, y)
        cr.show_text("port")
        tx = cr.get_current_point()[0]
        cr.select_font_face("JetBrains Mono", 0, 0)
        cr.set_source_rgba(*C["cream"], a)
        cr.move_to(tx, y)
        cr.show_text(" scout")

        # Port count
        cr.set_font_size(9)
        count_str = f"{len(self.ports)} active"
        ext = cr.text_extents(count_str)
        cr.set_source_rgba(*C["label"], a)
        cr.move_to(w - pad - COG_SIZE - 8 - ext.width, y)
        cr.show_text(count_str)

        # Cog
        cog_cx = WIDGET_W - pad - COG_SIZE / 2
        cog_cy = y - 4
        cog_color = C["accent"] if self.cog_hover else C["label"]
        draw_cog(cr, cog_cx, cog_cy, 8, cog_color, a)

        # Divider
        y += 8
        cr.set_source_rgba(*C["dim"], a * 0.6)
        cr.set_line_width(0.5)
        cr.move_to(pad, y)
        cr.line_to(w - pad, y)
        cr.stroke()
        y += 6

        if not self.ports:
            cr.select_font_face("JetBrains Mono", 0, 0)
            cr.set_font_size(10)
            cr.set_source_rgba(*C["label"], a)
            cr.move_to(pad, y + 20)
            cr.show_text("No listening ports detected")
            self.canvas.set_size_request(WIDGET_W, needed_h)
            return

        # Column headers
        cr.select_font_face("JetBrains Mono", 0, 0)
        cr.set_font_size(8)
        cr.set_source_rgba(*C["label"], a * 0.7)
        cr.move_to(pad, y + 8)
        cr.show_text("PORT")
        cr.move_to(pad + 60, y + 8)
        cr.show_text("PROCESS")
        cr.move_to(pad + 180, y + 8)
        cr.show_text("PID")
        y += 14

        # Port rows
        visible = self.ports[self.scroll_offset:self.scroll_offset + MAX_VISIBLE]
        for i, port_info in enumerate(visible):
            row_y = y + i * ROW_H

            # Alternating row bg
            if i % 2 == 0:
                rounded_rect(cr, pad - 4, row_y - 2, w - pad * 2 + 8, ROW_H - 2, 3)
                cr.set_source_rgba(*C["dim"], a * 0.2)
                cr.fill()

            cr.set_font_size(10)

            # Port number
            cr.select_font_face("JetBrains Mono", 0, 1)
            cr.set_source_rgba(*C["accent"], a)
            cr.move_to(pad, row_y + 12)
            cr.show_text(str(port_info["port"]))

            # Process name
            cr.select_font_face("JetBrains Mono", 0, 0)
            cr.set_source_rgba(*C["cream"], a)
            proc = port_info["process"]
            if len(proc) > 16:
                proc = proc[:15] + "…"
            cr.move_to(pad + 60, row_y + 12)
            cr.show_text(proc)

            # PID
            cr.set_source_rgba(*C["label"], a)
            cr.move_to(pad + 180, row_y + 12)
            cr.show_text(str(port_info["pid"]) if port_info["pid"] else "—")

            # Kill button (X)
            if port_info["pid"] > 0:
                kx, ky, kw, kh = self._kill_btn_rect(i)
                is_hover = (self.kill_hover == i)
                if is_hover:
                    rounded_rect(cr, kx - 2, ky - 1, kw + 4, kh + 2, 3)
                    cr.set_source_rgba(*C["red"], a * 0.2)
                    cr.fill()
                cr.set_font_size(10)
                cr.set_source_rgba(*C["red"] if is_hover else C["label"], a)
                cr.move_to(kx + 2, ky + 12)
                cr.show_text("✕")

        # Scroll indicator
        if len(self.ports) > MAX_VISIBLE:
            total = len(self.ports)
            bar_h = max(20, int(needed_h * 0.4 * MAX_VISIBLE / total))
            track_h = needed_h - TITLE_H - 40
            bar_y = TITLE_H + 20 + int((track_h - bar_h) * self.scroll_offset / (total - MAX_VISIBLE))
            rounded_rect(cr, w - 6, bar_y, 3, bar_h, 1.5)
            cr.set_source_rgba(*C["dim"], a * 0.5)
            cr.fill()

        if needed_h != self.content_h:
            self.content_h = needed_h
            self.canvas.set_size_request(WIDGET_W, needed_h)


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    w = PortScoutWidget()
    w.connect("destroy", Gtk.main_quit)
    Gtk.main()
