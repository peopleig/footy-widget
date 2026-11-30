"""Import user-selected card backgrounds into the private image cache."""
import hashlib
import os
from pathlib import Path


def background_dir():
    return Path(os.environ.get('XDG_CACHE_HOME',Path.home()/'.cache'))/'footy-widget/backgrounds'


def import_background(filename):
    if filename is None:return {'background_image':None,'image_width':0,'image_height':0}
    if not isinstance(filename,str):raise ValueError('Choose a local image')
    source=Path(filename)
    if not source.is_file() or source.stat().st_size>20_000_000:raise ValueError('Choose an image smaller than 20 MB')
    import gi
    gi.require_version('GdkPixbuf','2.0')
    from gi.repository import GdkPixbuf
    try:
        info=GdkPixbuf.Pixbuf.get_file_info(str(source))
        if not info[0] or not 0<info[1]<=8192 or not 0<info[2]<=8192:raise ValueError('Unsupported image dimensions (maximum 8192 × 8192)')
        image=GdkPixbuf.Pixbuf.new_from_file_at_scale(str(source),min(info[1],2048),min(info[2],2048),True)
        directory=background_dir();directory.mkdir(parents=True,exist_ok=True)
        digest=hashlib.sha256(source.read_bytes()).hexdigest()
        target=directory/(digest+'.png')
        if not target.exists():
            temporary=directory/(digest+'.tmp')
            image.savev(str(temporary),'png',[],[]);temporary.replace(target)
        return {'background_image':str(target.resolve()),'image_width':image.get_width(),'image_height':image.get_height()}
    except ValueError:raise
    except Exception:raise ValueError('Could not load that image') from None


def image_mode(item):
    if item.get('image_fit')!='auto':return item.get('image_fit','cover')
    from .widgets import SIZES
    width,height=SIZES[item['size']]
    return 'stretch' if item.get('image_width',0)<width or item.get('image_height',0)<height else 'cover'
