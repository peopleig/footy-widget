#!/usr/bin/python3
"""Reproducible extension ZIP and Ubuntu package, from explicit installed artifacts."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
EPOCH=int(os.environ.get('SOURCE_DATE_EPOCH','1796083200'))
VERSION='0.6.0'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'dist')
    args=parser.parse_args()
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    archive=output/f'footy-widget-{VERSION}.shell-extension.zip'
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as target:
        for path in sorted((ROOT/'extension').rglob('*')):
            if not path.is_file() or path.suffix not in {'.js','.json','.css','.svg'}: continue
            info=zipfile.ZipInfo(str(path.relative_to(ROOT/'extension')),time.gmtime(max(EPOCH,315532800))[:6])
            info.external_attr=0o100644<<16
            info.compress_type=zipfile.ZIP_DEFLATED
            target.writestr(info,path.read_bytes())
    with tempfile.TemporaryDirectory(prefix='footy-package-') as directory:
        stage=Path(directory)/'root'
        env=dict(os.environ,FOOTY_BUILD_DIR=str(ROOT/'.runtime/package-build'),FOOTY_INSTALL='1',DESTDIR=str(stage),SOURCE_DATE_EPOCH=str(EPOCH))
        subprocess.run([str(ROOT/'scripts/build.sh'),'/usr'],cwd=ROOT,env=env,check=True,stdout=subprocess.DEVNULL)
        control=stage/'DEBIAN'
        control.mkdir()
        (control/'control').write_text(f'Package: footy-widget\nVersion: {VERSION}\nArchitecture: all\nMaintainer: Footy Widget local project <noreply@localhost>\nDepends: python3, python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, gir1.2-gdkpixbuf-2.0, fontconfig, gir1.2-adw-1, gir1.2-soup-3.0, gir1.2-secret-1, gjs, gnome-shell (>= 46), gnome-shell (<< 47)\nSection: utils\nPriority: optional\nDescription: Native personal football companion and GNOME desktop widgets\n Shared football scores, persistent cards and quiet match reactions.\n')
        hashes=[]
        for path in sorted(stage.rglob('*')):
            if path.is_file() and control not in path.parents:
                hashes.append(hashlib.md5(path.read_bytes()).hexdigest()+'  '+str(path.relative_to(stage)))
        (control/'md5sums').write_text('\n'.join(hashes)+'\n')
        # Build inputs are allowlisted by Meson. No env, cache, SQLite, logs or keys.
        for path in stage.rglob('*'):
            if path.is_file() and path.suffix in {'.env','.sqlite3','.pyc'}:
                raise RuntimeError('Unexpected private/generated file in package')
            os.utime(path,(EPOCH,EPOCH),follow_symlinks=False)
        os.utime(stage,(EPOCH,EPOCH))
        package=output/f'footy-widget_{VERSION}_all.deb'
        subprocess.run(['dpkg-deb','--root-owner-group','-Zxz','--build',str(stage),str(package)],check=True,env=dict(os.environ,SOURCE_DATE_EPOCH=str(EPOCH)),stdout=subprocess.DEVNULL)
    products=[archive,package]
    (output/'SHA256SUMS').write_text(''.join(hashlib.sha256(path.read_bytes()).hexdigest()+'  '+path.name+'\n' for path in products))
    for path in products: print(path)
    return 0


if __name__=='__main__': raise SystemExit(main())
