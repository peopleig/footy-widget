#!/usr/bin/python3
"""Opt-in native real-data smoke check. Reuses its cache to avoid repeated requests."""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib
from footy_widget.client import LocalClient
from footy_widget.smoke import capture
from footy_widget.ui import FootyApplication

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--capture-dir", type=Path)
args = parser.parse_args()
if args.capture_dir:
    args.capture_dir.mkdir(parents=True, exist_ok=True)
client = LocalClient(".runtime/live-smoke.sqlite3", provider="football-data.org")
app = FootyApplication(client)
failures = []
started = time.monotonic()
phase = 0
requests = None
detail_requests = 0


def screenshot(name, window=None):
    if args.capture_dir:
        capture(window or app.window, args.capture_dir / name)


def tick():
    global phase, requests, detail_requests
    try:
        state = client.state
        if not app.window:
            return True
        if phase == 0:
            if len(state["tables"]) < 3 or not state["matches"] or client.scheduler.pending or time.monotonic() - started < 3:
                if time.monotonic() - started > 90:
                    raise RuntimeError("Real-data load timed out: " + state["freshness"]["message"])
                return True
            assert not state["demo"] and not state["events"]
            assert state["freshness"]["status"] == "delayed", state["freshness"]
            assert all(m["id"].startswith("football-data.org:") for m in state["matches"])
            requests = client.scheduler.request_count
            phase = 1
            return True
        if phase == 1:
            screenshot("live-today.png")
            app.navigate("Tables")
        elif phase == 2:
            screenshot("live-tables.png")
            app.navigate("Following")
        elif phase == 3:
            screenshot("live-following.png")
            app.navigate("Widgets")
            app.open_all_previews()
        elif phase == 4:
            screenshot("live-widgets.png")
            if app.previews:
                screenshot("live-card.png", next(iter(app.previews.values())))
            app.open_match(state["matches"][0]["id"])
            detail_requests = client.scheduler.request_count - requests
        elif phase == 5:
            if app.matches:
                screenshot("live-match.png", next(iter(app.matches.values())))
                assert not hasattr(next(iter(app.matches.values())), "player_buttons")
            assert client.scheduler.request_count == requests + detail_requests, "Passive UI clients multiplied requests"
            print(f"Live GTK smoke passed: {len(state['matches'])} fixtures, {len(state['tables'])} table groups; {requests} shared requests; passive cards/hover made zero requests; {detail_requests} explicit detail requests")
            app.close_all()
            return False
        phase += 1
    except Exception as error:
        import traceback
        traceback.print_exc()
        failures.append(str(error))
        app.close_all()
        return False
    return True


GLib.timeout_add(900, tick)
try:
    app.run([sys.argv[0]])
finally:
    client.close()
raise SystemExit(1 if failures else 0)
