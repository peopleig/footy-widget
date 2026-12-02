#!/usr/bin/python3
"""Opt-in idle measurement on an isolated bus/display, using a cached real feed."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--cache", type=Path, default=ROOT / ".runtime/live-smoke.sqlite3")
    parser.add_argument("--report", type=Path, default=ROOT / ".runtime/idle-report.json")
    parser.add_argument("--inner", action="store_true")
    args = parser.parse_args()
    if not args.inner:
        return subprocess.call(["dbus-run-session", "--", "/usr/bin/python3", __file__, "--inner", "--seconds", str(args.seconds), "--cache", str(args.cache), "--report", str(args.report)])
    from gi.repository import Gio, GLib
    from footy_widget.domain import Engine
    from footy_widget.service import BUS_NAME, INTERFACE, OBJECT_PATH
    def sample(pid):
        status = dict(line.split(':', 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines() if ':' in line)
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(')', 1)[1].split()
        switches = 0
        for task in Path(f"/proc/{pid}/task").iterdir():
            for line in (task / 'status').read_text().splitlines():
                if line.startswith(('voluntary_ctxt_switches:', 'nonvoluntary_ctxt_switches:')):
                    switches += int(line.split()[1])
        return dict(cpu=(int(fields[11]) + int(fields[12])) / os.sysconf('SC_CLK_TCK'),
                    rss_kib=int(status['VmRSS'].split()[0]), context_switches=switches)
    with tempfile.TemporaryDirectory(prefix='footy-bench-') as directory:
        work = Path(directory)
        state = work / 'state.sqlite3'
        shutil.copyfile(args.cache, state)
        engine = Engine(str(state), provider='football-data.org')
        settings = {**engine.settings, 'background': True, 'autostart': False, 'fallback': False}
        team = 'football-data.org:team:57'
        widgets = [{**engine.widgets[0], 'id': f'bench-{i}', 'team': team} for i in range(10)]
        engine._save(settings=settings, widgets=widgets, tracking_enabled=True)
        engine.store.close()
        log = (work / 'run.log').open('w')
        env = dict(os.environ, GTK_A11Y='none', GTK_USE_PORTAL='0', GIO_USE_VFS='local')
        service = subprocess.Popen(['/usr/bin/python3','-m','footy_widget.service','--provider','football-data.org','--state-file',str(state)], cwd=ROOT, env=env, stdout=log, stderr=log)
        gui = None
        connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        def snapshot():
            value = connection.call_sync(BUS_NAME, OBJECT_PATH, INTERFACE, 'GetSnapshot', None, None, Gio.DBusCallFlags.NONE, 1000, None)
            return json.loads(value.unpack()[0])
        try:
            for unused in range(60):
                try:
                    snapshot()
                    break
                except GLib.Error:
                    time.sleep(.1)
            gui = subprocess.Popen(['/usr/bin/python3','-m','footy_widget','--provider','football-data.org','--state-file',str(state)], cwd=ROOT, env=env, stdout=log, stderr=log)
            time.sleep(8)
            gui_sample = sample(gui.pid)
            open_service = sample(service.pid)
            gui.terminate()
            gui.wait(timeout=5)
            gui = None
            time.sleep(3)
            before = sample(service.pid)
            started = time.monotonic()
            print(f'Measuring {args.seconds}s idle background service with ten widgets; GUI closed', flush=True)
            while time.monotonic() - started < args.seconds:
                time.sleep(min(5, args.seconds - (time.monotonic() - started)))
            after = sample(service.pid)
            elapsed = time.monotonic() - started
            state = snapshot()
            report = {'elapsed_seconds': round(elapsed, 2), 'widgets': len(state['widgets']),
                'background_cpu_percent_one_core': round(100 * (after['cpu']-before['cpu']) / elapsed, 4),
                'background_rss_mib': round(after['rss_kib']/1024, 2), 'gui_rss_mib': round(gui_sample['rss_kib']/1024, 2),
                'service_plus_gui_rss_mib': round((gui_sample['rss_kib']+open_service['rss_kib'])/1024, 2),
                'thread_context_switches': after['context_switches']-before['context_switches'],
                'provider_requests': state['freshness'].get('session_requests', 0),
                'policy': 'cached real provider; no match watch window; daily discovery',
                'battery': 'No discharge experiment; CPU/context switches are not a battery-life measurement'}
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, indent=2)+'\n')
            print(json.dumps(report), flush=True)
        finally:
            if gui and gui.poll() is None:
                gui.terminate()
                gui.wait(timeout=5)
            service.terminate()
            service.wait(timeout=5)
            log.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
