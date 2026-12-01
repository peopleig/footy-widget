"""Native GTK prototype; all match data is explicitly synthetic."""

import math
from datetime import datetime
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from .domain import ACTIVE, panel_text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def box(vertical=False, spacing=0, css=None):
    widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                     spacing=spacing)
    if css:
        for name in css.split():widget.add_css_class(name)
    return widget


def label(text, css=None, xalign=0, wrap=False):
    widget = Gtk.Label(label=text, xalign=xalign, wrap=wrap)
    if css:
        for name in css.split():
            widget.add_css_class(name)
    return widget


def button(text, callback, css="secondary", icon=None):
    widget = Gtk.Button()
    widget.set_cursor_from_name("pointer")
    if icon:
        content = box(spacing=10)
        content.append(Gtk.Image.new_from_icon_name(icon))
        content.append(label(text))
        widget.set_child(content)
    else:
        widget.set_label(text)
    widget.add_css_class(css)
    widget.connect("clicked", lambda unused: callback())
    return widget


def club_chooser(names):
    chooser = Gtk.DropDown.new_from_strings(names)
    # GTK needs an explicit expression for search to filter StringObjects.
    chooser.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
    chooser.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
    chooser.set_enable_search(True)
    chooser.set_hexpand(True)
    return chooser


def asset_button(name, callback, tooltip):
    widget = Gtk.Button(child=Gtk.Image.new_from_file(str(ROOT / "assets" / name)))
    widget.set_cursor_from_name("pointer")
    widget.get_child().set_pixel_size(20)
    widget.add_css_class("secondary")
    widget.set_tooltip_text(tooltip)
    widget.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    widget.connect("clicked", lambda unused: callback())
    return widget


def spacer():
    return Gtk.Box(hexpand=True)


def clear(widget):
    while widget.get_first_child():
        widget.remove(widget.get_first_child())


def crest(state, team):
    path = state['teams'][team].get('badge_path')
    if path and Path(path).is_file():
        image = Gtk.Image.new_from_file(path)
        image.set_pixel_size(36)
        image.set_tooltip_text(state['teams'][team]['name'])
        return image
    return label(state['teams'][team]["short"], f"crest {state['teams'][team]['colour']}", .5)


def fixture_for(state, team):
    matches = [m for m in state["matches"] if team in (m["home"], m["away"])]
    active = [m for m in matches if m["status"] in ACTIVE]
    upcoming = [m for m in matches if m["status"] == "UPCOMING"]
    if active or upcoming:
        return min(active or upcoming, key=lambda m: m.get("kickoff") or "")
    return max(matches, key=lambda m: m.get("kickoff") or "", default=None)


def local_kickoff(match):
    if not match.get("kickoff"):
        return "Kickoff unavailable"
    return datetime.fromisoformat(match["kickoff"].replace("Z", "+00:00")).astimezone().strftime("%a %d %b · %H:%M")


def match_phase(match):
    phase = match["status"].replace("_", " ")
    return f"{phase} · {match['minute']}′" if match.get("minute") is not None else phase


def score_text(match):
    return " – ".join(str(match[f"{s}_score"]) if match[f"{s}_score"] is not None else "—" for s in ("home", "away"))


def data_status(state):
    if state.get("demo", True):
        return "DEMO · fictional match data"
    info = state.get("freshness", {})
    flags = []
    if info.get("updated_at"):
        flags.append("Fetched " + datetime.fromtimestamp(info["updated_at"]).astimezone().strftime("%d %b %H:%M"))
    else:
        flags.append("Not fetched yet")
    if info.get("stale"):
        flags.append("STALE")
    if info.get("paused"):
        flags.append("POLLING PAUSED")
    if info.get("status") in {"offline", "unavailable", "error"}:
        flags.append(info["status"].upper())
    return " · ".join(flags)


