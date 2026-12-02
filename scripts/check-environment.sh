#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
/usr/bin/python3 - <<'PY'
import os
import platform
import shutil
import subprocess
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, Gdk, Gio, GLib
print("Platform:", platform.freedesktop_os_release().get("PRETTY_NAME"))
print("Desktop:", os.environ.get("XDG_CURRENT_DESKTOP", "unknown"))
print("Session:", os.environ.get("XDG_SESSION_TYPE", "unknown"))
print("GTK:", Gtk.get_major_version(), Gtk.get_minor_version())
print("libadwaita:", Adw.get_major_version(), Adw.get_minor_version())
Gtk.init_check()
print("Display:", "available" if Gdk.Display.get_default() else "unavailable (DISPLAY alone is insufficient)")
if shutil.which("gnome-shell"):
    subprocess.run(["gnome-shell", "--version"], check=False)
try:
    Gio.bus_get_sync(Gio.BusType.SESSION, None)
    print("Session D-Bus: available")
except GLib.Error as error:
    print("Session D-Bus: unavailable; use ./run.sh --local")
    print(str(error))
PY
