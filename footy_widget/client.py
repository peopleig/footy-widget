"""Local and D-Bus clients expose the same snapshot/command interface."""

import json
import uuid

from gi.repository import Gio, GLib

from .domain import Engine
from .service import BUS_NAME, INTERFACE, OBJECT_PATH


class LocalClient:
    def __init__(self, filename, provider="demo"):
        self.engine = Engine(filename, provider=provider)
        self.state = self.engine.snapshot()
        self.listeners = []
        self.timer = None
        self.mode = "local"
        self.scheduler = None
        self.event_timer = None
        if self.engine.real:
            from .network import attach_real
            self.scheduler = attach_real(self.engine, self.accept)
        self.engine.lifecycle_handler = self.lifecycle

    def lifecycle(self):
        if self.scheduler and not self.engine.tracking_enabled:
            self.scheduler.pause_requests()
        self.sync_event_timer()

    def accept(self, state):
        self.sync_event_timer()
        self.state = state
        for listener in self.listeners[:]:
            listener(state)

    def command(self, action, on_done=None, **values):
        try:
            self.state = self.engine.command({"action": action, **values})
        except ValueError as error:
            if on_done:
                on_done(None, error)
                return
            raise
        self.sync_event_timer()
        for listener in self.listeners[:]:
            listener(self.state)
        if self.state["playing"] and self.timer is None:
            self.timer = GLib.timeout_add_seconds(5, self.tick)
        elif not self.state["playing"] and self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None

        if on_done:
            on_done(self.state, None)

    def tick(self):
        self.command("advance")
        if not self.state["selected"]:
            self.timer = None
            self.command("set_playing", value=False)
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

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
        self.accept(self.engine.snapshot())
        return GLib.SOURCE_REMOVE

    def close(self):
        if self.event_timer is not None:
            GLib.source_remove(self.event_timer)
        if self.scheduler:
            self.scheduler.close()
        if self.timer is not None:
            GLib.source_remove(self.timer)
        self.engine.store.close()


class BusClient:
    def __init__(self, connection):
        self.connection = connection
        self.listeners = []
        self.mode = "bus"
        self.error_handler = print
        self.proxy = Gio.DBusProxy.new_sync(connection,
            Gio.DBusProxyFlags.DO_NOT_AUTO_START | Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
            None, BUS_NAME, OBJECT_PATH, INTERFACE, None)
        result = self.proxy.call_sync("GetSnapshot", None, Gio.DBusCallFlags.NONE, 1500, None)
        self.state = json.loads(result.unpack()[0])
        self.signal_id = self.proxy.connect("g-signal", self.on_signal)
        self.owner_id = self.proxy.connect("notify::g-name-owner", self.owner_changed)
        self.reconnecting = False
        self.client_id = uuid.uuid4().hex
        self.register()

    def register(self):
        result = self.proxy.call_sync("Command", GLib.Variant("(s)", (json.dumps({"action": "register_client", "id": self.client_id}),)),
                                      Gio.DBusCallFlags.NONE, 1500, None)
        self.state = json.loads(result.unpack()[0])

    def on_signal(self, proxy, sender, name, parameters):
        if name == "StateChanged":
            self.accept(json.loads(parameters.unpack()[0]))

    def accept(self, state):
        self.state = state
        for listener in self.listeners[:]:
            listener(state)

    def owner_changed(self, *unused):
        if not self.proxy.get_name_owner():
            state = dict(self.state)
            state["freshness"] = {**state.get("freshness", {}), "status": "offline", "stale": True,
                                  "message": "Tracking service disconnected; showing last snapshot"}
            self.accept(state)
            self.error_handler("Tracking service disconnected. Restart it to reconnect.")
        else:
            self.register()
            self.proxy.call("GetSnapshot", None, Gio.DBusCallFlags.NONE, 1500, None, self.snapshot_finished)

    def snapshot_finished(self, proxy, result):
        try:
            self.accept(json.loads(proxy.call_finish(result).unpack()[0]))
        except GLib.Error as error:
            self.error_handler(str(error))

    def command(self, action, on_done=None, **values):
        if action in {"request_detail", "release_detail"}:
            values["consumer_id"] = self.client_id
        def finished(proxy, result):
            try:
                state = json.loads(proxy.call_finish(result).unpack()[0])
            except GLib.Error as error:
                if on_done:
                    on_done(None, error)
                else:
                    self.error_handler(str(error))
            else:
                if on_done:
                    on_done(state, None)
        self.proxy.call("Command", GLib.Variant("(s)", (json.dumps({"action": action, **values}),)),
                        Gio.DBusCallFlags.NONE, 1500, None, finished)

    def close(self):
        if self.proxy.get_name_owner():
            try:
                self.proxy.call_sync("Command", GLib.Variant("(s)", (json.dumps({"action": "unregister_client", "id": self.client_id}),)),
                                     Gio.DBusCallFlags.NONE, 1000, None)
            except GLib.Error:
                pass
        self.proxy.disconnect(self.signal_id)
        self.proxy.disconnect(self.owner_id)
