#!/usr/bin/python3
"""Isolated GNOME 46 acceptance checks. Never replace or reconfigure the host Shell."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("wayland", "x11"), default="wayland")
    parser.add_argument("--gtk-check", action="store_true")
    parser.add_argument("--gtk-script", type=Path)
    parser.add_argument("--inner", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.inner:
        directory = ROOT / ".runtime" / f"shell-{args.backend}"
        directory.mkdir(parents=True, exist_ok=True)
        runtime = directory / "runtime"
        runtime.mkdir(parents=True, exist_ok=True)
        runtime.chmod(0o700)
        (runtime / "gnome-shell-disable-extensions").unlink(missing_ok=True)
        env = dict(os.environ, XDG_RUNTIME_DIR=str(runtime), XDG_DATA_HOME=str(directory / "data"), XDG_CONFIG_HOME=str(directory / "config"),
                   GSETTINGS_BACKEND="keyfile", GNOME_SHELL_SESSION_MODE="user", XDG_CURRENT_DESKTOP="GNOME",
                   GTK_A11Y="none", NO_AT_BRIDGE="1", GTK_USE_PORTAL="0", GIO_USE_VFS="local")
        with (directory / "dbus.log").open("w") as errors:
            return subprocess.call(["dbus-run-session", "--", "/usr/bin/python3", __file__, "--inner", "--backend", args.backend] + (["--gtk-check"] if args.gtk_check else []) + (["--gtk-script", str(args.gtk_script)] if args.gtk_script else []), env=env, cwd=ROOT, stderr=errors)
    from gi.repository import Gio, GLib
    directory = ROOT / ".runtime" / f"shell-{args.backend}"
    extensions = Path(os.environ["XDG_DATA_HOME"]) / "gnome-shell/extensions"
    extension = extensions / "footy-widget@local"
    if extension.exists():
        shutil.rmtree(extension)
    shutil.copytree(ROOT / "extension", extension)
    audit = extensions / "footy-audit@local"
    audit.mkdir(parents=True, exist_ok=True)
    (audit / "metadata.json").write_text(json.dumps({"uuid": "footy-audit@local", "name": "Isolated acceptance audit", "description": "Temporary test driver in an isolated desktop", "shell-version": ["46"]}))
    (audit / "extension.js").write_text('''import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
export default class Audit extends Extension {
 enable() { this.previous = global.context.unsafe_mode; global.context.unsafe_mode = true;
 globalThis.footyAudit = { ext: () => Main.extensionManager.lookup('footy-widget@local')?.stateObj,
 ready: () => !Main.layoutManager._startingUp, overview: value => value ? Main.overview.show() : Main.overview.hide(),
 pointer: Clutter.get_default_backend().get_default_seat().create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE),
 keyboard: Clutter.get_default_backend().get_default_seat().create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE),
 click: (x,y) => { const p=globalThis.footyAudit.pointer; p.notify_absolute_motion(GLib.get_monotonic_time(),x,y); p.notify_button(GLib.get_monotonic_time(),1,Clutter.ButtonState.PRESSED); p.notify_button(GLib.get_monotonic_time(),1,Clutter.ButtonState.RELEASED); },
 type: () => { const k=globalThis.footyAudit.keyboard; k.notify_keyval(GLib.get_monotonic_time(),Clutter.KEY_a,Clutter.KeyState.PRESSED); k.notify_keyval(GLib.get_monotonic_time(),Clutter.KEY_a,Clutter.KeyState.RELEASED); } };
 }
 disable() { delete globalThis.footyAudit; global.context.unsafe_mode=this.previous; }
}''')
    subprocess.run(["gsettings", "set", "org.gnome.shell", "enabled-extensions", "['footy-audit@local', 'footy-widget@local']"], check=True)
    subprocess.run(["gsettings", "set", "org.gnome.shell", "disable-user-extensions", "false"], check=True)
    subprocess.run(["gsettings", "set", "org.gnome.shell", "disabled-extensions", "[]"], check=True)
    service_dir = Path(os.environ["XDG_DATA_HOME"]) / "dbus-1/services"
    service_dir.mkdir(parents=True, exist_ok=True)
    # Do not start host keyrings/portals for an isolated synthetic desktop test.
    for name in ("org.freedesktop.secrets", "org.freedesktop.portal.Desktop"):
        (service_dir / (name + ".service")).write_text(f"[D-BUS Service]\nName={name}\nExec=/bin/false\n")
    connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    processes = []
    log = (directory / "session.log").open("w")
    report = {"backend": args.backend, "gnome": "46.0 / mutter 46.2", "checks": []}

    def wait(predicate, timeout=15):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            try:
                value = predicate()
                if value:
                    return value
            except Exception as error:
                last = error
            time.sleep(.1)
        raise AssertionError(f"Timed out waiting for Shell: {last}")

    def call(dest, path, interface, method, params=None, timeout=3000):
        return connection.call_sync(dest, path, interface, method, params, None, Gio.DBusCallFlags.NONE, timeout, None).unpack()

    def evaluate(expression):
        success, value = call("org.gnome.Shell", "/org/gnome/Shell", "org.gnome.Shell", "Eval", GLib.Variant("(s)", ("JSON.stringify(" + expression + ")",)))
        if not success:
            raise RuntimeError(value)
        decoded = json.loads(value) if value else None
        return json.loads(decoded) if isinstance(decoded, str) else decoded

    def command(action, **values):
        data = call("io.github.footywidget.Demo", "/io/github/footywidget/Demo", "io.github.footywidget.Demo1", "Command",
                    GLib.Variant("(s)", (json.dumps({"action": action, **values}),)))[0]
        result = json.loads(data)
        if action == "goal":
            print("Event admitted · pending", result["presentation"]["pending_count"], flush=True)
        return result

    def state():
        return json.loads(call("io.github.footywidget.Demo", "/io/github/footywidget/Demo", "io.github.footywidget.Demo1", "GetSnapshot")[0])

    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        report["checks"].append(name)
        print("PASS", name, flush=True)

    def snapshot():
        return evaluate("(() => {const e=footyAudit.ext(); return {registered:e.registered, cards:e.cards.items.size, monitors:e.monitors, popup:!!e.presenter.actor, animating:e.presenter.animating, opens:e.presenter.openCount, focus:global.display.focus_window?.get_title(), workspace:global.workspace_manager.get_active_workspace_index(), sources:e.sources.size};})()")

    try:
        display = f"footy-{os.getpid()}"
        child_env = dict(os.environ)
        if args.backend == "x11":
            number = next(i for i in range(90, 120) if not Path(f"/tmp/.X11-unix/X{i}").exists())
            xephyr = subprocess.Popen(["Xephyr", f":{number}", "-screen", "1280x800", "-ac", "-noreset"], stdout=log, stderr=log)
            processes.append(xephyr)
            child_env["DISPLAY"] = f":{number}"
            child_env.pop("WAYLAND_DISPLAY", None)
            wait(lambda: subprocess.run(["xdpyinfo"], env=child_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0)
            shell_args = ["gnome-shell", "--x11", "--sm-disable", "--mode=user"]
        else:
            shell_args = ["gnome-shell", "--nested", "--wayland", "--wayland-display", display, "--sm-disable", "--mode=user"]
        shell = subprocess.Popen(shell_args, env=child_env, stdout=log, stderr=log)
        processes.append(shell)
        service = subprocess.Popen(["/usr/bin/python3", "-m", "footy_widget.service", "--provider", "demo", "--state-file", str(directory / "demo.sqlite3")], stdout=log, stderr=log)
        processes.append(service)
        wait(lambda: evaluate("!!globalThis.footyAudit"), 30)
        wait(lambda: snapshot()["registered"])
        wait(lambda: evaluate("footyAudit.ready()"))
        evaluate("(footyAudit.overview(false), true)")
        wait(lambda: not state()["policy_context"]["overview"])
        command("set_settings", values={"background": True, "notifications": True, "fallback": False, "presentation": False, "spoiler": False, "motion": "system", "quiet_enabled": False, "mute_until": 0, "muted_matches": []})
        command("resume_tracking")
        command("reset")
        check("three independent desktop actors", snapshot()["cards"] == 3)
        command("set_edit_mode", value=True)
        widget = state()["widgets"][0]
        from footy_widget.widgets import available
        current = state()
        target = next({'x':x/4,'y':y/3} for y in range(4) for x in range(5)
                      if available({**widget,'x':x/4,'y':y/3},current['widgets'],current['monitors']))
        command("update_widget", id=widget["id"], values=target)
        wait(lambda: state()['widgets'][0]['x'] == target['x'])
        check("persistent edit-mode placement", state()["widgets"][0]["x"] == target['x'])
        command("undo_layout")
        # Exercise the actual grip/menu handlers; no global pointer grab remains.
        evaluate(f"(footyAudit.ext().cards.items.get({json.dumps(widget['id'])}).grip.emit('clicked', 1), true)")
        chosen = evaluate("(() => {const m=footyAudit.ext().cards.menu; const positions=m._getMenuItems().find(i=>i.label?.text==='Position'); const item=positions.menu._getMenuItems().find(i=>i.reactive && i.label?.text.startsWith('Row')); const text=item.label.text; item.activate(null); m.close(); return text;})()")
        import re
        row, col = map(int,re.findall(r'\d+',chosen))
        wait(lambda: state()["widgets"][0]["x"] == (col-1)/4)
        check("position menu moves the card without a pointer grab", evaluate("!footyAudit.ext().cards.grab") and state()["widgets"][0]["y"] == (row-1)/3)
        evaluate(f"(footyAudit.ext().cards.items.get({json.dumps(widget['id'])}).grip.emit('clicked', 1), true)")
        evaluate(f"(() => {{const c=footyAudit.ext().cards.items.get({json.dumps(widget['id'])}); c.colorEditors.color.set_text('#123456'); c.colorEditors.border_color.set_text('#abcdef'); c.applyColors.emit('clicked',1); return true;}})()")
        wait(lambda: state()["widgets"][0]["color"] == '#123456')
        check("hex colors update card background and border", evaluate(f"footyAudit.ext().cards.items.get({json.dumps(widget['id'])}).actor.get_style().includes('#abcdef')"))
        check("desktop cards retain edge margins", evaluate(f"(() => {{const c=footyAudit.ext().cards.items.get({json.dumps(widget['id'])}); return c.actor.x>=c.monitor.x+24 && c.actor.y>=c.monitor.y+24;}})()"))
        command("set_edit_mode", value=False)
        check("layout undo preserves instance identity", state()["widgets"][0]["id"] == widget["id"])
        check('panel contains only teams score and time',evaluate("Object.keys(footyAudit.ext().labels).join(',')==='home,score,away,phase'"))
        check('panel uses natural content width',evaluate("footyAudit.ext().panel.width<240"))
        # Hover/focus triggers St style-node refreshes; spacing must survive them.
        card_expr = f"footyAudit.ext().cards.items.get({json.dumps(widget['id'])})"
        geometry = f"(() => {{const c={card_expr};return [c.header,c.fixtureRow,c.rank,c.form].map(a=>[...a.get_transformed_position(),...a.get_transformed_size()]);}})()"
        evaluate("(footyAudit.pointer.notify_absolute_motion(GLib.get_monotonic_time(), 1, 1), true)")
        time.sleep(.3)
        before_hover = evaluate(geometry)
        evaluate(f"(() => {{const c={card_expr};for(const a of [c.actor,c.body]) a.add_style_pseudo_class('hover'); const [x,y]=c.body.get_transformed_position();footyAudit.pointer.notify_absolute_motion(GLib.get_monotonic_time(),x+10,y+10);return true;}})()")
        time.sleep(.3)
        check('comfortable spacing survives pointer hover', evaluate(geometry) == before_hover)
        evaluate(f"(() => {{const c={card_expr};for(const a of [c.actor,c.body]) a.remove_style_pseudo_class('hover');footyAudit.pointer.notify_absolute_motion(GLib.get_monotonic_time(),1,1);return true;}})()")
        time.sleep(.3)
        check('comfortable spacing survives pointer leaving', evaluate(geometry) == before_hover)
        evaluate(f"({card_expr}.body.grab_key_focus(), true)")
        time.sleep(.3)
        check('comfortable spacing survives keyboard focus', evaluate(geometry) == before_hover)
        evaluate("(footyAudit.ext().cards.accept(footyAudit.ext().state), true)")
        time.sleep(.3)
        check('comfortable spacing survives state refresh', evaluate(geometry) == before_hover)
        # Inspect a real desktop card before an ordinary window covers it.
        rect = evaluate(f"(() => {{const a=footyAudit.ext().cards.items.get({json.dumps(widget['id'])}).actor; return [a.x,a.y,a.width,a.height];}})()")
        try:
            call('org.gnome.Shell.Screenshot','/org/gnome/Shell/Screenshot','org.gnome.Shell.Screenshot','ScreenshotArea',GLib.Variant('(iiiibs)',(*map(int,rect),False,str(directory/'desktop-card.png'))))
        except Exception as error:
            report.setdefault('limitations',[]).append('Card capture unavailable: '+str(error))
        from gi.repository import GdkPixbuf
        image=GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB,False,8,8,8);image.fill(0x993322ff)
        background=directory/'test-background.png';image.savev(str(background),'png',[],[])
        command('set_widget_image',id=widget['id'],path=str(background))
        wait(lambda: bool(state()['widgets'][0].get('background_image')))
        check('desktop image background applies with rounded card styling',evaluate(f"footyAudit.ext().cards.items.get({json.dumps(widget['id'])}).actor.get_style().includes('background-image')"))
        command('update_widget',id=widget['id'],values={'text_color':'#102030'})
        wait(lambda: state()['widgets'][0].get('text_color')=='#102030')
        check('image text and venue SVG respect custom hex',evaluate(f"(() => {{const c=footyAudit.ext().cards.items.get({json.dumps(widget['id'])});return c.title.get_style().includes('#102030') && c.venue.get_style().includes('#102030');}})()"))
        command('update_widget',id=widget['id'],values={'text_color':None})
        wait(lambda: state()['widgets'][0].get('text_color') is None)
        command('update_widget',id=widget['id'],values={'image_fit':'cover'})
        wait(lambda: state()['widgets'][0]['image_fit']=='cover')
        command('set_widget_image',id=widget['id'],path=None)
        if args.gtk_check or args.gtk_script:
            gtk_env=dict(child_env, GDK_BACKEND='x11' if args.backend=='x11' else 'wayland', GSK_RENDERER='cairo')
            if args.backend=='wayland':gtk_env['WAYLAND_DISPLAY']=display
            fontdir=Path(os.environ['XDG_DATA_HOME'])/'fonts/footy-widget';fontdir.mkdir(parents=True,exist_ok=True)
            for font in (ROOT/'assets/fonts').glob('*.ttf'):shutil.copyfile(font,fontdir/font.name)
            command_line=['/usr/bin/python3',str(args.gtk_script)] if args.gtk_script else ['./run.sh','--local','--smoke-test','--capture-dir','.runtime/new-issues-ui']
            result=subprocess.run(command_line,cwd=ROOT,env=gtk_env,stdout=log,stderr=log,timeout=90)
            check('native GTK check in isolated desktop',result.returncode==0)
        probe_env = dict(child_env)
        if args.backend == "wayland":
            probe_env["WAYLAND_DISPLAY"] = display
            probe_env["GDK_BACKEND"] = "wayland"
        else:
            probe_env["GDK_BACKEND"] = "x11"
        telemetry = directory / "input.json"
        if telemetry.exists():
            telemetry.unlink()
        probe = subprocess.Popen(["/usr/bin/python3", "scripts/shell-probe.py", str(telemetry)], env=probe_env, stdout=log, stderr=log)
        processes.append(probe)
        wait(lambda: evaluate("global.get_window_actors().some(a => a.meta_window.get_title() === 'Footy Acceptance Typing')"), 35)
        evaluate("(() => {const w=global.get_window_actors().find(a=>a.meta_window.get_title()==='Footy Acceptance Typing').meta_window; w.activate(global.get_current_time()); return true;})()")
        wait(lambda: snapshot().get("focus") == "Footy Acceptance Typing")
        evaluate("(() => {const w=global.display.focus_window; const m=footyAudit.ext().monitors[0]; w.move_resize_frame(false,m.x,m.y,m.width-16,m.height-16); return true;})()")
        wait(lambda: evaluate("footyAudit.ready()"))
        evaluate("(footyAudit.overview(false), true)")
        wait(lambda: not state()["policy_context"]["overview"])
        evaluate("(() => {const w=global.get_window_actors().find(a=>a.meta_window.get_title()==='Footy Acceptance Typing').meta_window; w.activate(global.get_current_time()); return true;})()")
        time.sleep(.4)
        injection = False
        xdisplay = None
        if args.backend == "x11":
            import ctypes
            xlib = ctypes.CDLL("libX11.so.6")
            xtst = ctypes.CDLL("libXtst.so.6")
            xlib.XOpenDisplay.restype = ctypes.c_void_p
            xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
            xdisplay = xlib.XOpenDisplay(child_env["DISPLAY"].encode())
            xlib.XFlush.argtypes = [ctypes.c_void_p]
            xlib.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
            xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
            xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
            def xtype():
                code = xlib.XKeysymToKeycode(xdisplay, ord('a'))
                xtst.XTestFakeKeyEvent(xdisplay, code, 1, 0)
                xtst.XTestFakeKeyEvent(xdisplay, code, 0, 0)
                xlib.XFlush(xdisplay)
            xtype()
            wait(lambda: json.loads(telemetry.read_text())["text"] == "a")
            injection = True
        if args.backend == "wayland":
            evaluate("(footyAudit.type(), true)")
            time.sleep(.4)
            injection = json.loads(telemetry.read_text())["text"] == "a"
            if not injection:
                report.setdefault("limitations", []).append("Nested Wayland virtual keyboard did not deliver input before the popup; typing-through-popup is not claimed for this backend.")
        before_focus = snapshot()
        command("goal")
        wait(lambda: snapshot()["popup"])
        check("event reaches global popup with no GUI client", snapshot()["popup"])
        check("popup preserves active window and workspace", snapshot()["focus"] == before_focus["focus"] and snapshot()["workspace"] == before_focus["workspace"])
        if injection:
            if args.backend == "wayland":
                evaluate("(footyAudit.type(), true)")
            else:
                xtype()
            wait(lambda: json.loads(telemetry.read_text())["text"] == "aa")
            check("typing continues into the unrelated application", True)
            if args.backend == "wayland":
                evaluate("(() => {const m=footyAudit.ext().monitors[0]; footyAudit.click(m.x+m.width-100,m.y+m.height-100); return true;})()")
            else:
                xtst.XTestFakeMotionEvent(xdisplay, -1, 100, 180, 0)
                xtst.XTestFakeButtonEvent(xdisplay, 1, 1, 0)
                xtst.XTestFakeButtonEvent(xdisplay, 1, 0, 0)
                xlib.XFlush(xdisplay)
            wait(lambda: json.loads(telemetry.read_text())["clicks"] >= 1)
            check("clicks outside popup reach the unrelated application", True)
        # Desktop cards remain behind the normal application actor.
        check("desktop layer is below ordinary windows", evaluate("(() => {const c=global.window_group.get_children(); return c.indexOf(footyAudit.ext().cards.layer)<c.indexOf(global.display.focus_window.get_compositor_private());})()"))
        # Reordering existing windows used to leave the unmanaged card layer on
        # top. Exercise compositor restacks without creating another window.
        evaluate("(global.window_group.set_child_above_sibling(footyAudit.ext().cards.layer,null), global.display.emit('restacked'), true)")
        check("compositor restack repairs desktop order", evaluate("(() => {const c=global.window_group.get_children(); return c.indexOf(footyAudit.ext().cards.layer)<c.indexOf(global.display.focus_window.get_compositor_private());})()"))
        for unused in range(3):
            evaluate("(() => {const w=global.display.focus_window; globalThis.footyProbeWindow=w; w.minimize(); return true;})()")
            time.sleep(.3)
            evaluate("(footyProbeWindow.unminimize(), footyProbeWindow.activate(global.get_current_time()), true)")
            time.sleep(.5)
            check("restored window stays above desktop cards", evaluate("(() => {const c=global.window_group.get_children(); const i=c.indexOf(footyAudit.ext().cards.layer); return global.get_window_actors().filter(a=>a.get_parent()===global.window_group && a.meta_window.get_title()==='Footy Acceptance Typing').every(a=>c.indexOf(a)>i);})()"))
        before = snapshot()
        try:
            call("org.gnome.Shell.Screenshot", "/org/gnome/Shell/Screenshot", "org.gnome.Shell.Screenshot", "Screenshot",
                 GLib.Variant("(bbs)", (False, False, str(directory / "popup.png"))))
        except Exception as error:
            report.setdefault("limitations", []).append("Screenshot unavailable: " + str(error))
        time.sleep(1.4)
        check("illustration stops its animation work", not snapshot()["animating"])
        evaluate("(footyAudit.ext().presenter.dismiss(), true)")
        wait(lambda: not snapshot()["popup"])
        check("close dismisses without launching a GUI", snapshot()["focus"] == before["focus"])
        command("goal")
        wait(lambda: snapshot()["popup"])
        count = snapshot()["opens"]
        command("replay_scenario", name="var-reversal")
        wait(lambda: evaluate("footyAudit.ext().presenter.event?.kind === 'correction'"))
        check("correction updates visible card in place", snapshot()["opens"] == count)
        command("set_settings", values={"spoiler": True})
        wait(lambda: not snapshot()["popup"])
        check("privacy change clears visible and pending reactions", state()["presentation"]["visible"] is None and state()["presentation"]["pending_count"] == 0)
        command("set_settings", values={"spoiler": False, "motion": "reduced"})
        command("goal")
        wait(lambda: snapshot()["popup"])
        check("reduced motion gives a static card", not snapshot()["animating"])
        command("stop_tracking")
        wait(lambda: not snapshot()["popup"])
        check("stop tracking clears presenter and persists", not state()["tracking_enabled"])
        command("resume_tracking")
        command("goal")
        wait(lambda: snapshot()["popup"])
        call("org.gnome.Shell", "/org/gnome/Shell", "org.gnome.Shell.Extensions", "DisableExtension", GLib.Variant("(s)", ("footy-widget@local",)))
        wait(lambda: evaluate("!global.get_window_actors().some(a => a.name === 'footy-desktop-layer') && !global.window_group.get_children().some(a => a.name === 'footy-desktop-layer')"))
        check("disable removes desktop layer mid-popup", True)
        check("disable releases presentation ownership", wait(lambda: state()["presenter"] is None))
        report["passed"] = True
    except Exception as error:
        report["passed"] = False
        report["error"] = str(error)
        try:
            current = state()
            report["last_state"] = {k: current.get(k) for k in ("settings", "tracking_enabled", "selected", "presentation", "presenter", "policy_context")}
            report["shell_state"] = snapshot()
        except Exception:
            pass
        print("FAIL", error, flush=True)
    finally:
        for process in reversed(processes):
            process.terminate()
        for process in reversed(processes):
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
        log.close()
        (directory / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return 0 if report.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
