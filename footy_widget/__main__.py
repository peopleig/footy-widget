"""Launch the native app. Demo is offline; real mode uses one shared provider engine."""

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("demo", "football-data.org"), default="football-data.org")
    parser.add_argument("--ready-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--gapplication-service", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--remember-key", action="store_true", help="Save the env key to Secret Service, falling back to this session")
    parser.add_argument("--widgets", action="store_true", help="Open Widgets")
    parser.add_argument("--settings", action="store_true", help="Open Settings")
    parser.add_argument("--stop-tracking", action="store_true", help="Stop background tracking without opening a window")
    parser.add_argument("--stop-service", action="store_true", help="Stop tracking, close clients and exit the shared service")
    parser.add_argument("--open-fixture", help=argparse.SUPPRESS)
    parser.add_argument("--local", action="store_true", help="Run without session D-Bus")
    parser.add_argument("--state-file")
    parser.add_argument("--smoke-test", action="store_true", help="Exercise the real GTK UI with isolated state, then exit")
    parser.add_argument("--capture-dir", type=Path, help="Capture app-only X11 screenshots during --smoke-test")
    args = parser.parse_args()
    from .config import Credentials, load_env, state_path
    load_env()
    args.state_file = args.state_file or state_path(args.provider)
    if args.stop_service or args.stop_tracking:
        import json
        from gi.repository import Gio, GLib
        from .service import BUS_NAME, OBJECT_PATH, INTERFACE
        try:
            connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            connection.call_sync(BUS_NAME, OBJECT_PATH, INTERFACE, "Command",
                GLib.Variant("(s)", (json.dumps({"action": "shutdown_service" if args.stop_service else "stop_tracking"}),)), None, Gio.DBusCallFlags.NO_AUTO_START, 1500, None)
        except GLib.Error:
            print("No shared service is running")
        else:
            print("Tracking stopped; shared service is exiting" if args.stop_service else "Tracking stopped")
        return 0
    if args.smoke_test:
        args.provider = "demo"
    if args.remember_key:
        credentials = Credentials()
        token = credentials.get()
        if not token:
            parser.exit(1, "Add FOOTBALL_DATA_API_KEY to .env first.\n")
        stored = credentials.set(token, remember=True)
        print("Key saved to Secret Service" if stored else "Secret Service unavailable; key is session-only (or loaded from your .env)")
    # Flat 2D views do not need the GL driver/texture cache. Honour explicit overrides.
    os.environ.setdefault("GSK_RENDERER", "cairo")
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Gdk, Gio, GLib, Gtk
    except (ImportError, ValueError) as error:
        parser.exit(1, f"GTK dependencies unavailable: {error}\nSee README.md for the Ubuntu apt install command.\n")
    Gtk.init_check()
    if Gdk.Display.get_default() is None:
        parser.exit(1, "Cannot access a graphical display. Run ./run.sh from your Ubuntu desktop terminal.\n"
                       "A sandbox may block the X11/Wayland socket even when DISPLAY is set.\n"
                       "See SETUP.md for the required packages and installation steps.\n")

    from .client import BusClient, LocalClient
    from .service import BUS_NAME
    from .ui import FootyApplication

    service = None
    client = None
    if not args.local and not args.smoke_test:
        try:
            connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            response = connection.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus", "NameHasOwner", GLib.Variant("(s)", (BUS_NAME,)),
                GLib.VariantType.new("(b)"), Gio.DBusCallFlags.NONE, 1000, None)
            if not response.unpack()[0] and args.provider == "football-data.org":
                try:
                    connection.call_sync(BUS_NAME, "/io/github/footywidget/Demo", "io.github.footywidget.Demo1", "GetSnapshot", None, None, Gio.DBusCallFlags.NONE, 5000, None)
                    client = BusClient(connection)
                except GLib.Error:
                    pass
            if not response.unpack()[0] and client is None:
                service = subprocess.Popen([sys.executable, "-m", "footy_widget.service", "--state-file", args.state_file, "--provider", args.provider],
                                           cwd=Path(__file__).resolve().parent.parent, start_new_session=True)
                for attempt in range(20):
                    try:
                        client = BusClient(connection)
                        break
                    except GLib.Error:
                        if service.poll() is not None:
                            break
                        time.sleep(.05)
                if client is None:
                    raise RuntimeError("Shared service did not become available")
            elif client is None:
                client = BusClient(connection)
            if client and bool(client.state.get("demo", True)) != (args.provider == "demo"):
                client.close()
                parser.exit(1, "Another provider mode owns the shared service. Close it before switching modes.\n")
        except (GLib.Error, RuntimeError) as error:
            print(f"Session D-Bus unavailable; using local mode.\n{error}", file=sys.stderr)
            if service and service.poll() is None:
                service.terminate()
                service.wait(timeout=3)
            service = None
    if client is None:
        try:
            client = LocalClient(":memory:" if args.smoke_test else args.state_file, provider=args.provider)
        except (RuntimeError, ValueError) as error:
            parser.exit(1, f"Cannot start data engine: {error}\n")
    app = FootyApplication(client)
    app.initial_fixture = args.open_fixture
    app.ready_file = args.ready_file
    if args.settings:
        app.page = "Settings"
        if client.mode == "bus":
            client.command("open_settings")
    if args.widgets:
        app.page = "Widgets"
        if client.mode == "bus": client.command("open_widgets")
    failures = []
    if args.smoke_test:
        from .smoke import schedule_smoke_test
        schedule_smoke_test(app, args.capture_dir, failures)
    print(f"Footy Widget · {args.provider} · {client.mode} transport", flush=True)
    try:
        result = app.run([sys.argv[0]] + (["--gapplication-service"] if args.gapplication_service else []))
    finally:
        client.close()
        # The shared service owns its own tracking preference and stop state.
        # Closing a GUI is not a signal to kill other clients or enabled background work.
    return 1 if failures or not app.window else result


if __name__ == "__main__":
    raise SystemExit(main())
