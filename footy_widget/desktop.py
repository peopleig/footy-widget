"""Per-user desktop integration. No token, network or privileged operations."""
import os
import shlex
from pathlib import Path

APP_ID = "io.github.footywidget.App"
ROOT = Path(__file__).resolve().parent.parent


def config_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "footy-widget"


def executable(name):
    installed = ROOT.parent.parent / "bin" / name
    if installed.is_file():
        return str(installed)
    return None


def autostart_path():
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "io.github.footywidget.Tracker.desktop"


def set_autostart(enabled, program=None):
    path = autostart_path()
    if not enabled:
        path.unlink(missing_ok=True)
        return
    program = program or executable("footy-widget-service")
    if program is None:
        raise ValueError("Install Footy Widget before enabling login startup")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Desktop Exec quoting follows the desktop-entry specification, not shell syntax.
    quoted = '"' + program.replace('\\', '\\\\').replace('"', '\\"').replace('`', '\\`').replace('$', '\\$') + '"'
    contents = f"[Desktop Entry]\nType=Application\nName=Footy Widget background tracker\nComment=Restore desktop cards and watch followed matches\nExec={quoted} --login\nIcon={APP_ID}\nTerminal=false\nOnlyShowIn=GNOME;\nX-GNOME-Autostart-enabled=true\n"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(contents)
    temporary.replace(path)


def load_builder(name):
    from gi.repository import Gio, Gtk
    bundle = ROOT / "data/footy-widget.gresource"
    if bundle.exists():
        global _resource
        if "_resource" not in globals():
            _resource = Gio.Resource.load(str(bundle))
            Gio.resources_register(_resource)
        return Gtk.Builder.new_from_resource(f"/io/github/footywidget/ui/{name}")
    return Gtk.Builder.new_from_file(str(ROOT / "data/ui" / name))
