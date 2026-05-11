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
MIN_W = 280
MIN_H = 120
TITLE_H = 36
COG_SIZE = 20
ROW_H = 22
MAX_VISIBLE_DEFAULT = 15  # fallback, actual is calculated from widget height
RESIZE_MARGIN = 8

# Port Scout palette — cool blue/teal
C = {
    "bg":         (0.090, 0.110, 0.145),
    "accent":     (0.318, 0.702, 0.812),
    "cream":      (0.847, 0.878, 0.918),
    "label":      (0.400, 0.447, 0.533),
    "dim":        (0.200, 0.235, 0.302),
    "bar_empty":  (0.161, 0.196, 0.259),
    "amber":      (0.910, 0.733, 0.298),
    "red":        (1.000, 0.373, 0.333),
    "green":      (0.400, 0.780, 0.467),
}

CSS_TEMPLATE = """
window {{ background-color: transparent; }}
.settings-window {{ background-color: {bg_hex}; border: 1px solid #ffffff; border-radius: 8px; }}
.settings-window * {{ color: {text_hex}; }}
.settings-window label {{ color: {label_hex}; font-size: 12px; }}
scale trough {{ background-color: {dim_hex}; min-height: 4px; border-radius: 2px; }}
scale highlight {{ background-color: {accent_hex}; min-height: 4px; border-radius: 2px; }}
scale slider {{ background-color: {text_hex}; min-width: 14px; min-height: 14px; border-radius: 7px; }}
button {{ background-color: {dim_hex}; color: {text_hex}; border: 1px solid {dim_hex}; border-radius: 4px; padding: 6px 14px; font-size: 11px; font-weight: bold; }}
button:hover {{ background-color: {accent_hex}; color: {bg_hex}; }}
.close-x {{ background: transparent; border: none; padding: 4px 10px; font-size: 16px; font-weight: bold; color: #ffffff; min-width: 24px; }}
.close-x:hover {{ color: {red_hex}; background: transparent; }}
.quit-btn {{ background-color: transparent; color: {red_hex}; border: 1px solid {red_hex}; }}
.quit-btn:hover {{ background-color: {red_hex}; color: {bg_hex}; }}
*:link, button:link {{ color: {label_hex}; background: transparent; border: none; padding: 0; font-size: 9px; }}
*:link:hover, button:link:hover {{ color: {accent_hex}; background: transparent; }}
switch {{ background-color: {dim_hex}; border-radius: 12px; min-height: 20px; min-width: 40px; }}
switch:checked {{ background-color: {accent_hex}; }}
switch slider {{ background-color: {text_hex}; border-radius: 10px; min-height: 16px; min-width: 16px; }}
"""


