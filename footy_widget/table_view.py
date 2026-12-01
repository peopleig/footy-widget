"""Stable standings rows and a finite tab underline; updates retain keyboard focus."""
import json
from gi.repository import GLib, Gtk
from .ui import box, button, label, spacer, data_status

HEADERS = [("#", 25), ("CLUB", 175), ("P", 24), ("W", 24), ("D", 24), ("L", 24), ("GD", 30), ("PTS", 35), ("FORM", 65)]


class TableView(Gtk.Box):
    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.app = app
        self.tabs = {}
        self.rows = {}
        self.tick_id = None
        self.underline_x = 0
        self.underline_width = 0
        self.source = label("", "small muted", wrap=True)
        self.append(self.source)
        self.tab_overlay = Gtk.Overlay()
        self.tab_box = box(spacing=10)
        self.tab_overlay.set_child(self.tab_box)
        self.underline = Gtk.Box(can_target=False, halign=Gtk.Align.START, valign=Gtk.Align.END)
        self.underline.add_css_class("table-underline")
        self.underline.set_size_request(1, 3)
        self.tab_overlay.add_overlay(self.underline)
        self.append(self.tab_overlay)
        self.group = label("", "small muted", wrap=True)
        self.append(self.group)
        self.frame = box(True, 5, "table")
        header = box(spacing=10, css="table-row")
        for title, width in HEADERS:
            cell = label(title, "table-head", 0 if title == "CLUB" else .5)
            cell.set_size_request(width, -1)
            cell.set_hexpand(title == "CLUB")
            header.append(cell)
        self.frame.append(header)
        self.list = box(True, 5)
        self.frame.append(self.list)
        self.append(self.frame)
        self.connect("unmap", lambda *unused: self.stop())
        self.update(app.client.state)

    def select(self, key):
        self.app.active_league = key
        self.update(self.app.client.state)

    def update(self, state):
        self.source.set_text(data_status(state))
        tables = state["tables"]
        if self.app.active_league not in tables:
            self.app.active_league = next(iter(tables), None)
        for key in list(self.tabs):
            if key not in tables:
                self.tab_box.remove(self.tabs.pop(key))
        for key in tables:
            info = state.get("table_groups", {}).get(key, {})
            title = state["leagues"].get(info.get("league", key), key)
            if info.get("group") not in (None, "Matchday", "League phase"):
                title += " · " + info["group"]
            if info.get("type") not in (None, "TOTAL"):
                title += " · " + info["type"]
            if key not in self.tabs:
                self.tabs[key] = button(title, lambda value=key: self.select(value))
                self.tab_box.append(self.tabs[key])
            self.tabs[key].set_label(title)
        current = self.app.active_league
        info = state.get("table_groups", {}).get(current, {})
        self.group.set_text(info.get("name", "Demo standings" if state.get("demo", True) else "Standings unavailable or still loading"))
        active = set()
        previous = None
        followed = set(state["priorities"])
        for rank, item in enumerate(tables.get(current, []), 1):
            ident = item["id"]
            active.add(ident)
            if ident not in self.rows:
                row = box(spacing=10, css="table-row")
                cells = []
                for index, (title, width) in enumerate(HEADERS):
                    cell = label("", "points" if index == 7 else "form" if index == 8 else None, 0 if index == 1 else .5)
                    cell.set_size_request(width, -1)
                    cell.set_hexpand(index == 1)
                    row.append(cell)
                    cells.append(cell)
                self.list.append(row)
                self.rows[ident] = (row, cells)
            row, cells = self.rows[ident]
            row.insert_after(self.list, previous)
            previous = row
            (row.add_css_class if f"club:{ident}" in followed else row.remove_css_class)("favourite")
            gd = item.get("gd")
            if gd is None and item.get("gf") is not None and item.get("ga") is not None:
                gd = item["gf"] - item["ga"]
            values = [item.get("position", rank), item["team"], item["p"], item["w"], item["d"], item["l"], gd, item["pts"], item["form"]]
            for cell, value in zip(cells, values):
                text = "—" if value is None else str(value)
                if cell.get_text() != text:
                    cell.set_text(text)
        for ident in list(self.rows):
            if ident not in active:
                self.list.remove(self.rows.pop(ident)[0])
        self.frame.set_visible(bool(tables))
        self.underline.set_visible(bool(tables))
        GLib.idle_add(self.retarget)

    def retarget(self):
        selected = self.tabs.get(self.app.active_league)
        if not selected or not self.get_mapped():
            return False
        ok, bounds = selected.compute_bounds(self.tab_overlay)
        if not ok:
            return False
        self.stop()
        target, width = bounds.get_x(), bounds.get_width()
        motion = self.app.client.state["settings"]["motion"] == "system" and self.app.client.state["animations"] and Gtk.Settings.get_default().get_property("gtk-enable-animations")
        if motion and abs(self.underline_x - target) > .5:
            self.transition = (self.underline_x, self.underline_width, target, width, GLib.get_monotonic_time())
            self.tick_id = self.add_tick_callback(self.tick)
        else:
            self.position(target, width)
        return False

    def position(self, x, width):
        self.underline_x, self.underline_width = x, width
        self.underline.set_margin_start(max(0, round(x)))
        self.underline.set_size_request(max(1, round(width)), 3)

    def tick(self, widget, clock):
        x, width, target, target_width, start = self.transition
        t = min(1, (GLib.get_monotonic_time() - start) / 160000)
        eased = 1 - (1 - t) ** 3
        self.position(x + (target - x) * eased, width + (target_width - width) * eased)
        if t == 1:
            self.tick_id = None
            return False
        return True

    def stop(self):
        if self.tick_id is not None:
            self.remove_tick_callback(self.tick_id)
            self.tick_id = None
