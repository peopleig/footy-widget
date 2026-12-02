#!/usr/bin/python3
"""Configure a completed per-user install. Credentials never enter build artifacts."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from footy_widget.config import BIG_BALLS_ENV_KEY, API_FOOTBALL_ENV_KEY, ENV_KEY, load_env, state_path
from footy_widget.desktop import APP_ID, autostart_path, config_dir, set_autostart
from footy_widget.domain import Engine


def installed_files(prefix):
    program=prefix/'bin/footy-widget-service'
    files=[]
    for base in (prefix/'share/footy-widget/footy_widget',prefix/'share/footy-widget/data',prefix/'share/footy-widget/assets',prefix/'share/fonts/footy-widget',prefix/'share/gnome-shell/extensions/footy-widget@local',prefix/'share/doc/footy-widget'):
        files.extend(path for path in base.rglob('*') if path.is_file() and path.suffix!='.pyc' and path.name!='install-manifest.json')
    files += [prefix/'bin/footy-widget',program,prefix/'share/applications'/f'{APP_ID}.desktop',prefix/'share/icons/hicolor/scalable/apps'/f'{APP_ID}.svg']
    files += list((prefix/'share/dbus-1/services').glob('io.github.footywidget.*.service'))
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', type=Path, default=Path.home()/'.local')
    parser.add_argument('--credentials', type=Path)
    parser.add_argument('--enable-startup', action='store_true')
    parser.add_argument('--pin', action='store_true')
    parser.add_argument('--start', action='store_true')
    args = parser.parse_args()
    prefix = args.prefix.resolve()
    program = prefix/'bin/footy-widget-service'
    if not program.is_file():
        parser.error('Build/install the application first')
    config = config_dir()
    config.mkdir(parents=True, exist_ok=True)
    config.chmod(0o700)
    if args.credentials:
        # Read only the documented keys. Do not print, serialize or log any others.
        load_env(args.credentials)
        token = os.environ.get(ENV_KEY, '').strip()
        if token:
            if any(c.isspace() for c in token) or len(token)>512:
                parser.error('Invalid football provider credential format')
            text = ENV_KEY+'='+token+'\nFOOTY_COMPETITIONS='+os.environ.get('FOOTY_COMPETITIONS','PL,PD,CL,BL1,BSA')+'\n'
            extra = os.environ.get(BIG_BALLS_ENV_KEY, '').strip()
            if extra:
                if any(c.isspace() for c in extra) or len(extra)>512: parser.error('Invalid BigBallsData credential format')
                text += BIG_BALLS_ENV_KEY+'='+extra+'\n'
            extra = os.environ.get(API_FOOTBALL_ENV_KEY, '').strip()
            if extra:
                if any(c.isspace() for c in extra) or len(extra)>512:
                    parser.error('Invalid API-Football credential format')
                text += API_FOOTBALL_ENV_KEY+'='+extra+'\n'
            target = config/'credentials.env'
            fd = os.open(target, os.O_WRONLY|os.O_CREAT|os.O_TRUNC, 0o600)
            os.fchmod(fd, 0o600)
            with os.fdopen(fd,'w') as stream:
                stream.write(text)
            print('Installed provider configuration in your private user config directory')
    if args.enable_startup:
        engine = Engine(state_path('football-data.org'),provider='football-data.org')
        settings = {**engine.settings,'autostart':True,'background':True}
        set_autostart(True, str(program))
        engine._save(settings=settings, tracking_enabled=True)
        engine.store.close()
        print('Enabled login startup and background tracking')
    from gi.repository import Gio, GLib
    shell = Gio.Settings.new('org.gnome.shell')
    enabled = shell.get_strv('enabled-extensions')
    uuid = 'footy-widget@local'
    if uuid not in enabled:
        shell.set_strv('enabled-extensions',list(enabled)+[uuid])
    disabled = shell.get_strv('disabled-extensions')
    if uuid in disabled:
        shell.set_strv('disabled-extensions',[value for value in disabled if value!=uuid])
    if args.pin:
        favorites = shell.get_strv('favorite-apps')
        desktop = APP_ID+'.desktop'
        if desktop not in favorites:
            shell.set_strv('favorite-apps',list(favorites)+[desktop])
        print('Pinned Footy Widget with Football.svg in the applications dock')
    Gio.Settings.sync()
    if args.start:
        connection = Gio.bus_get_sync(Gio.BusType.SESSION,None)
        try:
            connection.call_sync('io.github.footywidget.Demo','/io/github/footywidget/Demo','io.github.footywidget.Demo1','GetSnapshot',None,None,Gio.DBusCallFlags.NONE,5000,None)
        except GLib.Error:
            # Session buses normally discover the installed activation file immediately.
            # A detached worker is the fallback; no terminal or GUI is opened.
            log_dir = Path(os.environ.get('XDG_STATE_HOME',Path.home()/'.local/state'))/'footy-widget'
            log_dir.mkdir(parents=True,exist_ok=True)
            log_file = log_dir/'service.log'
            if log_file.exists() and log_file.stat().st_size>1_000_000:
                log_file.replace(log_dir/'service.previous.log')
            fd=os.open(log_file,os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
            with os.fdopen(fd,'a') as stream:
                subprocess.Popen([str(program),'--login'],cwd='/',stdin=subprocess.DEVNULL,stdout=stream,stderr=stream,start_new_session=True)
        print('Started the background tracker without opening the GUI')
    files=installed_files(prefix)
    manifest={str(path.relative_to(prefix)):hashlib.sha256(path.read_bytes()).hexdigest() for path in files if path.is_file()}
    (prefix/'share/footy-widget/install-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    for command in (['fc-cache', '-f', str(prefix/'share/fonts/footy-widget')],['update-desktop-database',str(prefix/'share/applications')],['gtk-update-icon-cache','-f','-t',str(prefix/'share/icons/hicolor')]):
        try:
            subprocess.run(command,check=False,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            pass
    print('Installed. A first-time GNOME extension installation may need one logout/login.')
    return 0


if __name__=='__main__':
    raise SystemExit(main())
