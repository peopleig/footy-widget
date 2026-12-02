#!/usr/bin/python3
"""Run a disposable two-minute match on the current desktop, then restore tracking."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from gi.repository import Gio, GLib
from footy_widget.service import BUS_NAME, OBJECT_PATH, INTERFACE
from footy_widget.simulation import prepare, advance, SCHEDULE

APP='io.github.footywidget.App'


class Desktop:
    def __init__(self):self.bus=Gio.bus_get_sync(Gio.BusType.SESSION,None)
    def call(self,name,path,interface,method,params=None):
        return self.bus.call_sync(name,path,interface,method,params,None,Gio.DBusCallFlags.NO_AUTO_START,4000,None).unpack()
    def owner(self,name):
        try:return self.call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetNameOwner',GLib.Variant('(s)',(name,)))[0]
        except GLib.Error:return None
    def snapshot(self):return json.loads(self.call(BUS_NAME,OBJECT_PATH,INTERFACE,'GetSnapshot')[0])
    def close_gui(self):
        if self.owner(APP):
            self.call(APP,'/io/github/footywidget/App','org.gtk.Actions','Activate',GLib.Variant('(sava{sv})',('close',[],{})))
            wait_for(lambda:not self.owner(APP),5)
    def stop_tracker(self):
        owner=self.owner(BUS_NAME)
        if owner:
            pid=self.call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetConnectionUnixProcessID',GLib.Variant('(s)',(owner,)))[0]
            # SIGTERM closes cleanly without changing the saved tracking preference.
            os.kill(pid,signal.SIGTERM)
            wait_for(lambda:not self.owner(BUS_NAME),8)


def wait_for(predicate,timeout):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if predicate():return
        time.sleep(.05)
    raise RuntimeError('Timed out waiting for Footy Widget')


def worker(seed,duration):
    from footy_widget.service import DemoService
    service=DemoService(':memory:','demo')
    try:
        prepare(service.engine,json.loads(seed.read_text()))
        assert not service.engine.real and service.scheduler is None
        service.lifecycle();service.publish(service.engine.snapshot())
        started=time.monotonic();pending=list(SCHEDULE)
        def tick():
            elapsed=time.monotonic()-started
            if elapsed>=duration:
                service.close();return False
            seconds=elapsed*120/duration
            while pending and seconds>=pending[0][0]:
                at,event=pending.pop(0)
                advance(service.engine,at,event)
                print(f'{at:3}s · {event.replace("_"," ")}',flush=True)
            service.publish(advance(service.engine,seconds))
            return True
        GLib.timeout_add(200,tick)
        for signum in (signal.SIGINT,signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signum,lambda:(service.close(),False)[1])
        service.loop.run()
    finally:
        if not service.closed:service.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--duration',type=float,default=120,help='Seconds (default: 120)')
    parser.add_argument('--worker',type=Path,help=argparse.SUPPRESS)
    args=parser.parse_args()
    if not 1<=args.duration<=600:parser.error('Duration must be between 1 and 600 seconds')
    if args.worker:
        worker(args.worker,args.duration);return 0
    os.chdir(ROOT)
    desktop=Desktop()
    if not desktop.owner(BUS_NAME):parser.error('Open the installed Footy Widget app first, then run this script again.')
    original=desktop.snapshot()
    if original.get('demo'):parser.error('Another demo is already running. Wait for it to finish.')
    # Validate the fixture and preferences before interrupting anything.
    from footy_widget.domain import Engine
    probe=Engine(':memory:')
    try:prepare(probe,original)
    finally:probe.store.close()
    launcher=Path.home()/'.local/bin/footy-widget-service'
    gui=Path.home()/'.local/bin/footy-widget'
    if not launcher.is_file():parser.error('Run scripts/install.sh before the desktop simulation.')
    was_open=bool(desktop.owner(APP));interrupted=False;child=None;stopped=False
    def cancel(*unused):raise KeyboardInterrupt
    for signum in (signal.SIGINT,signal.SIGTERM):signal.signal(signum,cancel)
    try:
        with tempfile.TemporaryDirectory(prefix='footy-desktop-demo-') as directory:
            seed=Path(directory)/'snapshot.json';seed.write_text(json.dumps(original));seed.chmod(0o600)
            desktop.close_gui();desktop.stop_tracker();stopped=True
            print('Starting offline Manchester United demo. Click your desktop card to inspect Matchroom.',flush=True)
            child=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--worker',str(seed),'--duration',str(args.duration)],cwd=ROOT)
            wait_for(lambda:desktop.owner(BUS_NAME) or child.poll() is not None,10)
            if child.poll() is not None:raise RuntimeError('Demo worker failed to start')
            snapshot=desktop.snapshot()
            assert snapshot['demo'] and snapshot['priorities'][0].startswith('club:')
            try:code=child.wait(timeout=args.duration+15)
            except subprocess.TimeoutExpired:raise RuntimeError('Demo exceeded its deadline')
            if code:raise RuntimeError(f'Demo worker exited with status {code}')
    except KeyboardInterrupt:
        interrupted=True;print('Demo interrupted; restoring normal tracking…',flush=True)
    finally:
        for signum in (signal.SIGINT,signal.SIGTERM):signal.signal(signum,signal.SIG_IGN)
        if child is not None:
            if child.poll() is None:child.terminate()
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:child.kill();child.wait()
        if stopped:
            desktop.close_gui()
            subprocess.Popen([str(launcher),'--login'],cwd='/',stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            wait_for(lambda:desktop.owner(BUS_NAME),10)
            restored=desktop.snapshot()
            for key in ('settings','priorities','widgets','tracking_enabled'):
                if restored[key]!=original[key]:raise RuntimeError('Restored preferences differ: '+key)
            assert not restored['demo']
            if was_open:subprocess.Popen([str(gui)],cwd='/',stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            print('Demo erased. Real tracker, widgets, priorities and settings restored.',flush=True)
    return 130 if interrupted else 0


if __name__=='__main__':raise SystemExit(main())