def load_settings():
    defaults = {"opacity": 0.90, "x": -1, "y": -1, "w": 320, "h": 400, "font_size": 10}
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
    ports = []
    try:
        result = subprocess.run(
            ["ss", "-tlnp"], capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.strip().split("\n")[1:]:
            parts = line.split()
            if len(parts) < 5:
                continue
            local_addr = parts[3]
            if ":" in local_addr:
                port_str = local_addr.rsplit(":", 1)[-1]
                try:
                    port = int(port_str)
                except ValueError:
                    continue
            else:
                continue
            proc_name = ""
            pid = 0
            for p in parts:
                if "users:" in p:
                    try:
                        name_start = p.index('("') + 2
                        name_end = p.index('"', name_start)
                        proc_name = p[name_start:name_end]
                        pid_start = p.index("pid=") + 4
                        pid_end = p.index(",", pid_start)
                        pid = int(p[pid_start:pid_end])
                    except (ValueError, IndexError):
                        pass
            if any(ep["port"] == port for ep in ports):
                continue
            ports.append({"port": port, "process": proc_name or "unknown", "pid": pid})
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
    th = math.pi / teeth / 2.2
    cr.new_path()
    for i in range(teeth):
        a = 2 * math.pi * i / teeth
        cr.line_to(cx + outer * math.cos(a - th), cy + outer * math.sin(a - th))
        cr.line_to(cx + outer * math.cos(a + th), cy + outer * math.sin(a + th))
        na = 2 * math.pi * (i + 0.5) / teeth
        cr.line_to(cx + inner * math.cos(na - th), cy + inner * math.sin(na - th))
        cr.line_to(cx + inner * math.cos(na + th), cy + inner * math.sin(na + th))
    cr.close_path()
    cr.fill()
    cr.set_source_rgba(*C["bg"], alpha)
    cr.arc(cx, cy, radius * 0.25, 0, 2 * math.pi)
    cr.fill()
    cr.restore()


class SettingsWindow(Gtk.Window):
    """Standalone settings window — not constrained by widget size."""

    def __init__(self, widget_app):
        super().__init__(title=f"{APP_NAME} Settings")
        self.app = widget_app
        self.set_default_size(300, 340)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        # Position over the widget
        wx, wy = widget_app.get_position()
        ww = widget_app.widget_w
        self.move(wx + ww // 2 - 150, wy + 30)
        self.get_style_context().add_class("settings-window")
        self.connect("delete-event", self.on_close)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        vbox.set_margin_start(16)
        vbox.set_margin_end(16)
        vbox.set_margin_top(10)
        vbox.set_margin_bottom(14)

        # Header with X close
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        title = Gtk.Label()
        title.set_markup(f'<span font_desc="12" weight="bold">Settings</span>')
        title.set_halign(Gtk.Align.START)
        header.pack_start(title, True, True, 0)
        close_btn = Gtk.Button(label="✕")
        close_btn.get_style_context().add_class("close-x")
        close_btn.connect("clicked", lambda _: self.on_close(None, None))
        header.pack_end(close_btn, False, False, 0)
        vbox.pack_start(header, False, False, 0)

        sep = Gtk.Separator()
        vbox.pack_start(sep, False, False, 0)

        # Opacity
        lbl = Gtk.Label(label="Opacity")
        lbl.set_halign(Gtk.Align.START)
        vbox.pack_start(lbl, False, False, 0)

        self.opacity_slider = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.2, 1.0, 0.05)
        self.opacity_slider.set_value(self.app.alpha)
        self.opacity_slider.set_draw_value(True)
        self.opacity_slider.set_value_pos(Gtk.PositionType.RIGHT)
        self.opacity_slider.connect("value-changed", self.on_opacity)
        vbox.pack_start(self.opacity_slider, False, False, 0)

        # Text size
        ts_lbl = Gtk.Label(label="Text Size")
        ts_lbl.set_halign(Gtk.Align.START)
        vbox.pack_start(ts_lbl, False, False, 0)

        self.text_size_slider = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 7, 16, 1)
        self.text_size_slider.set_value(self.app.font_size)
        self.text_size_slider.set_draw_value(True)
        self.text_size_slider.set_digits(0)
        self.text_size_slider.set_value_pos(Gtk.PositionType.RIGHT)
        self.text_size_slider.connect("value-changed", self.on_text_size)
        vbox.pack_start(self.text_size_slider, False, False, 0)

        # Autostart
        auto_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        auto_lbl = Gtk.Label(label="Auto Start")
        auto_lbl.set_halign(Gtk.Align.START)
        auto_box.pack_start(auto_lbl, True, True, 0)
        self.auto_switch = Gtk.Switch()
        self.auto_switch.set_active(AUTOSTART_FILE.exists())
        self.auto_switch.connect("state-set", self.on_autostart)
        auto_box.pack_end(self.auto_switch, False, False, 0)
        vbox.pack_start(auto_box, False, False, 0)

        # Attribution
        attr = Gtk.LinkButton.new_with_label("https://boutabyte.com", "Built by Boutabyte")
        attr.set_halign(Gtk.Align.CENTER)
        vbox.pack_start(attr, False, False, 6)

        # Quit
        quit_btn = Gtk.Button(label="Quit Widget")
        quit_btn.get_style_context().add_class("quit-btn")
        quit_btn.connect("clicked", lambda _: Gtk.main_quit())
        vbox.pack_start(quit_btn, False, False, 2)

        self.add(vbox)
        self.show_all()

    def on_close(self, *args):
        self.hide()
        self.app.settings_win = None
        return True

    def on_opacity(self, scale):
        self.app.alpha = round(scale.get_value(), 2)
        self.app.settings["opacity"] = self.app.alpha
        save_settings(self.app.settings)
        self.app.canvas.queue_draw()

    def on_text_size(self, scale):
        self.app.font_size = int(scale.get_value())
        self.app.settings["font_size"] = self.app.font_size
        save_settings(self.app.settings)
        self.app.canvas.queue_draw()

    def on_autostart(self, switch, state):
        if state:
            AUTOSTART_DIR.mkdir(parents=True, exist_ok=True)
            AUTOSTART_FILE.write_text(
                f"[Desktop Entry]\nType=Application\n"
                f"Name=BB Widget: Port Scout\nComment=Active port monitor\n"
                f"Exec=python3 {WIDGET_SCRIPT}\nHidden=false\nNoDisplay=false\n"
                f"X-GNOME-Autostart-enabled=true\nX-GNOME-Autostart-Delay=5\n"
            )
        else:
            if AUTOSTART_FILE.exists():
                AUTOSTART_FILE.unlink()
        return False