def ball(context, x, y, radius):
    context.set_source_rgb(1, .98, .89)
    context.arc(x, y, radius, 0, math.tau)
    context.fill_preserve()
    context.set_source_rgb(.14, .25, .19)
    context.set_line_width(max(1.5, radius * .08))
    context.stroke()
    for index in range(5):
        angle = index * math.tau / 5 - math.pi / 2
        px, py = x + math.cos(angle) * radius * .38, y + math.sin(angle) * radius * .38
        (context.move_to if index == 0 else context.line_to)(px, py)
    context.close_path()
    context.fill()
    for index in range(5):
        angle = index * math.tau / 5 - math.pi / 2
        context.move_to(x + math.cos(angle) * radius * .44, y + math.sin(angle) * radius * .44)
        context.line_to(x + math.cos(angle) * radius * .91, y + math.sin(angle) * radius * .91)
        context.stroke()


class MatchdayArt(Gtk.DrawingArea):
    """A tiny original flat illustration, rendered once unless resized."""
    def __init__(self):
        super().__init__(content_width=150, content_height=108)
        self.set_draw_func(self.draw)
        self.set_tooltip_text("A football and a corner flag")

    def draw(self, area, ctx, width, height):
        ctx.save()
        ctx.scale(width / 150, height / 108)
        ctx.set_source_rgb(.36, .52, .31)
        ctx.move_to(8, 91)
        ctx.line_to(142, 91)
        ctx.set_line_width(3)
        ctx.stroke()
        ctx.set_source_rgb(.15, .27, .20)
        ctx.move_to(115, 90)
        ctx.line_to(115, 12)
        ctx.set_line_width(3)
        ctx.stroke()
        ctx.set_source_rgb(.83, .35, .29)
        ctx.move_to(117, 13)
        ctx.line_to(144, 23)
        ctx.line_to(117, 35)
        ctx.close_path()
        ctx.fill()
        ball(ctx, 62, 58, 30)
        for x, y in [(21, 24), (93, 10), (100, 63)]:
            ctx.set_source_rgb(.96, .63, .39)
            ctx.rectangle(x, y, 5, 8)
            ctx.fill()
        ctx.restore()


class Reaction(Gtk.Revealer):
    def __init__(self):
        super().__init__(halign=Gtk.Align.END, valign=Gtk.Align.START)
        self.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.set_transition_duration(180)
        content = box(spacing=9, css="reaction")
        self.art = Gtk.DrawingArea(content_width=65, content_height=38)
        self.art.set_draw_func(self.draw)
        content.append(self.art)
        self.text = label("")
        content.append(self.text)
        self.set_child(content)
        self.started = 0
        self.tick_id = None
        self.hide_id = None
        self.kind = "goal"

    def show_event(self, event, animate=True):
        self.cleanup()
        self.animate = animate
        self.set_transition_duration(220 if animate else 0)
        self.kind = event["kind"]
        self.text.set_text(f"{event['text']}  {event['minute']}′")
        self.started = GLib.get_monotonic_time()
        self.set_reveal_child(True)
        if animate:
            self.tick_id = self.art.add_tick_callback(self.tick)
        self.art.queue_draw()
        self.hide_id = GLib.timeout_add(4000, self.hide)

    def tick(self, widget, clock):
        if GLib.get_monotonic_time() - self.started >= 1300000:
            self.tick_id = None
            return GLib.SOURCE_REMOVE
        widget.queue_draw()
        return GLib.SOURCE_CONTINUE

    def draw(self, area, ctx, width, height):
        progress = min(1, max(0, (GLib.get_monotonic_time() - self.started) / 1300000)) if getattr(self, "animate", True) else 1
        if self.kind == "goal":
            ball(ctx, 15 + 36 * progress, 20 - abs(math.sin(progress * math.pi * 3)) * 8, 11)
        else:
            ctx.set_source_rgb(*((.95, .46, .42) if self.kind in {"red", "second_yellow"} else (.96, .70, .12)))
            ctx.rectangle(24, 6 + math.sin(progress * math.pi) * -4, 18, 27)
            ctx.fill_preserve()
            ctx.set_source_rgb(.2, .3, .2)
            ctx.set_line_width(2)
            ctx.stroke()

    def hide(self):
        self.hide_id = None
        self.set_reveal_child(False)
        return GLib.SOURCE_REMOVE

    def cleanup(self):
        if self.tick_id is not None:
            self.art.remove_tick_callback(self.tick_id)
            self.tick_id = None
        if self.hide_id is not None:
            GLib.source_remove(self.hide_id)
            self.hide_id = None


