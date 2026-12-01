"""Stable priority rows with a finite-frame layout animation and draft dragging."""

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk

from .domain import panel_text
from .priorities import PriorityEditor


def text(value, css=None):
    label = Gtk.Label(label=value, xalign=0, wrap=True)
    if css:
        for name in css.split():
            label.add_css_class(name)
    return label


class PriorityCanvas(Gtk.Widget):
    __gtype_name__ = "FootyPriorityCanvas"

    def __init__(self, view, scroll):
        super().__init__(hexpand=True)
        self.view, self.scroll = view, scroll
        self.rows, self.controls, self.captions = {}, {}, {}
        self.positions, self.transitions = {}, {}
        self.height = 64
        self.gap = 8
        self.tick_id = None
        self.dragging = False
        self.pressed = None
        self.offset = (0, 0)
        self.marker_y = 0
        self.marker_transition = None
        self.width = 0
        self.set_overflow(Gtk.Overflow.VISIBLE)
        self.placeholder = Gtk.Box(can_target=False)
        self.placeholder.add_css_class("priority-placeholder")
        self.placeholder.set_parent(self)
        self.placeholder.set_visible(False)
        self.marker = Gtk.Box(can_target=False)
        self.marker.add_css_class("priority-insertion")
        self.marker.set_parent(self)
        self.marker.set_visible(False)
        for rule in view.editor.committed:
            row = Gtk.Box(spacing=14)
            row.add_css_class("rule-row")
            handle = Gtk.Button(label="⠿", focusable=True)
            handle.add_css_class("priority-handle")
            handle.set_tooltip_text(f"Drag to move {self.view.client.state['rules'][rule]}. Escape cancels.")
            row.append(handle)
            rank = text("", "rank")
            row.append(rank)
            description = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
            description.set_valign(Gtk.Align.CENTER)
            name = text(self.view.client.state['rules'][rule], "team-name")
            name.set_xalign(.5)
            description.append(name)
            self.captions[rule] = text("", "small muted")

            row.append(description)
            moves = []
            for delta, icon, name in [(-1, "go-up-symbolic", "Move up"), (1, "go-down-symbolic", "Move down")]:
                control = Gtk.Button(icon_name=icon)
                control.add_css_class("secondary")
                control.set_tooltip_text(f"{name}: {self.view.client.state['rules'][rule]}")
                control.connect("clicked", lambda unused, r=rule, d=delta: view.move(r, d))
                row.append(control)
                moves.append(control)
            from .ui import asset_button
            row.append(asset_button("delete.svg", lambda r=rule: view.unfollow(r),
                                    f"Unfollow {self.view.client.state['rules'][rule]}"))
            row.set_parent(self)
            self.rows[rule] = row
            self.controls[rule] = (handle, rank, *moves)
            self.positions[rule] = len(self.positions) * self.stride
            gesture = Gtk.GestureDrag(button=1)
            gesture.connect("drag-begin", self.begin, rule)
            gesture.connect("drag-update", self.drag_update)
            gesture.connect("drag-end", self.end)
            gesture.connect("cancel", lambda *unused: self.cancel())
            handle.add_controller(gesture)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key_pressed)
        self.add_controller(keys)

    @property
    def stride(self):
        return self.height + self.gap

    def motion_enabled(self):
        return (self.view.client.state["animations"] and
                Gtk.Settings.get_default().get_property("gtk-enable-animations"))

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            sizes = [row.measure(orientation, -1) for row in self.rows.values()]
            return max((s[0] for s in sizes), default=0), max((s[1] for s in sizes), default=0), -1, -1
        height = max((row.measure(orientation, for_size)[1] for row in self.rows.values()), default=64)
        self.height = max(64, height)
        size = max(0, len(self.rows) * self.stride - self.gap)
        return size, size, -1, -1

    def do_size_allocate(self, width, height, baseline):
        if self.width and self.width != width and self.dragging:
            self.cancel()
        self.width = width
        for index, rule in enumerate(self.view.editor.draft):
            y = self.positions.get(rule, index * self.stride)
            transform = Gsk.Transform.new().translate(Graphene.Point().init(0, y))
            self.rows[rule].allocate(width, self.height, -1, transform)
        if self.placeholder.get_visible() and self.view.editor.grabbed:
            index = self.view.editor.draft.index(self.view.editor.grabbed)
            self.placeholder.allocate(width, self.height, -1, Gsk.Transform.new().translate(Graphene.Point().init(0, index * self.stride)))
        if self.marker.get_visible():
            transform = Gsk.Transform.new().translate(Graphene.Point().init(2, self.marker_y))
            self.marker.allocate(max(1, width - 4), 3, -1, transform)

    def do_snapshot(self, snapshot):
        grabbed = self.view.editor.grabbed
        if self.placeholder.get_visible():
            self.snapshot_child(self.placeholder, snapshot)
        for rule in self.view.editor.draft:
            if rule != grabbed:
                self.snapshot_child(self.rows[rule], snapshot)
        if self.marker.get_visible():
            self.snapshot_child(self.marker, snapshot)
        if grabbed:
            self.snapshot_child(self.rows[grabbed], snapshot)

    def layout(self, animate=True):
        now = GLib.get_monotonic_time()
        for index, rule in enumerate(self.view.editor.draft):
            if self.dragging and rule == self.view.editor.grabbed:
                continue
            target = index * self.stride
            old = self.positions.get(rule, target)
            if rule in self.transitions and self.transitions[rule][1] == target:
                continue
            if animate and self.motion_enabled() and abs(old - target) > .5:
                self.transitions[rule] = (old, target, now)
            else:
                self.positions[rule] = target
                self.transitions.pop(rule, None)
        self.ensure_tick()
        self.queue_allocate()

    def ensure_tick(self):
        if self.tick_id is None and (self.transitions or self.dragging or self.marker_transition):
            self.tick_id = self.add_tick_callback(self.tick)

    def tick(self, widget, clock):
        now = GLib.get_monotonic_time()
        for rule, (start, target, began) in list(self.transitions.items()):
            t = min(1, (now - began) / 180000)
            self.positions[rule] = start + (target - start) * (1 - (1 - t) ** 3)
            if t == 1:
                self.transitions.pop(rule)
        if self.marker_transition:
            start, target, began = self.marker_transition
            t = min(1, (now - began) / 140000)
            self.marker_y = start + (target - start) * (1 - (1 - t) ** 3)
            if t == 1:
                self.marker_transition = None
        if self.dragging:
            self.autoscroll()
        self.queue_allocate()
        if not self.transitions and not self.dragging and not self.marker_transition:
            self.tick_id = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def begin(self, gesture, x, y, rule):
        if self.view.editor.pending:
            return
        self.pressed = rule
        self.start_point = (x, y)
        self.start_y = self.view.editor.committed.index(rule) * self.stride
        self.start_scroll = self.scroll.get_vadjustment().get_value()
        self.offset = (0, 0)

    def drag_update(self, gesture, dx, dy):
        if self.pressed is None:
            return
        self.offset = (dx, dy)
        if not self.dragging:
            x, y = self.start_point
            handle = self.controls[self.pressed][0]
            if not handle.drag_check_threshold(int(x), int(y), int(x + dx), int(y + dy)):
                return
            if not self.view.editor.begin(self.pressed):
                return
            self.dragging = True
            handle.grab_focus()
            self.placeholder.set_visible(True)
            self.transitions.pop(self.pressed, None)
            self.rows[self.pressed].add_css_class("priority-lifted")
            # Keep hit testing and paint order consistent for the lifted row.
            self.rows[self.pressed].insert_after(self, self.get_last_child())
            self.marker.set_visible(True)
            self.ensure_tick()
        self.retarget()

    def retarget(self):
        rule = self.view.editor.grabbed
        if rule is None:
            return
        delta = self.scroll.get_vadjustment().get_value() - self.start_scroll
        y = self.start_y + self.offset[1] + delta
        self.positions[rule] = max(-12, min(y, self.get_height() - self.height + 12))
        index = max(0, min(len(self.rows) - 1, int((y + self.stride / 2) // self.stride)))
        if self.view.editor.draft.index(rule) != index:
            self.view.editor.move_to(index)
            self.layout()
        target = max(0, index * self.stride - self.gap / 2)
        if self.motion_enabled():
            if not self.marker_transition or self.marker_transition[1] != target:
                self.marker_transition = (self.marker_y, target, GLib.get_monotonic_time())
        else:
            self.marker_y = target
            self.marker_transition = None
        self.queue_allocate()

    def autoscroll(self):
        point = Graphene.Point().init(0, self.positions[self.view.editor.grabbed] + self.height / 2)
        ok, position = self.compute_point(self.scroll, point)
        if not ok:
            return
        direction = -1 if position.y < 45 else 1 if position.y > self.scroll.get_height() - 45 else 0
        adjustment = self.scroll.get_vadjustment()
        clock = self.get_frame_clock()
        current = clock.get_frame_time()
        last = getattr(self, "last_scroll_frame", current)
        self.last_scroll_frame = current
        amount = min(.05, max(0, (current - last) / 1000000)) * 240 * direction
        value = max(adjustment.get_lower(), min(adjustment.get_upper() - adjustment.get_page_size(), adjustment.get_value() + amount))
        if value != adjustment.get_value():
            adjustment.set_value(value)
            self.retarget()

    def end(self, gesture, dx, dy):
        if not self.dragging:
            self.pressed = None
            return
        raw_y = self.start_y + dy + self.scroll.get_vadjustment().get_value() - self.start_scroll
        x = self.start_point[0] + dx
        if x < 0 or x > self.width or raw_y + self.start_point[1] < 0 or raw_y + self.start_point[1] > self.get_height():
            self.cancel()
            return
        rule = self.view.editor.grabbed
        self.finish_drag()
        self.view.commit(rule)

    def finish_drag(self):
        self.dragging = False
        self.pressed = None
        self.last_scroll_frame = 0
        for row in self.rows.values():
            row.remove_css_class("priority-lifted")
        self.marker.set_visible(False)
        self.placeholder.set_visible(False)
        self.marker_transition = None

    def cancel(self):
        self.finish_drag()
        self.view.editor.cancel()
        self.layout()

    def key_pressed(self, controller, keyval, keycode, state):
        if keyval == Gdk.KEY_Escape and self.dragging:
            self.cancel()
            return True
        return False

    def update_labels(self):
        order = self.view.editor.committed
        for rule, (handle, rank, up, down) in self.controls.items():
            index = order.index(rule)
            rank.set_text(f"{index + 1:02}")
            self.captions[rule].set_text("")
            handle.update_property([Gtk.AccessibleProperty.LABEL],
                                   [f"Move {self.view.client.state['rules'][rule]}, position {index + 1} of {len(order)}"])
            self.rows[rule].set_tooltip_text(None)
            handle.set_sensitive(not self.view.editor.pending)
            up.set_sensitive(not self.view.editor.pending and index > 0)
            down.set_sensitive(not self.view.editor.pending and index < len(order) - 1)

    def stop(self):
        self.finish_drag()
        self.transitions.clear()
        if self.tick_id is not None:
            self.remove_tick_callback(self.tick_id)
            self.tick_id = None

    def do_unmap(self):
        self.stop()
        self.view.editor.cancel()
        Gtk.Widget.do_unmap(self)

    def shutdown(self):
        self.stop()
        for child in list(self.rows.values()) + [self.marker, self.placeholder]:
            if child.get_parent() is self:
                child.unparent()
        self.rows.clear()


class PriorityView(Gtk.Box):
    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.app = app
        self.client = app.client
        self.editor = PriorityEditor(self.client.state["priorities"])
        self.last_moved = None
        self.alive = True
        self.preview = text("", "panel-preview panel-score")
        self.append(self.preview)
        self.freshness = text("", "footnote")
        self.append(self.freshness)
        self.explanation = text("", "small muted")
        self.append(self.explanation)
        self.canvas = PriorityCanvas(self, app.scroll)
        self.append(self.canvas)
        feedback = Gtk.Box(spacing=12)
        self.status = text("", "small muted")
        self.status.set_visible(False)
        self.status.set_hexpand(True)
        feedback.append(self.status)
        self.append(feedback)
        self.unpin = Gtk.Button(label="Unpin to resume automatic selection")
        self.unpin.add_css_class("primary")
        self.unpin.connect("clicked", lambda unused: app.command("pin", fixture_id=None))
        self.append(self.unpin)
        self.update(self.client.state)

    def update(self, state):
        if self.editor.synchronize(state["priorities"]):
            self.canvas.finish_drag()
            self.status.set_text("Priorities changed elsewhere; the drag was cancelled.")
        from .ui import data_status
        self.preview.set_text("⚽  " + panel_text(state))
        self.freshness.set_text(data_status(state))
        selected = next((m for m in state["matches"] if m["id"] == state["selected"]), None)
        if state["pinned"]:
            explanation = "Pinned match · automatic priority is paused. Your order is still saved."
        elif selected:
            matches = {f"club:{selected['home']}", f"club:{selected['away']}", f"league:{selected['league']}"}
            rank, rule = next((i, r) for i, r in enumerate(state["priorities"], 1) if r in matches)
            explanation = f"{self.client.state['rules'][rule]} is your highest-priority club playing now."
        else:
            explanation = "None of your clubs is playing. Your order applies at their next kickoff."
        self.explanation.set_text(explanation)
        self.unpin.set_visible(bool(state["pinned"]))
        self.canvas.update_labels()
        if not self.canvas.dragging and not self.editor.pending:
            self.canvas.layout()

    def unfollow(self, rule):
        if not self.editor.pending:
            self.app.command("set_followed", order=[r for r in self.client.state["priorities"] if r != rule])

    def move(self, rule, delta):
        if self.editor.pending or self.editor.grabbed:
            return
        index = self.editor.committed.index(rule)
        target = index + delta
        if 0 <= target < len(self.editor.committed) and self.editor.begin(rule):
            self.editor.move_to(target)
            self.commit(rule)

    def commit(self, rule):
        self.last_moved = rule
        request = self.editor.prepare()
        if request is None:
            self.canvas.layout()
            return
        self.send(request, rule)

    def send(self, request, rule=None):
        self.status.set_visible(False)
        self.canvas.update_labels()
        self.canvas.layout()

        def completed(result, error):
            if not self.alive:
                return
            success = self.editor.finish(self.client.state["priorities"], GLib.get_monotonic_time() / 1000000,
                                         error=error is not None)
            if success:
                message = f"{self.client.state['rules'][rule]} moved to position {self.editor.committed.index(rule) + 1} of {len(self.editor.committed)}."
            else:
                message = str(error) if error else "Priorities changed elsewhere. The latest order is shown."
            self.status.set_text(message if not success else "")
            self.status.set_visible(not success)
            self.status.announce(message, Gtk.AccessibleAnnouncementPriority.MEDIUM)
            self.update(self.client.state)
            previous = None
            for item in self.editor.committed:
                self.canvas.rows[item].insert_after(self.canvas, previous)
                previous = self.canvas.rows[item]
            if rule:
                self.canvas.controls[rule][0].grab_focus()
        self.client.command("set_order", on_done=completed, **request)

    def shutdown(self):
        self.alive = False
        self.canvas.shutdown()
