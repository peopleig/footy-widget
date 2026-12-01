"""Stable native preferences; desktop policy remains owned by the shared engine."""
from gi.repository import Gtk
from .ui import box, button, label, spacer
from .events import CATEGORIES
from .replay import SCENARIOS


class SettingsView(Gtk.Box):
    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.app = app
        self.updating = False
        self.switches, self.choices = {}, {}
        self.status = label("", "small muted", wrap=True)
        self.append(self.status)
        lifecycle = box(spacing=12)
        self.resume = button("Resume tracking", lambda: app.command("resume_tracking"), "primary")
        self.stop = button("Stop tracking", lambda: app.command("stop_tracking"))
        lifecycle.append(self.resume)
        lifecycle.append(self.stop)
        lifecycle.append(button("Stop tracking and quit", app.stop_and_quit))
        self.append(lifecycle)
        self.append(label("Closing the GUI leaves tracking running only when background tracking is enabled. Stop tracking persists until you explicitly Resume; reconnecting never resumes it.", "help-box small", wrap=True))
        for key, title in [("autostart", "Start desktop widgets and tracking when I log in"), ("background", "Track in the background after closing the GUI"),
                           ("notifications", "Show match reactions"), ("fallback", "Use system notifications when the Shell extension is unavailable"),
                           ("presentation", "Presentation mode · suppress reactions"), ("spoiler", "Spoiler mode · hide scores and reactions"),
                           ("quiet_enabled", "Enable quiet hours")]:
            row = box(spacing=12)
            row.append(label(title, "small", wrap=True))
            row.append(spacer())
            switch = Gtk.Switch(valign=Gtk.Align.CENTER)
            switch.connect("notify::active", lambda widget, unused, k=key: self.change(k, widget.get_active()))
            row.append(switch)
            self.switches[key] = switch
            self.append(row)
        self.choice("motion", "Motion", [("system", "System default"), ("reduced", "Reduced · static illustrations"), ("off", "Off · instant updates")])
        self.choice("corner", "Popup corner", [(key, key.replace("-", " ").title()) for key in ("bottom-left", "bottom-right", "top-left", "top-right")])
        monitors = [("primary", "Primary monitor")] + [(m["id"], m["id"]) for m in app.client.state.get("monitors", [])]
        self.choice("monitor", "Popup monitor", monitors)
        self.choice("fullscreen", "While a window is fullscreen", [("suppress", "Suppress reactions"), ("summary", "Static summary · explicitly allowed")])
        quiet = box(spacing=12)
        quiet.append(label("Quiet hours (local time)", "small"))
        self.start = Gtk.Entry(placeholder_text="22:00", max_length=5, width_chars=5)
        self.end = Gtk.Entry(placeholder_text="08:00", max_length=5, width_chars=5)
        quiet.append(self.start)
        quiet.append(label("to", "small"))
        quiet.append(self.end)
        quiet.append(button("Save hours", lambda: app.command("set_settings", values={"quiet_start": self.start.get_text(), "quiet_end": self.end.get_text()})))
        self.append(quiet)
        self.append(label("Reaction categories", "team-name"))
        categories = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4)
        self.category_checks = {}
        for key in sorted(CATEGORIES):
            check = Gtk.CheckButton(label=key.replace("_", " ").title())
            check.connect("toggled", lambda unused: self.save_categories())
            self.category_checks[key] = check
            categories.insert(check, -1)
        self.append(categories)
        actions = box(spacing=12)
        actions.append(button("Preview popup placement", lambda: app.command("preview_popup")))
        actions.append(button("Mute selected match", self.mute_selected))
        actions.append(button("Clear match mutes", lambda: app.command("set_settings", values={"muted_matches": [], "mute_until": 0})))
        self.append(actions)
        self.append(label("System-notification fallback is static and placed by the desktop. It cannot guarantee a bottom-left corner. No popup opens the GUI unless you click its body or Open match.", "footnote", wrap=True))
        if app.client.state.get("demo", True):
            self.append(label("Synthetic replay scenarios", "section-title"))
            row = box(spacing=12)
            self.scenario = Gtk.DropDown.new_from_strings([name.replace("-", " ").title() for name in SCENARIOS])
            self.scenario.set_hexpand(True)
            row.append(self.scenario)
            row.append(button("Run scenario", lambda: app.command("replay_scenario", name=SCENARIOS[self.scenario.get_selected()]), "primary"))
            self.append(row)
            self.append(button("Clear synthetic lock/fullscreen policy", lambda: app.command("set_context", values={"locked": False, "fullscreen": False, "overview": False, "suspended": False})))
        self.update(app.client.state)

    def choice(self, key, title, items):
        row = box(spacing=12)
        row.append(label(title, "small"))
        chooser = Gtk.DropDown.new_from_strings([value for ident, value in items])
        chooser.set_hexpand(True)
        chooser.connect("notify::selected", lambda widget, unused: self.change(key, items[widget.get_selected()][0]) if widget.get_selected() < len(items) else None)
        row.append(chooser)
        self.choices[key] = (chooser, [ident for ident, value in items])
        self.append(row)

    def change(self, key, value):
        if not self.updating:
            self.app.command("set_settings", values={key: value})

    def save_categories(self):
        if not self.updating:
            self.app.command("set_settings", values={"categories": [key for key, widget in self.category_checks.items() if widget.get_active()]})

    def mute_selected(self):
        state = self.app.client.state
        if state["selected"]:
            self.app.command("set_settings", values={"muted_matches": list(dict.fromkeys(state["settings"]["muted_matches"] + [state["selected"]]))})

    def update(self, state):
        self.updating = True
        settings = state["settings"]
        for key, widget in self.switches.items():
            widget.set_active(settings[key])
        for key, (widget, choices) in self.choices.items():
            widget.set_selected(choices.index(settings[key]) if settings[key] in choices else 0)
        for key, widget in self.category_checks.items():
            widget.set_active(key in settings["categories"])
        if not self.start.has_focus():
            self.start.set_text(settings["quiet_start"])
        if not self.end.has_focus():
            self.end.set_text(settings["quiet_end"])
        self.resume.set_sensitive(not state["tracking_enabled"])
        self.stop.set_sensitive(state["tracking_enabled"])
        self.status.set_text(("Tracking enabled" if state["tracking_enabled"] else "Tracking stopped") + " · " +
                             ("GNOME Shell presenter connected" if state.get("presenter") else "System-notification fallback" if settings["fallback"] else "Desktop presenter unavailable") +
                             (" · local mode cannot continue after the GUI closes" if self.app.client.mode == "local" else ""))
        self.updating = False