def club_card(state, team, on_open, on_preview=None):
    from .presentation import standing_lines, card_fixture
    content = box(True, 10, 'club-card reference-card')
    heading=box(spacing=12)
    badge=crest(state,team)
    if isinstance(badge,Gtk.Image):badge.set_pixel_size(48)
    heading.append(badge)
    heading.append(label(state['teams'][team]['name'].upper(),'reference-title'))
    content.append(heading)
    match=fixture_for(state,team)
    fixture=box(spacing=10)
    if match:
        from gi.repository import Gio
        home=match['home']==team
        path=ROOT/'assets/symbolic'/('home_stadium-symbolic.svg' if home else 'away-symbolic.svg')
        icon=Gtk.Image.new_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(str(path))))
        icon.set_pixel_size(20)
        icon.set_tooltip_text('Home match' if home else 'Away match')
        fixture.append(icon)
    fixture.append(label(card_fixture(state,team,match),'reference-fixture'))
    content.append(fixture)
    if state.get('settings',{}).get('spoiler'):
        content.append(label('Scores hidden','reference-meta'))
    else:
        content.append(label('\n'.join(standing_lines(state,team)),'reference-meta'))
        content.append(label('Form · '+state['teams'][team].get('form','—'),'reference-meta'))
    action=Gtk.GestureClick(button=1)
    action.connect('released',lambda *unused:on_preview() if on_preview else on_open(match['id']) if match else None)
    content.add_controller(action)
    if on_preview or match:
        content.set_cursor_from_name('pointer')
        content.set_focusable(True)
        keys=Gtk.EventControllerKey()
        def activate(controller,key,*unused):
            if key in (Gdk.KEY_Return,Gdk.KEY_KP_Enter,Gdk.KEY_space):
                on_preview() if on_preview else on_open(match['id'])
                return True
            return False
        keys.connect('key-pressed',activate);content.add_controller(keys)
    return content


class CardWindow(Adw.Window):
    def __init__(self, app, instance, state):
        super().__init__(application=app, title=f"{state['teams'][instance['team']]['name']} · Card preview",
                         default_width=330, default_height=290, resizable=False)
        self.instance = instance
        self.app = app
        self.add_css_class("footy")
        self.root = box(True)
        header = Adw.HeaderBar()
        header.set_title_widget(label("CARD PREVIEW", "eyebrow"))
        self.root.append(header)
        self.card_holder = box(True)
        import hashlib
        self.card_css = 'card-' + hashlib.sha256(instance['id'].encode()).hexdigest()[:12]
        self.card_holder.add_css_class(self.card_css)
        self.colors = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.colors, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.connect('close-request', lambda unused: (Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), self.colors), False)[1])
        self.card_holder.set_margin_start(12)
        self.card_holder.set_margin_end(12)
        self.card_holder.set_margin_bottom(12)
        self.root.append(self.card_holder)
        self.set_content(self.root)
        self.update(state)

    def update(self, state):
        self.instance = next((w for w in state["widgets"] if w["id"] == self.instance["id"]), self.instance)
        bg, border = self.instance['color'], self.instance['border_color']
        channels = [int(bg[i:i+2],16)/255 for i in (1,3,5)]
        luminance = sum(weight * (c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4) for c,weight in zip(channels,(.2126,.7152,.0722)))
        ink = self.instance.get('text_color') or ('#ffffff' if self.instance.get('background_image') else '#101010' if luminance > .179 else '#ffffff')
        scope = '.footy .' + self.card_css
        css = scope + ' .club-card { background: '+bg+'; color: '+ink+'; border: 1px solid '+border+'; }'
        css += ', '.join(scope+' .'+name for name in ('team-name','small','form','footnote','mini-score'))+' { color: '+ink+'; }'
        if self.instance.get('background_image'):
            from .media import image_mode
            uri=Path(self.instance['background_image']).as_uri()
            size='100% 100%' if image_mode(self.instance)=='stretch' else 'cover'
            css+=scope+' .club-card { background-image: url("'+uri+'"); background-size: '+size+'; background-position: center; background-repeat: no-repeat; }'
            if not self.instance.get('text_color'):css+=scope+' label { text-shadow: 0 1px 2px #000000; }'
        self.colors.load_from_data(css.encode())
        self.set_default_size(330, 310)
        self.toggle_dark()
        clear(self.card_holder)
        self.card_holder.append(club_card(state, self.instance["team"], self.app.open_match))

    def toggle_dark(self):
        (self.add_css_class if Adw.StyleManager.get_default().get_dark() else self.remove_css_class)("dark")


