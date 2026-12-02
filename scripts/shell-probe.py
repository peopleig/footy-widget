#!/usr/bin/python3
"""Typing/click target used only inside the isolated Shell acceptance session."""
import json
import sys
from pathlib import Path
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

path = Path(sys.argv[1])
state = {"text": "", "clicks": 0}
app = Gtk.Application(application_id="io.github.footywidget.AcceptanceProbe")


def save():
    path.write_text(json.dumps(state))


def activate(application):
    window = Gtk.ApplicationWindow(application=application, title="Footy Acceptance Typing", default_width=1000, default_height=700)
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    entry = Gtk.Entry(placeholder_text="Input focus must survive a popup")
    def typed(widget):
        state["text"] = widget.get_text()
        save()
    entry.connect("changed", typed)
    root.append(entry)
    target = Gtk.Button(label="Clicks outside the popup must reach this application", vexpand=True, hexpand=True)
    def clicked(widget):
        state["clicks"] += 1
        save()
    target.connect("clicked", clicked)
    root.append(target)
    window.set_child(root)
    window.connect("notify::is-active", lambda widget, unused: entry.grab_focus() if widget.is_active() else None)
    window.present()
    entry.grab_focus()
    save()


app.connect("activate", activate)
app.run([sys.argv[0]])
