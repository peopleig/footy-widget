"""Finite, reduced-motion-aware comparative team statistics."""
import json
from gi.repository import Gtk, GLib
from .ui import box, label, clear


class StatView(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=10)
        self.signature=None;self.tick_id=None;self.bars=[]
        self.connect('unmap',lambda *unused:self.stop())

    def update(self, stats, state):
        motion=state['animations'] and state['settings']['motion']=='system' and Gtk.Settings.get_default().get_property('gtk-enable-animations')
        signature=json.dumps(stats,sort_keys=True)
        if signature==self.signature:
            if not motion:self.stop()
            return
        self.stop();self.signature=signature;clear(self);self.bars=[]
        if not stats:self.append(label('Not supplied by this feed','small muted'));return
        for name,values in stats.items():
            home,away=values.get('home'),values.get('away')
            row=box(True,4);row.append(label(f"{'—' if home is None else home}   {name}   {'—' if away is None else away}",'small',.5))
            pair=box(spacing=8)
            def number(value):
                try:return max(0,float(str(value).rstrip('%')))
                except (TypeError,ValueError):return 0
            h,a=number(home),number(away);total=h+a
            for index,value in enumerate((h,a)):
                bar=Gtk.ProgressBar(hexpand=True,inverted=index==0)
                bar.add_css_class('match-stat-home' if index==0 else 'match-stat-away')
                bar.set_tooltip_text(f"{name}: {'Home' if index==0 else 'Away'}")
                pair.append(bar);self.bars.append((bar,value/total if total else 0))
            row.append(pair);self.append(row)
        motion=state['animations'] and state['settings']['motion']=='system' and Gtk.Settings.get_default().get_property('gtk-enable-animations')
        if motion:
            self.started=GLib.get_monotonic_time();self.tick_id=self.add_tick_callback(self.tick)
        else:
            for bar,target in self.bars:bar.set_fraction(target)

    def tick(self,widget,clock):
        t=min(1,(GLib.get_monotonic_time()-self.started)/650000)
        for bar,target in self.bars:bar.set_fraction(target*(1-(1-t)**3))
        if t==1:self.tick_id=None;return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def stop(self):
        if self.tick_id is not None:self.remove_tick_callback(self.tick_id);self.tick_id=None
        for bar,target in self.bars:bar.set_fraction(target)