class FootyApplication(Adw.Application):
    def __init__(self, client):
        from gi.repository import Gio
        super().__init__(application_id="io.github.footywidget.App", flags=Gio.ApplicationFlags.NON_UNIQUE if client.mode == "local" else Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.client = client
        for name, callback in (("quit", self.stop_and_quit), ("close", self.close_all), ("settings", lambda: (self.activate(), self.navigate("Settings")))):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda action, parameter, handler=callback: handler())
            self.add_action(action)
        self.set_accels_for_action("app.settings", ["<Primary>comma"])
        self.set_accels_for_action("app.quit", ["<Primary>q"])
        self.set_accels_for_action("app.close", ["<Primary>w"])
        self.window = None
        self.page = "Today"
        self.previews = {}
        self.matches = {}
        self.seen_events = {e["id"] for e in client.state["events"]}
        self.open_request_id = (client.state.get("open_request") or {}).get("id")
        self.active_league = "pl"
        self.following_view = None
        self.scroll_positions = {}
        self.quit_request_id = client.state.get("quit_request")
        self.initial_fixture = None
        self.ready_file = None
        self.client.listeners.append(self.on_state)
        if hasattr(self.client, "error_handler"):
            self.client.error_handler = self.show_message

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        provider = Gtk.CssProvider()
        provider.load_from_path(str(ROOT / "data/style.css"))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        from .desktop import APP_ID, load_builder
        builder = load_builder("app-window.ui")
        self.window = builder.get_object("window")
        self.window.set_application(self)
        Gtk.Window.set_default_icon_name(APP_ID)
        if (ROOT / "data/footy-widget.gresource").exists():
            Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_resource_path("/io/github/footywidget/icons")
        self.window.connect("close-request", self.close_all)
        self.mode_badge = builder.get_object("mode_badge")
        self.mode_badge.set_text("OFFLINE DEMO" if self.client.state.get("demo", True) else "FOOTBALL DATA")
        builder.get_object("theme_button").connect("clicked", lambda unused: self.toggle_theme())
        self.scroll = builder.get_object("scroll")
        self.content = builder.get_object("content")
        self.toast = builder.get_object("toast")
        self.reaction = Reaction()
        builder.get_object("overlay").add_overlay(self.reaction)
        self.nav_buttons = {}
        nav = builder.get_object("navigation")
        for title, icon in [("Today", "go-home-symbolic"), ("Tables", "view-list-symbolic"),
                            ("Following", "starred-symbolic"), ("Clubs", "avatar-default-symbolic"), ("Widgets", "view-grid-symbolic"),
                            ("Settings", "emblem-system-symbolic"), ("History", "document-open-recent-symbolic")]:
            item = button(title, lambda name=title: self.navigate(name), "nav-button", icon)
            self.nav_buttons[title] = item
            nav.append(item)
        Adw.StyleManager.get_default().connect("notify::dark", lambda *args: self.refresh())
        Adw.StyleManager.get_default().connect("notify::high-contrast", lambda *args: self.refresh())
        self.refresh()
        self.window.present()
        if self.ready_file:
            def ready():
                if not self.window.get_mapped():
                    return True
                import json, os
                status = dict(line.split(":",1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
                self.ready_file.parent.mkdir(parents=True, exist_ok=True)
                self.ready_file.write_text(json.dumps({"pid": os.getpid(), "window_mapped": True, "rss_kib": int(status["VmRSS"].split()[0])}))
                return False
            GLib.timeout_add(250, ready)
        if self.initial_fixture:
            self.open_match(self.initial_fixture)
            self.initial_fixture = None

    def toggle_theme(self):
        style = Adw.StyleManager.get_default()
        style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT if style.get_dark() else Adw.ColorScheme.FORCE_DARK)

    def command(self, action, **values):
        try:
            self.client.command(action, **values)
        except ValueError as error:
            self.show_message(str(error))

    def show_message(self, text):
        if self.window:
            self.toast.add_toast(Adw.Toast.new(text))

    def navigate(self, page):
        self.scroll_positions[self.page] = self.scroll.get_vadjustment().get_value()
        self.page = page
        self.refresh()
        target = self.scroll_positions.get(page, 0)
        GLib.idle_add(lambda: (self.scroll.get_vadjustment().set_value(target), False)[1])

    def on_state(self, state):
        if not self.window:
            return
        if state.get("quit_request") and state["quit_request"] != self.quit_request_id:
            self.quit_request_id = state["quit_request"]
            self.close_all()
            return
        fresh = [event for event in state["events"] if event["id"] not in self.seen_events]
        self.seen_events = {event["id"] for event in state["events"]}
        self.refresh()
        settings = Gtk.Settings.get_default()
        if self.client.mode == "local" and not self.client.engine.hub.policy():
            self.reaction.cleanup()
            self.reaction.set_reveal_child(False)
        if self.client.mode == "local" and fresh and self.client.engine.hub.policy():
            selected_events = [event for event in fresh if event["fixture_id"] == state["selected"]]
            if selected_events:
                self.reaction.show_event(selected_events[-1], animate=state["animations"] and state["settings"]["motion"] == "system" and settings.get_property("gtk-enable-animations"))
        request = state.get("open_request")
        if request and request["id"] != self.open_request_id:
            self.open_request_id = request["id"]
            self.window.present()
            if request.get("page"):
                self.navigate(request["page"])
            self.open_match(request["fixture_id"])

    def refresh(self):
        if not self.window:
            return
        state = self.client.state
        (self.window.add_css_class if Adw.StyleManager.get_default().get_dark() else self.window.remove_css_class)("dark")
        (self.window.add_css_class if Adw.StyleManager.get_default().get_high_contrast() else self.window.remove_css_class)("high-contrast")
        for title, widget in self.nav_buttons.items():
            (widget.add_css_class if title == self.page else widget.remove_css_class)("active")
        if (self.following_view is not None
                and set(self.following_view.editor.committed) != set(state["priorities"])):
            self.following_view.shutdown()
            self.following_view = None
        if state.get("settings", {}).get("spoiler") and self.page != "Settings":
            if self.following_view:
                self.following_view.shutdown()
                self.following_view = None
            self.widgets_view = None
            clear(self.content)
            self.heading("Scores tucked away.", "Spoiler mode is enabled across the app and desktop.")
            self.content.append(button("Open settings", lambda: self.navigate("Settings")))
        elif self.page == "Following" and self.following_view is not None:
            self.following_view.update(state)
        elif self.page == "Settings" and getattr(self, "settings_view", None) is not None:
            self.settings_view.update(state)
        elif self.page == "Widgets" and getattr(self, "widgets_view", None) is not None:
            self.widgets_view.update(state)
        elif self.page == "Clubs" and getattr(self, "clubs_view", None) is not None:
            self.clubs_view.update(state)
        elif self.page == "Tables" and getattr(self, "table_view", None) is not None:
            self.table_view.update(state)
        else:
            self.settings_view = None
            self.widgets_view = None
            self.table_view = None
            self.clubs_view = None
            if self.following_view is not None:
                self.following_view.shutdown()
                self.following_view = None
            clear(self.content)
            getattr(self, f"build_{self.page.lower()}")(state)
        self.window.set_title("Footy Widget · " + ("Offline demo" if state.get("demo", True) else "Football data"))
        active_instances = {w["id"] for w in state["widgets"]}
        for key, preview in list(self.previews.items()):
            if key not in active_instances:
                preview.close()
            else:
                preview.update(state)
        for match in list(self.matches.values()):
            match.update(state)

    def heading(self, title, subtitle):
        content = box(True, 5)
        content.append(label(title, "page-title"))
        if subtitle:
            content.append(label(subtitle, "subtitle", wrap=True))
        self.content.append(content)

    def build_today(self, state):
        self.heading("Matchday, at a glance.", "Your clubs, your order. A quiet little corner for the beautiful game.")
        self.content.append(label(data_status(state), "footnote", wrap=True))
        if not state.get("demo", True):
            actions = box(spacing=12)
            actions.append(button("Refresh data", lambda: self.command("refresh")))
            quota = state.get("freshness", {}).get("quota", {})
            if quota:
                actions.append(label(f"Request allowance: {quota.get('remaining', '—')}/10 · {state['freshness'].get('session_requests', 0)} used this session", "small muted", wrap=True))
            self.content.append(actions)
        panel = box(spacing=16, css="panel-preview")
        panel.append(label("TOP BAR PREVIEW", "eyebrow"))
        panel.append(spacer())
        panel.append(label(panel_text(state), "panel-score"))
        self.content.append(panel)
        match = next((m for m in state["matches"] if m["id"] == state["selected"]), None)
        if match:
            self.content.append(self.hero(state, match))
        else:
            self.content.append(label("None of your clubs is playing.", "empty"))
        section = box(spacing=12)
        section.append(label("Your desktop lineup", "section-title"))
        section.append(spacer())
        section.append(button("Manage widgets  →", lambda: self.navigate("Widgets")))
        self.content.append(section)
        cards = box(spacing=12)
        cards.set_homogeneous(True)
        for instance in state["widgets"][:3]:
            cards.append(club_card(state, instance["team"], self.open_match,
                                   lambda w=instance: self.open_preview(w)))
        if not state["widgets"]:
            cards.append(label("Add a club card from Widgets.", "empty"))
        self.content.append(cards)
        if state.get("demo", True):
            self.content.append(self.replay_controls(state))

    def hero(self, state, match):
        hero = box(True, 14, "hero")
        top = box(spacing=10)
        top.append(label(match_phase(match), "badge live-badge"))
        top.append(label(state['leagues'][match["league"]].upper(), "eyebrow"))
        top.append(spacer())
        hero.append(top)
        body = Gtk.Grid(column_homogeneous=True, column_spacing=20)
        for col, side in ((0,"home"), (2,"away")):
            team = box(True, 6)
            badge = crest(state, match[side])
            badge.set_halign(Gtk.Align.CENTER)
            team.append(badge)
            team.append(label(state['teams'][match[side]]["name"], "team-name", .5))
            team.set_valign(Gtk.Align.CENTER)
            body.attach(team,col,0,1,1)
            if side == "home":
                middle = box(True, 1)
                middle.set_hexpand(True)
                middle.set_valign(Gtk.Align.CENTER)
                middle.append(label(score_text(match), "score", .5))
                body.attach(middle,1,0,1,1)
        hero.append(body)
        bottom = box(spacing=10)
        bottom.append(button("Lineup & match details  ↗", lambda: self.open_match(match["id"]), "primary"))
        bottom.append(button("Unpin" if state["pinned"] else "Pin match", lambda: self.command("pin", fixture_id=None if state["pinned"] else match["id"])))
        bottom.append(spacer())
        hero.append(bottom)
        return hero

    def replay_controls(self, state):
        content = box(True, 10, "replay")
        title = box(spacing=8)
        title.append(label("REPLAY PLAYGROUND", "eyebrow"))
        title.append(spacer())
        title.append(label("Try an event. Watch the shared score change.", "small muted"))
        content.append(title)
        actions = box(spacing=8)
        for text, action in [("⚽  Home goal", "goal"), ("▰  Yellow card", "card"), ("Advance 1′", "advance")]:
            item = button(text, lambda a=action: self.command(a))
            item.set_sensitive(bool(state["selected"]))
            actions.append(item)
        actions.append(button("Pause" if state["playing"] else "Play ×12", lambda: self.command("set_playing", value=not state["playing"])))
        actions.append(spacer())
        actions.append(button("Reset", lambda: self.command("reset")))
        content.append(actions)
        return content

    def build_tables(self, state):
        from .table_view import TableView
        self.heading("The bigger picture.", "Provider standings · groups and seasons stay distinct.")
        self.table_view = TableView(self)
        self.content.append(self.table_view)

    def set_league(self, league):
        self.active_league = league
        self.refresh()

    def build_following(self, state):
        from .priority_view import PriorityView
        self.heading("First in your heart. First up top.", "")
        catalog = sorted((key for key in state["rules"] if key.startswith("club:")), key=lambda key: state["rules"][key])
        choices = club_chooser([state["rules"][key] for key in catalog])
        row = box(spacing=12)
        row.append(choices)
        def follow():
            index = choices.get_selected()
            if index >= len(catalog):
                return
            rule = catalog[index]
            order = list(self.client.state["priorities"])
            if rule not in order:
                self.command("set_followed", order=order + [rule])
        row.append(button("Follow", follow, "primary"))
        self.content.append(row)
        self.following_view = PriorityView(self)
        self.content.append(self.following_view)

    def move_rule(self, index, delta):
        if self.following_view is not None:
            self.following_view.move(self.client.state["priorities"][index], delta)

    def build_clubs(self, state):
        from .club_view import ClubView
        self.heading("Your clubs.", "Recent results, the next match, and transfer records.")
        self.clubs_view = ClubView(self)
        self.content.append(self.clubs_view)

    def build_widgets(self, state):
        from .widget_view import WidgetsView
        self.heading("A club. A place on your desk.", "")
        self.widgets_view = WidgetsView(self)
        self.content.append(self.widgets_view)

    def build_settings(self, state):
        from .settings_view import SettingsView
        self.heading("Your matchday, your rules.", "Background tracking and desktop reactions are separate from having a window open.")
        self.settings_view = SettingsView(self)
        self.content.append(self.settings_view)

    def build_history(self, state):
        self.heading("Match receipts.", "Recent observations and corrections. Dismissing a popup keeps its information here.")
        events = state.get("history", [])
        if not events:
            self.content.append(label("No new observations yet. Startup establishes a baseline without replaying old events.", "help-box small", wrap=True))
        for event in reversed(events):
            if state["settings"]["spoiler"]:
                self.content.append(label("Match update hidden · spoiler mode", "small muted"))
                continue
            qualifier = "Synthetic" if state.get("demo", True) else "Fetched " + datetime.fromtimestamp(event["observed_at"]).astimezone().strftime("%d %b %H:%M")
            self.content.append(label(event["text"] + " · " + qualifier, "club-card", wrap=True))

    def stop_and_quit(self):
        self.client.command("stop_and_quit", on_done=lambda state, error: self.show_message(str(error)) if error else self.close_all())

    def open_preview(self, instance):
        if instance["id"] in self.previews:
            self.previews[instance["id"]].present()
            return
        window = CardWindow(self, instance, self.client.state)
        self.previews[instance["id"]] = window
        window.connect("close-request", lambda unused: (self.previews.pop(instance["id"], None), False)[1])
        window.present()

    def open_all_previews(self):
        for instance in self.client.state["widgets"]:
            self.open_preview(instance)

    def open_match(self, fixture_id):
        match = next((m for m in self.client.state["matches"] if m["id"] == fixture_id), None)
        if not match:
            return
        if match["status"] == "UPCOMING" and self.client.state.get("demo", True):
            self.show_message(f"Upcoming fixture · {local_kickoff(match)}. Lineup not published yet.")
            return
        if fixture_id not in self.matches:
            from .match_view import MatchWindow
            self.command("request_detail", fixture_id=fixture_id)
            window = MatchWindow(self, fixture_id)
            self.matches[fixture_id] = window
            window.connect("close-request", lambda unused: (self.matches.pop(fixture_id, None), False)[1])
        self.matches[fixture_id].present()

    def close_all(self, *unused):
        if self.window is None:
            self.quit()
            return False
        if self.following_view is not None:
            self.following_view.shutdown()
            self.following_view = None
        self.reaction.cleanup()
        for window in list(self.previews.values()) + list(self.matches.values()):
            window.close()
        self.quit()
        return False
