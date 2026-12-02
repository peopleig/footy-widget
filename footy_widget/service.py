"""Shared, GTK-free D-Bus service. Tracking lifetime is independent of GUI windows."""
import argparse
import json
import signal
import subprocess
import sys
import uuid
from pathlib import Path

from gi.repository import Gio, GLib
from .domain import Engine

BUS_NAME = "io.github.footywidget.Demo"
OBJECT_PATH = "/io/github/footywidget/Demo"
INTERFACE = "io.github.footywidget.Demo1"
XML = f'''<node><interface name="{INTERFACE}">
<method name="GetSnapshot"><arg type="s" direction="out" name="snapshot"/></method>
<method name="Command"><arg type="s" direction="in" name="command"/><arg type="s" direction="out" name="snapshot"/></method>
<signal name="StateChanged"><arg type="s" name="snapshot"/></signal>
</interface></node>'''


class DemoService:
    def __init__(self, filename, provider="demo"):
        self.filename, self.provider = filename, provider
        self.engine = Engine(filename, provider=provider)
        self.loop = GLib.MainLoop()
        self.timer = self.event_timer = self.policy_timer = None
        self.scheduler = None
        self.clients = {}
        self.presenter_owner = None
        self.notification_id = 0
        self.fallback_event = None
        self.closed = False
        self.opening_gui = False
        self.connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        # Export the object before owning the name: activation can deliver a call
        # immediately after RequestName succeeds, even before the main loop starts.
        info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
        self.registration = self.connection.register_object(OBJECT_PATH, info, self.on_method, None, None)
        result = self.connection.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus", "RequestName", GLib.Variant("(su)", (BUS_NAME, 4)),
            GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 1000, None)
        if result.unpack()[0] != 1:
            self.connection.unregister_object(self.registration)
            raise RuntimeError("The Footy Widget shared service is already running")
        self.owner_subscription = self.connection.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
            "/org/freedesktop/DBus", None, Gio.DBusSignalFlags.NONE, self.owner_changed)
        self.notification_subscription = self.connection.signal_subscribe("org.freedesktop.Notifications", "org.freedesktop.Notifications", None,
            "/org/freedesktop/Notifications", None, Gio.DBusSignalFlags.NONE, self.notification_action)
        self.dnd = Gio.Settings.new("org.gnome.desktop.notifications")
        self.dnd_signal = self.dnd.connect("changed::show-banners", self.dnd_changed)
        self.engine.lifecycle_handler = self.lifecycle
        self.lifecycle()
        self.dnd_changed()
        self.context_subscriptions = []
        self.install_context_monitors()
        if self.engine.real:
            from .network import attach_real
            self.scheduler = attach_real(self.engine, self.publish)
            self.lifecycle()

    def on_method(self, connection, sender, path, interface, method, parameters, invocation):
        try:
            if method == "GetSnapshot":
                state = self.engine.snapshot()
            elif method == "Command":
                raw = parameters.unpack()[0]
                if len(raw.encode()) > 16384:
                    raise ValueError("Command is too large")
                payload = json.loads(raw)
                if not isinstance(payload, dict):
                    raise ValueError("Command must be an object")
                action = payload.get("action")
                if action in {"register_client", "unregister_client", "presenter_register", "presenter_context", "presenter_unregister"}:
                    self.client_command(sender, action, payload)
                elif action == "shutdown_service":
                    self.engine.command({"action": "stop_and_quit"})
                    GLib.timeout_add(150, lambda: (self.close(), False)[1])
                elif action in {"open_app", "open_settings", "open_widgets"}:
                    self.engine.open_request = {"id": uuid.uuid4().hex, "fixture_id": None, "page": "Settings" if action == "open_settings" else "Widgets" if action == "open_widgets" else None}
                    if not self.clients and not self.opening_gui:
                        self.launch_gui(None)
                else:
                    self.engine.command(payload)
                    if action == "open" and not self.clients and not self.opening_gui:
                        self.launch_gui(payload.get("fixture_id", self.engine.selected))
                self.engine.revision += 1
                state = self.engine.snapshot()
                self.publish(state)
                self.sync_timer()
            else:
                raise ValueError("Unknown method")
            invocation.return_value(GLib.Variant("(s)", (json.dumps(state),)))
        except (ValueError, TypeError, KeyError) as error:
            invocation.return_dbus_error(f"{INTERFACE}.InvalidCommand", str(error))

    def client_command(self, sender, action, payload):
        if action in {"register_client", "unregister_client"}:
            token = payload.get("id")
            if not isinstance(token, str) or not 0 < len(token) <= 80:
                raise ValueError("Invalid client identity")
            if action == "register_client":
                if sum(len(tokens) for tokens in self.clients.values()) >= 32:
                    raise ValueError("Too many UI clients")
                self.clients.setdefault(sender, set()).add(token)
                self.opening_gui = False
            else:
                self.engine.release_details(token)
                self.clients.get(sender, set()).discard(token)
                if not self.clients.get(sender):
                    self.clients.pop(sender, None)
            self.lifecycle()
            return
        if action == "presenter_register":
            if self.presenter_owner is not None and self.presenter_owner != sender:
                raise ValueError("A desktop presenter already owns reactions")
            self.presenter_owner = sender
            self.engine.presenter = "GNOME Shell"
            self.engine.hub.baseline()
            self.close_notification()
            return
        if self.presenter_owner != sender:
            raise ValueError("Only the registered presenter can publish desktop context")
        if action == "presenter_unregister":
            self.presenter_owner = None
            self.engine.presenter = None
            self.engine.hub.baseline()
            self.engine.edit_mode = False
            return
        values = payload.get("values", {})
        if not isinstance(values, dict) or set(values) - {"locked", "fullscreen", "overview"} or any(type(v) is not bool for v in values.values()):
            raise ValueError("Invalid presenter context")
        monitors = payload.get("monitors", self.engine.monitors)
        if not isinstance(monitors, list) or len(monitors) > 16:
            raise ValueError("Invalid monitor list")
        for monitor in monitors:
            if (not isinstance(monitor, dict) or not isinstance(monitor.get("id"), str) or len(monitor["id"]) > 160
                    or any(type(monitor.get(k)) is not int for k in ("x", "y", "width", "height"))
                    or not 0 < monitor["width"] <= 32768 or not 0 < monitor["height"] <= 32768):
                raise ValueError("Invalid monitor work area")
        if monitors != self.engine.monitors:
            self.engine.monitors = monitors
            from .widgets import repair_layout
            repaired = repair_layout(self.engine.widgets, monitors)
            if repaired != self.engine.widgets:
                self.engine._commit_widgets(repaired)
        self.engine.hub.configure(**values)
        if self.scheduler and "locked" in values:
            self.scheduler.set_context(locked=values["locked"])

    def lifecycle(self):
        effective = self.engine.tracking_enabled and (bool(self.clients) or self.engine.settings["background"])
        self.engine.hub.configure(self.engine.settings, enabled=effective)
        if self.scheduler:
            if not effective:
                self.scheduler.pause_requests()
            self.scheduler.context["inactive"] = not effective
            self.scheduler.context["tracking_paused"] = not effective
            self.scheduler.context["gui_open"] = bool(self.clients)
            self.scheduler.reschedule()
        self.engine.freshness["paused"] = not effective or self.engine.hub.context["locked"] or self.engine.hub.context["suspended"]
        if not effective:
            self.engine.playing = False
            self.close_notification()
        self.sync_timer()
        quiet_timer_needed = self.engine.settings["quiet_enabled"] or self.engine.settings["mute_until"] > self.engine.clock()
        if quiet_timer_needed and self.policy_timer is None:
            self.policy_timer = GLib.timeout_add_seconds(30, self.policy_tick)
        elif not quiet_timer_needed and self.policy_timer is not None:
            GLib.source_remove(self.policy_timer)
            self.policy_timer = None

    def install_context_monitors(self):
        for bus, name, path, interface, member, field in [
            (Gio.BusType.SESSION, "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver", "ActiveChanged", "locked"),
            (Gio.BusType.SYSTEM, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep", "suspended")]:
            try:
                connection = Gio.bus_get_sync(bus, None)
                def changed(conn, sender, object_path, iface, signal_name, parameters, key=field):
                    value = bool(parameters.unpack()[0])
                    self.engine.hub.configure(**{key: value})
                    if self.scheduler:
                        self.scheduler.set_context(**{key: value})
                    self.publish(self.engine.snapshot())
                ident = connection.signal_subscribe(name, interface, member, path, None, Gio.DBusSignalFlags.NONE, changed)
                self.context_subscriptions.append((connection, ident))
                if field == "locked":
                    def initial(conn, result):
                        try:
                            self.engine.hub.configure(locked=bool(conn.call_finish(result).unpack()[0]))
                            self.publish(self.engine.snapshot())
                        except GLib.Error:
                            pass
                    connection.call(name, path, interface, "GetActive", None, None, Gio.DBusCallFlags.NO_AUTO_START, 1000, None, initial)
            except GLib.Error:
                pass

    def dnd_changed(self, *unused):
        self.engine.hub.configure(dnd=not self.dnd.get_boolean("show-banners"))
        self.publish(self.engine.snapshot())

    def policy_tick(self):
        self.engine.hub.tick()
        self.publish(self.engine.snapshot())
        return GLib.SOURCE_CONTINUE

    def owner_changed(self, connection, sender, path, interface, signal_name, params):
        name, previous, current = params.unpack()
        changed = False
        if not current and name in self.clients:
            for token in self.clients.get(name, set()):
                self.engine.release_details(token)
            self.clients.pop(name)
            self.lifecycle()
            changed = True
        if not current and name == self.presenter_owner:
            self.presenter_owner = None
            self.engine.presenter = None
            self.engine.edit_mode = False
            self.engine.hub.baseline()
            changed = True
        if changed:
            self.publish(self.engine.snapshot())

    def launch_gui(self, fixture):
        if fixture is not None and (not isinstance(fixture, str) or len(fixture) > 160):
            raise ValueError("Invalid fixture")
        self.opening_gui = True
        command = [sys.executable, "-m", "footy_widget", "--provider", self.provider, "--state-file", self.filename]
        if fixture is not None:
            command += ["--open-fixture", fixture]
        elif self.engine.open_request and self.engine.open_request.get("page")=="Widgets":
            command += ["--widgets"]
        subprocess.Popen(command,
                         cwd=Path(__file__).resolve().parent.parent, start_new_session=True)

    def publish(self, state):
        if self.closed:
            return
        self.connection.emit_signal(None, OBJECT_PATH, INTERFACE, "StateChanged", GLib.Variant("(s)", (json.dumps(state),)))
        self.sync_event_timer()
        self.sync_fallback()

    def sync_event_timer(self):
        if self.event_timer is not None:
            GLib.source_remove(self.event_timer)
            self.event_timer = None
        if self.engine.hub.due is not None:
            delay = max(10, round((self.engine.hub.due - self.engine.clock()) * 1000))
            self.event_timer = GLib.timeout_add(delay, self.event_tick)

    def event_tick(self):
        self.event_timer = None
        self.engine.hub.tick()
        self.engine.revision += 1
        self.publish(self.engine.snapshot())
        return GLib.SOURCE_REMOVE

    def tick(self):
        state = self.engine.command({"action": "advance"})
        if not any(m["status"] in {"LIVE", "HALFTIME", "EXTRA_TIME", "PENALTIES"} for m in state["matches"]):
            self.engine.playing = False
            self.timer = None
            self.publish(self.engine.snapshot())
            return GLib.SOURCE_REMOVE
        self.publish(state)
        return GLib.SOURCE_CONTINUE

    def sync_timer(self):
        if self.engine.playing and self.timer is None:
            self.timer = GLib.timeout_add_seconds(5, self.tick)
        elif not self.engine.playing and self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None

    def sync_fallback(self):
        event = self.engine.hub.visible
        if self.presenter_owner or not event or not self.engine.settings["fallback"] or not self.engine.hub.policy(event):
            self.close_notification()
            return
        identity = (event["id"], event["revision"])
        if self.fallback_event == identity:
            return
        self.fallback_event = identity
        match = next((m for m in self.engine.matches if m["id"] == event["fixture_id"]), None)
        if not match and not event.get("preview"):
            return
        if match:
            score = event.get("score") or {}
            body = f"{self.engine.teams[match['home']]['name']} {score.get('home', '—')}–{score.get('away', '—')} {self.engine.teams[match['away']]['name']}"
        else:
            body = "Synthetic placement preview"
        body += "\n" + event["text"] + "\nSystem notification fallback · desktop controls placement"
        import html
        body = html.escape(body)
        def sent(connection, result):
            try:
                notification_id = connection.call_finish(result).unpack()[0]
                current = self.engine.hub.visible
                self.notification_id = notification_id
                if self.closed or self.presenter_owner or not current or (current["id"], current["revision"]) != identity or not self.engine.hub.policy(current):
                    self.close_notification()
            except GLib.Error:
                pass  # Keep history if no notification daemon exists; never replay later.
        self.connection.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Notify",
            GLib.Variant("(susssasa{sv}i)", ("Footy Widget · system fallback", self.notification_id, "applications-games-symbolic",
                event.get("title", "Match update"), body, ["open", "Open match"], {"transient": GLib.Variant("b", True)}, 5000)),
            None, Gio.DBusCallFlags.NONE, 1500, None, sent)

    def notification_action(self, connection, sender, path, interface, name, params):
        values = params.unpack()
        if not values or values[0] != self.notification_id:
            return
        event = self.engine.hub.visible
        if name == "ActionInvoked" and values[1] == "open" and event:
            self.engine.command({"action": "open", "fixture_id": event["fixture_id"]})
            if not self.clients:
                self.launch_gui(event["fixture_id"])
        if name == "NotificationClosed" and event:
            self.notification_id = 0
            self.engine.hub.dismiss(event["id"])
        self.publish(self.engine.snapshot())

    def close_notification(self):
        if self.notification_id:
            self.connection.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "CloseNotification",
                GLib.Variant("(u)", (self.notification_id,)), None, Gio.DBusCallFlags.NONE, 1000, None, None)
            self.notification_id = 0

    def close(self):
        self.closed = True
        self.close_notification()
        if self.scheduler:
            self.scheduler.close()
        for timer in (self.timer, self.event_timer, self.policy_timer):
            if timer is not None:
                GLib.source_remove(timer)
        for connection, ident in self.context_subscriptions:
            connection.signal_unsubscribe(ident)
        self.connection.signal_unsubscribe(self.owner_subscription)
        self.connection.signal_unsubscribe(self.notification_subscription)
        self.dnd.disconnect(self.dnd_signal)
        self.connection.unregister_object(self.registration)
        self.engine.store.close()
        self.loop.quit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("demo", "football-data.org"), default="football-data.org")
    parser.add_argument("--login", action="store_true", help="Start the tracker without opening the GUI")
    parser.add_argument("--state-file")
    args = parser.parse_args()
    try:
        from .config import state_path
        service = DemoService(args.state_file or state_path(args.provider), args.provider)
    except (GLib.Error, RuntimeError, ValueError) as error:
        parser.exit(1, f"Cannot start shared service: {error}\n")
    for signum in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, lambda: (service.close(), False)[1])
    print("Footy Widget shared service ready", flush=True)
    service.loop.run()


if __name__ == "__main__":
    main()