class PortScoutWidget(Gtk.Window):
    def __init__(self):
        super().__init__(title=APP_NAME)
        self.settings = load_settings()
        self.alpha = self.settings["opacity"]
        self.font_size = self.settings.get("font_size", 10)
        self.ports = []
        self.drag_offset = None
        self.resize_edge = None
        self.cog_hover = False
        self.kill_hover = -1
        self.scroll_offset = 0
        self.settings_win = None
        self.widget_w = self.settings.get("w", 320)
        self.widget_h = self.settings.get("h", 300)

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

        self.canvas = Gtk.DrawingArea()
        self.canvas.set_size_request(self.widget_w, self.widget_h)
        self.canvas.connect("draw", self.on_draw)
        self.canvas.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
            Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.SCROLL_MASK
        )
        self.canvas.connect("button-press-event", self.on_press)
        self.canvas.connect("button-release-event", self.on_release)
        self.canvas.connect("motion-notify-event", self.on_motion)
        self.canvas.connect("scroll-event", self.on_scroll)
        self.add(self.canvas)

        # CSS
        css = Gtk.CssProvider()
        css.load_from_data(CSS_TEMPLATE.format(
            bg_hex="#171c25", text_hex="#d8e0ea", label_hex="#667288",
            dim_hex="#333c4d", accent_hex="#51b3cf", red_hex="#ff5f55",
        ).encode())
        Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.refresh_data()
        GLib.timeout_add_seconds(POLL_SECONDS, self.refresh_data)
        self.show_all()

    def _max_visible(self):
        """Calculate how many rows fit in the current widget height."""
        # Rows start at y=46 from top, need ~6px bottom margin
        usable = self.widget_h - 46 - 6
        return max(1, usable // ROW_H)

    def _cog_rect(self):
        return (self.widget_w - 14 - COG_SIZE, 8, COG_SIZE, COG_SIZE)

    def _in_cog(self, x, y):
        cx, cy, cw, ch = self._cog_rect()
        return cx <= x <= cx + cw and cy <= y <= cy + ch

    def _kill_btn_rect(self, row_index):
        y_start = TITLE_H + 26 + row_index * ROW_H
        return (self.widget_w - 14 - 16, y_start + 2, 16, 16)

    def _in_kill_btn(self, x, y, row_index):
        bx, by, bw, bh = self._kill_btn_rect(row_index)
        return bx <= x <= bx + bw and by <= y <= by + bh

    def _resize_edge_at(self, x, y):
        w, h = self.widget_w, self.widget_h
        m = RESIZE_MARGIN
        left = x <= m
        right = x >= w - m
        top = y <= m
        bottom = y >= h - m
        if right and bottom:
            return "se"
        if left and bottom:
            return "sw"
        if right and top:
            return "ne"
        if left and top:
            return "nw"
        if right:
            return "e"
        if left:
            return "w"
        if bottom:
            return "s"
        if top and y > 0:
            return "n"
        return None

    # ── Input ──
    def on_press(self, widget, event):
        if event.button == 1:
            edge = self._resize_edge_at(event.x, event.y)
            if edge:
                self.resize_edge = edge
                wx, wy = self.get_position()
                self.drag_offset = (event.x_root, event.y_root, self.widget_w, self.widget_h, wx, wy)
                return True

            if self._in_cog(event.x, event.y):
                if not self.settings_win:
                    self.settings_win = SettingsWindow(self)
                else:
                    self.settings_win.present()
                return True

            visible = self.ports[self.scroll_offset:self.scroll_offset + self._max_visible()]
            for i, port_info in enumerate(visible):
                if self._in_kill_btn(event.x, event.y, i) and port_info["pid"] > 0:
                    try:
                        os.kill(port_info["pid"], signal.SIGTERM)
                    except Exception:
                        pass
                    GLib.timeout_add(500, self.refresh_data)
                    return True

            if event.y <= TITLE_H:
                self.drag_offset = (event.x_root, event.y_root, *self.get_position())
                self.resize_edge = None
        return True

    def on_release(self, widget, event):
        if self.resize_edge:
            x, y = self.get_position()
            self.settings["w"] = self.widget_w
            self.settings["h"] = self.widget_h
            self.settings["x"] = x
            self.settings["y"] = y
            save_settings(self.settings)
            self.resize_edge = None
            self.drag_offset = None
        elif self.drag_offset:
            self.drag_offset = None
            x, y = self.get_position()
            self.settings["x"] = x
            self.settings["y"] = y
            save_settings(self.settings)
        return True

    def on_motion(self, widget, event):
        if self.resize_edge and self.drag_offset:
            ox, oy, ow, oh, owx, owy = self.drag_offset
            dx = event.x_root - ox
            dy = event.y_root - oy
            new_w, new_h = ow, oh
            new_x, new_y = owx, owy
            edge = self.resize_edge
            if "e" in edge:
                new_w = max(MIN_W, int(ow + dx))
            if "w" in edge:
                new_w = max(MIN_W, int(ow - dx))
                new_x = owx + (ow - new_w)
            if "s" in edge:
                new_h = max(MIN_H, int(oh + dy))
            if "n" in edge:
                new_h = max(MIN_H, int(oh - dy))
                new_y = owy + (oh - new_h)
            self.widget_w = new_w
            self.widget_h = new_h
            self.canvas.set_size_request(new_w, new_h)
            self.resize(new_w, new_h)
            self.move(new_x, new_y)
            self.canvas.queue_draw()
        elif self.drag_offset and not self.resize_edge:
            ox, oy, wx, wy = self.drag_offset
            self.move(int(wx + event.x_root - ox), int(wy + event.y_root - oy))
        else:
            was_cog = self.cog_hover
            self.cog_hover = self._in_cog(event.x, event.y)
            old_kill = self.kill_hover
            self.kill_hover = -1
            visible = self.ports[self.scroll_offset:self.scroll_offset + self._max_visible()]
            for i in range(len(visible)):
                if self._in_kill_btn(event.x, event.y, i):
                    self.kill_hover = i
                    break
            # Cursor
            edge = self._resize_edge_at(event.x, event.y)
            win = self.get_window()
            if win:
                cursor_map = {
                    "se": "se-resize", "sw": "sw-resize", "ne": "ne-resize", "nw": "nw-resize",
                    "e": "e-resize", "w": "w-resize", "s": "s-resize", "n": "n-resize",
                }
                if edge in cursor_map:
                    win.set_cursor(Gdk.Cursor.new_from_name(self.get_display(), cursor_map[edge]))
                else:
                    win.set_cursor(None)
            if was_cog != self.cog_hover or old_kill != self.kill_hover:
                self.canvas.queue_draw()
        return True

    def on_scroll(self, widget, event):
        if event.direction == Gdk.ScrollDirection.DOWN:
            max_off = max(0, len(self.ports) - self._max_visible())
            self.scroll_offset = min(self.scroll_offset + 1, max_off)
        elif event.direction == Gdk.ScrollDirection.UP:
            self.scroll_offset = max(0, self.scroll_offset - 1)
        self.canvas.queue_draw()
        return True

    def refresh_data(self):
        self.ports = get_listening_ports()
        self.scroll_offset = min(self.scroll_offset, max(0, len(self.ports) - self._max_visible()))
        self.canvas.queue_draw()
        return True

    # ── Drawing ──
    def on_draw(self, widget, cr):
        a = self.alpha
        fs = self.font_size
        w = self.widget_w
        h = self.widget_h

        draw_h = h

        cr.set_operator(0)
        cr.paint()
        cr.set_operator(2)

        rounded_rect(cr, 0, 0, w, draw_h, 10)
        cr.set_source_rgba(*C["bg"], a)
        cr.fill()

        rounded_rect(cr, 0.5, 0.5, w - 1, draw_h - 1, 10)
        cr.set_source_rgba(*C["dim"], a * 0.5)
        cr.set_line_width(1)
        cr.stroke()

        pad = 14
        y = 18

        # Title
        cr.select_font_face("JetBrains Mono", 0, 1)
        cr.set_font_size(fs + 3)
        cr.set_source_rgba(*C["accent"], a)
        cr.move_to(pad, y)
        cr.show_text("port")
        tx = cr.get_current_point()[0]
        cr.select_font_face("JetBrains Mono", 0, 0)
        cr.set_source_rgba(*C["cream"], a)
        cr.move_to(tx, y)
        cr.show_text(" scout")

        # Count
        cr.set_font_size(fs - 1)
        count_str = f"{len(self.ports)} active"
        ext = cr.text_extents(count_str)
        cr.set_source_rgba(*C["label"], a)
        cr.move_to(w - pad - COG_SIZE - 8 - ext.width, y)
        cr.show_text(count_str)

        # Cog
        cog_cx = w - pad - COG_SIZE / 2
        cog_cy = y - 4
        cog_color = C["accent"] if self.cog_hover else C["label"]
        draw_cog(cr, cog_cx, cog_cy, 8, cog_color, a)

        y += 8
        cr.set_source_rgba(*C["dim"], a * 0.6)
        cr.set_line_width(0.5)
        cr.move_to(pad, y)
        cr.line_to(w - pad, y)
        cr.stroke()
        y += 6

        if not self.ports:
            cr.select_font_face("JetBrains Mono", 0, 0)
            cr.set_font_size(fs)
            cr.set_source_rgba(*C["label"], a)
            cr.move_to(pad, y + 20)
            cr.show_text("No listening ports detected")
            return

        # Headers
        cr.set_font_size(fs - 2)
        cr.set_source_rgba(*C["label"], a * 0.7)
        cr.move_to(pad, y + 8)
        cr.show_text("PORT")
        cr.move_to(pad + 60, y + 8)
        cr.show_text("PROCESS")
        cr.move_to(pad + 180, y + 8)
        cr.show_text("PID")
        y += 14

        visible = self.ports[self.scroll_offset:self.scroll_offset + self._max_visible()]
        for i, port_info in enumerate(visible):
            row_y = y + i * ROW_H
            if row_y + ROW_H > draw_h - 10:
                break
            if i % 2 == 0:
                rounded_rect(cr, pad - 4, row_y - 2, w - pad * 2 + 8, ROW_H - 2, 3)
                cr.set_source_rgba(*C["dim"], a * 0.2)
                cr.fill()
            cr.set_font_size(fs)
            cr.select_font_face("JetBrains Mono", 0, 1)
            cr.set_source_rgba(*C["accent"], a)
            cr.move_to(pad, row_y + 12)
            cr.show_text(str(port_info["port"]))
            cr.select_font_face("JetBrains Mono", 0, 0)
            cr.set_source_rgba(*C["cream"], a)
            proc = port_info["process"]
            if len(proc) > 16:
                proc = proc[:15] + "…"
            cr.move_to(pad + 60, row_y + 12)
            cr.show_text(proc)
            cr.set_source_rgba(*C["label"], a)
            cr.move_to(pad + 180, row_y + 12)
            cr.show_text(str(port_info["pid"]) if port_info["pid"] else "—")
            if port_info["pid"] > 0:
                kx, ky, kw, kh = self._kill_btn_rect(i)
                is_hover = (self.kill_hover == i)
                if is_hover:
                    rounded_rect(cr, kx - 2, ky - 1, kw + 4, kh + 2, 3)
                    cr.set_source_rgba(*C["red"], a * 0.2)
                    cr.fill()
                cr.set_font_size(fs)
                cr.set_source_rgba(*C["red"] if is_hover else C["label"], a)
                cr.move_to(kx + 2, ky + 12)
                cr.show_text("✕")

        # Resize grip (bottom-right corner dots)
        for dx in range(3):
            for dy in range(3 - dx):
                gx = w - 8 + dx * 3
                gy = draw_h - 8 + dy * 3
                cr.set_source_rgba(*C["label"], a * 0.3)
                cr.arc(gx, gy, 1, 0, 2 * math.pi)
                cr.fill()


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, lambda *_: Gtk.main_quit())
    w = PortScoutWidget()
    w.connect("destroy", Gtk.main_quit)
    Gtk.main()
