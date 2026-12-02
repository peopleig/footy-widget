#!/usr/bin/python3
"""Remove this user's installed files; retain private credentials and saved layouts."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from footy_widget.desktop import APP_ID, autostart_path

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--prefix',type=Path,default=Path.home()/'.local')
parser.add_argument('--no-session',action='store_true',help='Uninstall a test prefix without touching desktop settings')
args=parser.parse_args()
prefix=args.prefix.resolve()
manifest_path=prefix/'share/footy-widget/install-manifest.json'
if not manifest_path.is_file():
    parser.exit(1,'Install manifest not found; no files removed.\n')
if not args.no_session:
    from gi.repository import Gio, GLib
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION,None).call_sync('io.github.footywidget.Demo','/io/github/footywidget/Demo','io.github.footywidget.Demo1','Command',
            GLib.Variant('(s)',(json.dumps({'action':'shutdown_service'}),)),None,Gio.DBusCallFlags.NO_AUTO_START,1500,None)
    except GLib.Error:
        pass
    shell=Gio.Settings.new('org.gnome.shell')
    shell.set_strv('enabled-extensions',[v for v in shell.get_strv('enabled-extensions') if v!='footy-widget@local'])
    shell.set_strv('favorite-apps',[v for v in shell.get_strv('favorite-apps') if v!=APP_ID+'.desktop'])
    Gio.Settings.sync()
    autostart_path().unlink(missing_ok=True)
kept=[]
for relative,digest in json.loads(manifest_path.read_text()).items():
    target=prefix/relative
    if not target.resolve().is_relative_to(prefix) or target.is_symlink():
        continue
    if target.is_file():
        if hashlib.sha256(target.read_bytes()).hexdigest()==digest:
            target.unlink()
        else:
            kept.append(relative)
manifest_path.unlink()
app_root=prefix/'share/footy-widget'
for pyc in app_root.rglob('*.pyc'):
    pyc.unlink()
for base in (app_root,prefix/'share/gnome-shell/extensions/footy-widget@local',prefix/'share/doc/footy-widget'):
    if base.exists():
        for directory in sorted((p for p in base.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True)+[base]:
            try: directory.rmdir()
            except OSError: pass
print('Removed installed application files. Saved settings, credentials and layouts were retained.')
if kept: print('Kept locally modified files:',', '.join(kept))
