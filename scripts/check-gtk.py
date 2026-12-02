#!/usr/bin/python3
"""Native GTK verification in the isolated GNOME test desktop."""
import subprocess
import sys
from pathlib import Path
root=Path(__file__).resolve().parent.parent
command=['/usr/bin/python3',str(root/'scripts/check-shell.py'),'--backend','x11']
command += ['--gtk-script',sys.argv[1]] if len(sys.argv)>1 else ['--gtk-check']
raise SystemExit(subprocess.call(command,cwd=root))
