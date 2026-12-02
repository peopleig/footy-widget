#!/usr/bin/python3
"""Private-bus smoke: shared clients, bounded commands, disconnect and reconnect."""
import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gi.repository import Gio, GLib
from footy_widget.client import BusClient

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--inner", action="store_true", help=argparse.SUPPRESS)
parser.add_argument("--cached-real-state", type=Path, help="Reuse an already fetched real SQLite cache; no forced refresh")
args = parser.parse_args()
if not args.inner:
    raise SystemExit(subprocess.call(["dbus-run-session", "--", "/usr/bin/python3", __file__, "--inner", *sys.argv[1:]]))


def until(predicate):
    deadline = time.monotonic() + 5
    context = GLib.MainContext.default()
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("Timed out waiting for D-Bus state")


with tempfile.TemporaryDirectory() as directory:
    state_file = Path(directory) / "state.sqlite3"
    provider = "football-data.org" if args.cached_real_state else "demo"
    if args.cached_real_state:
        shutil.copyfile(args.cached_real_state, state_file)
    def start():
        return subprocess.Popen(["/usr/bin/python3", "-m", "footy_widget.service", "--state-file", str(state_file), "--provider", provider])
    child = start()
    clients = []
    try:
        connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        for attempt in range(50):
            try:
                first = BusClient(connection)
                clients.append(first)
                break
            except GLib.Error:
                if child.poll() is not None:
                    raise RuntimeError("Service exited before becoming available")
                time.sleep(.05)
        assert clients, "Service startup timed out"
        second = BusClient(connection)
        clients.append(second)
        first.error_handler = lambda message: None
        second.error_handler = lambda message: None
        previous = first.state["revision"]
        if args.cached_real_state:
            team = next(iter(first.state["teams"]))
            first.command("add_widget", team=team)
            until(lambda: first.state["revision"] > previous and second.state["revision"] > previous)
            assert first.state["widgets"] == second.state["widgets"]
            count = len(first.state["widgets"])
        else:
            first.command("goal")
            until(lambda: first.state["matches"][0]["home_score"] == 3 and second.state["matches"][0]["home_score"] == 3)
            assert first.state["matches"][0]["home_score"] == 3
            assert second.state["matches"][0]["home_score"] == 3
        try:
            first.proxy.call_sync("Command", GLib.Variant("(s)", ("x" * 17000,)), Gio.DBusCallFlags.NONE, 1500, None)
            raise AssertionError("Oversized command was accepted")
        except GLib.Error:
            pass
        child.terminate()
        child.wait(timeout=3)
        until(lambda: first.state.get("freshness", {}).get("status") == "offline")
        child = start()
        until(lambda: first.proxy.get_name_owner() is not None and first.state.get("freshness", {}).get("status") != "offline")
        if args.cached_real_state:
            assert len(first.state["widgets"]) == count
            assert first.state.get("freshness", {}).get("session_requests", 0) == 0
            assert second.state.get("freshness", {}).get("session_requests", 0) == 0
        if not args.cached_real_state:
            first.command("set_settings", values={"background": True, "fallback": False})
            until(lambda: second.state["settings"]["background"])
            first.close()
            second.close()
            clients.clear()
            def direct(action, **values):
                return __import__('json').loads(connection.call_sync("io.github.footywidget.Demo", "/io/github/footywidget/Demo", "io.github.footywidget.Demo1", "Command",
                    GLib.Variant("(s)", (__import__('json').dumps({"action": action, **values}),)), None, Gio.DBusCallFlags.NONE, 1500, None).unpack()[0])
            snapshot = direct("goal")
            assert snapshot["presentation"]["enabled"]
            assert snapshot["presentation"]["pending_count"] == 1
            snapshot = direct("stop_tracking")
            assert snapshot["presentation"]["visible"] is None
            third = BusClient(connection)
            clients.append(third)
            assert not third.state["tracking_enabled"], "Reconnection resumed stopped tracking"
            snapshot = direct("resume_tracking")
            assert snapshot["tracking_enabled"]
            print("D-Bus lifecycle passed: GUI clients closed, background event admitted, stop persisted across reconnect")
        print("D-Bus smoke passed: shared clients, bounded commands, service-unavailable state, restart/reconnect" + ("; cached real data made zero requests" if args.cached_real_state else ""))
    finally:
        for client in clients:
            client.close()
        child.terminate()
        child.wait(timeout=3)
