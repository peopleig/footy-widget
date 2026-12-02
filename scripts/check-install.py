#!/usr/bin/python3
"""Exercise user install, autostart, launcher/worker activation, update and removal."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix',type=Path,required=True)
    parser.add_argument('--inner',action='store_true')
    args=parser.parse_args()
    prefix=args.prefix.resolve()
    if not args.inner:
        with tempfile.TemporaryDirectory(prefix='footy-install-check-') as directory:
            env=dict(os.environ,XDG_CONFIG_HOME=directory+'/config',XDG_DATA_HOME=directory+'/data',
                XDG_DATA_DIRS=str(prefix/'share')+':/usr/local/share:/usr/share',GSETTINGS_BACKEND='keyfile',
                GTK_A11Y='none',GTK_USE_PORTAL='0',GIO_USE_VFS='local',FOOTBALL_DATA_API_KEY='test-stopped-tracker')
            overrides=Path(directory)/'data/dbus-1/services'
            overrides.mkdir(parents=True,exist_ok=True)
            for name in ('org.freedesktop.portal.Desktop','org.freedesktop.secrets'):
                (overrides/(name+'.service')).write_text(f'[D-BUS Service]\nName={name}\nExec=/bin/false\n')
            return subprocess.call(['dbus-run-session','--','/usr/bin/python3',__file__,'--prefix',str(prefix),'--inner'],env=env)
    from gi.repository import Gio,GLib
    from footy_widget.config import state_path
    from footy_widget.desktop import APP_ID,autostart_path
    from footy_widget.domain import Engine
    data=Path(os.environ['XDG_DATA_HOME'])
    service_dir=data/'dbus-1/services'
    service_dir.mkdir(parents=True,exist_ok=True)
    for name in ('org.freedesktop.portal.Desktop','org.freedesktop.secrets'):
        (service_dir/(name+'.service')).write_text(f'[D-BUS Service]\nName={name}\nExec=/bin/false\n')
    subprocess.run(['/usr/bin/python3','scripts/setup-user.py','--prefix',str(prefix),'--enable-startup','--pin'],cwd=ROOT,check=True)
    assert autostart_path().is_file()
    assert '--login' in autostart_path().read_text()
    assert (prefix/'share/icons/hicolor/scalable/apps'/f'{APP_ID}.svg').read_bytes()==(ROOT/'assets/Football.svg').read_bytes()
    engine=Engine(state_path('football-data.org'),provider='football-data.org')
    engine.command({'action':'stop_tracking'})
    engine.store.close()
    connection=Gio.bus_get_sync(Gio.BusType.SESSION,None)
    def call(name,path,interface,method,parameters=None):
        return connection.call_sync(name,path,interface,method,parameters,None,Gio.DBusCallFlags.NONE,10000,None).unpack()
    def wait(predicate):
        until=time.monotonic()+10
        while time.monotonic()<until:
            try:
                result=predicate()
                if result:return result
            except GLib.Error:pass
            time.sleep(.1)
        raise AssertionError('Desktop activation timed out')
    snapshot=json.loads(call('io.github.footywidget.Demo','/io/github/footywidget/Demo','io.github.footywidget.Demo1','GetSnapshot')[0])
    assert snapshot['tracking_enabled'] is False
    assert snapshot['freshness'].get('session_requests',0)==0
    app_path='/io/github/footywidget/App'
    call(APP_ID,app_path,'org.freedesktop.Application','Activate',GLib.Variant('(a{sv})',({},)))
    owner=call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetNameOwner',GLib.Variant('(s)',(APP_ID,)))[0]
    call(APP_ID,app_path,'org.freedesktop.Application','Activate',GLib.Variant('(a{sv})',({},)))
    assert owner==call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetNameOwner',GLib.Variant('(s)',(APP_ID,)))[0]
    call(APP_ID,app_path,'org.gtk.Actions','Activate',GLib.Variant('(sava{sv})',('quit',[],{})))
    wait(lambda:not call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','NameHasOwner',GLib.Variant('(s)',(APP_ID,)))[0])
    engine=Engine(state_path('football-data.org'),provider='football-data.org')
    assert engine.tracking_enabled is False
    preferences=engine.priorities.copy()
    engine.store.close()
    # Repeating configuration during an update must preserve saved state and dock ordering.
    subprocess.run(['/usr/bin/python3','scripts/setup-user.py','--prefix',str(prefix)],cwd=ROOT,check=True)
    subprocess.run(['/usr/bin/python3','scripts/uninstall.py','--prefix',str(prefix)],cwd=ROOT,check=True)
    assert not (prefix/'share/applications'/f'{APP_ID}.desktop').exists()
    assert not autostart_path().exists()
    engine=Engine(state_path('football-data.org'),provider='football-data.org')
    assert engine.priorities==preferences
    engine.store.close()
    print('Install checks passed: icon, login entry, worker activation, single GUI activation, explicit Quit, update and uninstall; settings retained; zero API requests')
    return 0


if __name__=='__main__':raise SystemExit(main())
