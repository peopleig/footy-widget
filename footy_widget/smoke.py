"""Exercise actual GTK windows and capture only those windows on X11."""

import subprocess

from gi.repository import GLib


def capture(window, path):
    # GdkX11 exposes the exact native surface; never capture the user's whole screen.
    import gi
    gi.require_version("GdkX11", "4.0")
    from gi.repository import GdkX11
    surface = window.get_surface()
    if not isinstance(surface, GdkX11.X11Surface):
        raise RuntimeError("App-only screenshot capture currently requires X11; omit --capture-dir on Wayland")
    subprocess.run(["import", "-window", str(surface.get_xid()), str(path)], check=True, timeout=10)


def schedule_smoke_test(app, directory, failures):
    if directory:
        directory.mkdir(parents=True, exist_ok=True)

    def screenshot(name, window=None):
        if directory:
            capture(window or app.window, directory / name)

    def initial():
        assert app.client.state["selected"] == "demo:ars-che"
        assert app.window.get_width() > 0
        screenshot("prototype.png")

    def goal():
        app.command("goal")
        assert app.client.state["matches"][0]["home_score"] == 3
        assert app.reaction.get_reveal_child()

    def following():
        app.navigate("Following")
        app.move_rule(1, -1)
        assert app.client.state["selected"] == "demo:bar-atm"


    def drag_start():
        screenshot("following.png")
        view = app.following_view
        canvas = view.canvas
        original_rows = dict(canvas.rows)
        before = app.client.state["priorities"].copy()
        canvas.begin(None, 10, 10, before[1])
        canvas.drag_update(None, 0, -canvas.stride)
        assert canvas.dragging
        assert view.editor.draft != before
        app.command("goal", fixture_id="demo:bar-atm")
        assert app.client.state["priorities"] == before
        assert canvas.dragging
        assert all(canvas.rows[key] is value for key, value in original_rows.items())

    def drag_cancel():
        canvas = app.following_view.canvas
        screenshot("priority-drag.png")
        from gi.repository import Gdk
        assert canvas.key_pressed(None, Gdk.KEY_Escape, 0, 0)
        assert not canvas.dragging
        assert app.following_view.editor.draft == app.client.state["priorities"]

    def drag_drop():
        view = app.following_view
        canvas = view.canvas
        rule = view.editor.committed[1]
        writes = []
        app.client.engine.store.db.set_trace_callback(lambda query: writes.append(query) if query.startswith("INSERT INTO preferences") else None)
        canvas.begin(None, 10, 10, rule)
        canvas.drag_update(None, 0, -canvas.stride)
        canvas.end(None, 0, -canvas.stride)
        app.client.engine.store.db.set_trace_callback(None)
        assert app.client.state["priorities"][0] == rule, (canvas.width,canvas.height,canvas.stride,canvas.dragging,view.editor.committed,view.editor.draft)
        assert len(writes) == 1
        view.move(rule, 1)
        assert app.client.state["priorities"][0] == "club:bar"

    def pin():
        app.command("pin", fixture_id="demo:ars-che")
        assert app.client.state["selected"] == "demo:ars-che"
        app.command("pin", fixture_id=None)
        assert app.client.state["selected"] == "demo:bar-atm"

    def detail():
        app.open_match("demo:ars-che")

    def detail_player():
        window = app.matches["demo:ars-che"]
        assert not window.player_cards
        ident=next(key for key,value in window.detail()['players'].items() if value.get('number')==__import__('footy_widget.demo',fromlist=['PLAYERS']).PLAYERS[3][0])
        window.player_controls[ident][0].emit('clicked')
        assert ident in window.player_cards

    def detail_capture():
        window = app.matches["demo:ars-che"]
        assert window.popover is not None and window.popover.get_mapped()
        screenshot("lineup.png", window)
        if directory and hasattr(window.popover, "get_surface"):
            screenshot("player-popover.png", window.popover)
        window.close()

    def widgets():
        app.navigate("Widgets")
        app.command("add_widget", team="ars")
        assert len(app.client.state["widgets"]) == 4
        app.open_preview(app.client.state["widgets"][-1])
        app.open_preview(app.client.state["widgets"][1])

    def widget_capture():
        assert len(app.previews) == 2
        screenshot("club-card.png", next(iter(app.previews.values())))
        app.command("remove_widget", id=app.client.state["widgets"][-1]["id"])
        assert len(app.previews) == 1
        for window in list(app.previews.values()):
            window.close()

    def tables():
        app.navigate("Tables")
        app.set_league("laliga")
        assert app.active_league == "laliga"

    def clubs():
        engine = app.client.engine
        base = engine.matches[0]
        engine.form_matches = [{**base, 'id':f'demo:past{i}', 'status':'FINISHED', 'kickoff':f'2026-11-{10+i:02d}T12:00:00Z'} for i in range(5)]
        app.command('set_animations',value=True)
        app.navigate('Clubs')
        view=app.clubs_view
        view.picker.set_selected(view.ids.index('ars'))
        assert len([m for m in app.client.state['matches'] if m['id'].startswith('demo:past')])==5
        app.open_match('demo:past4')
        assert 'outside' not in app.matches['demo:past4'].heading.get_text()
        app.matches['demo:past4'].close()

    def clubs_capture():
        screenshot('clubs.png')
        app.client.engine.form_matches=[]

    def dark():
        screenshot("tables.png")
        app.navigate("Today")
        app.toggle_theme()

    def settings_and_layout():
        app.navigate("Settings")
        app.command("set_settings", values={"motion": "reduced", "background": True})
        assert app.settings_view.switches["background"].get_active()
        app.navigate("Widgets")
        first = app.client.state["widgets"][0]
        assert first["size"] == "comfortable"
        app.command("set_edit_mode", value=True)
        grid = app.widgets_view.grid
        assert grid.get_visible()
        assert not grid.get_child_at(round(app.client.state["widgets"][1]["x"]*4), round(app.client.state["widgets"][1]["y"]*3)).get_sensitive()
        screenshot("shared-layout.png")
        grid.get_child_at(3, 2).emit("clicked")
        updated = app.client.state["widgets"][0]
        assert updated["x"] == .75 and updated["y"] == 2/3
        app.command("set_edit_mode", value=False)
        assert not app.widgets_view.layout_box.get_visible()
        app.command("duplicate_widget", id=first["id"])
        assert len(app.client.state["widgets"]) == 4
        app.command("undo_layout")
        assert len(app.client.state["widgets"]) == 3
        app.open_match("demo:ars-che")

    def rich_detail_checks():
        window = app.matches["demo:ars-che"]
        player = next(iter(window.player_controls))
        window.show_player(player, pin=True)
        assert window.popover is not None
        popup = window.popover
        app.command("goal", fixture_id="demo:ars-che")
        assert window.popover is popup
        assert window.pinned
        window.close_popover()
        app.command("replay_scenario", name="red-card")
        assert any(p.get("dismissed") for d in app.client.state["details"].values() for p in d["players"].values())
        app.command("pin", fixture_id="demo:ars-che")
        app.command("replay_scenario", name="missing-grid")
        assert all(side in window.lineup_columns for side in ("home", "away"))
        assert len(window.player_buttons) == sum(len(lineup['starters']) for lineup in window.detail()['lineups'].values() if all('grid' in p for p in lineup['starters']))
        window.close()
        app.navigate("Settings")

    def settings_capture():
        screenshot("settings.png")
        app.command("stop_tracking")
        assert not app.client.state["tracking_enabled"]
        assert app.client.engine.hub.visible is None
        app.command("resume_tracking")
        app.navigate("History")
        app.command("set_settings", values={"spoiler": True})
        assert app.client.state["settings"]["spoiler"]
        app.command("set_settings", values={"spoiler": False, "motion": "system"})
        app.navigate("Today")

    def layout_setup():
        app.navigate('Widgets')
        app.command('set_edit_mode',value=True)

    def layout_capture():
        screenshot('shared-layout.png')
        app.command('set_edit_mode',value=False)
        app.navigate('Today')

    def finish():
        screenshot("dark.png")
        app.toggle_theme()
        app.command("set_animations", value=False)
        app.command("reset")
        app.command("set_playing", value=True)
        assert app.client.timer is not None
        app.command("set_playing", value=False)
        assert app.client.timer is None
        print("GTK smoke checks passed: score, priority, drag/cancel/drop, pinning, formation, card instances, tables, theme, replay timer", flush=True)
        app.close_all()

    steps = iter([initial, goal, following, drag_start, drag_cancel, drag_drop, pin, detail, detail_player, detail_capture, widgets, widget_capture, tables, clubs, clubs_capture, dark, settings_and_layout, rich_detail_checks, settings_capture, layout_setup, layout_capture, finish])

    def next_step():
        if not app.window or app.window.get_width()==0:return GLib.SOURCE_CONTINUE
        if app.page=='Following' and app.following_view and app.following_view.canvas.width==0:return GLib.SOURCE_CONTINUE
        try:
            step = next(steps)
            step()
        except StopIteration:
            return GLib.SOURCE_REMOVE
        except Exception as error:
            import traceback
            traceback.print_exc()
            failures.append(str(error))
            app.close_all()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    GLib.timeout_add(700, next_step)
