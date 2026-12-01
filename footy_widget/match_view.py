"""Match score, scorers, comparative statistics and click-only player cards."""
import json
import math
import gi
gi.require_version('Gtk','4.0')
gi.require_version('Adw','1')
from gi.repository import Adw, Gdk, GLib, Gtk
from .details import empty, has_grid
from .ui import box, button, clear, label, match_phase, score_text, spacer, crest
from .presentation import goal_rows


class PlayerCard(Adw.Window):
    def __init__(self, match_window, ident):
        super().__init__(application=match_window.app, transient_for=match_window, title='Player match statistics', default_width=360, default_height=480)
        self.ident=ident;self.signature=None;self.add_css_class('footy')
        root=box(True);root.append(Adw.HeaderBar())
        self.content=box(True,12,'player-popover')
        for side in ('start','end','bottom'):getattr(self.content,'set_margin_'+side)(20)
        scroll=Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,vexpand=True)
        scroll.set_child(self.content);root.append(scroll);self.set_content(root)
        self.content.set_focusable(True);self.set_focus(self.content)
        keys=Gtk.EventControllerKey();keys.connect('key-pressed',lambda controller,key,*unused:(self.close(),True)[1] if key==Gdk.KEY_Escape else False);self.add_controller(keys)

    def update_player(self, player):
        (self.add_css_class if Adw.StyleManager.get_default().get_dark() else self.remove_css_class)('dark')
        signature=json.dumps(player,sort_keys=True)
        if signature==self.signature:return
        self.signature=signature;clear(self.content)
        self.set_title(player['name']+' · Match stats')
        self.content.append(label(player['name'],'section-title',wrap=True))
        self.content.append(label(str(player.get('position') or '')+' · #'+str(player.get('number') or '—'),'small muted'))
        for name,value in player.get('stats',{}).items():
            row=box(spacing=12);row.append(label(name,'small muted',wrap=True));row.append(spacer());row.append(label('—' if value is None else str(value),'team-name'));self.content.append(row)
        if not player.get('stats'):self.content.append(label('Player statistics unavailable','small muted'))
        self.content.append(button('Close',self.close))


class MatchWindow(Adw.Window):
    def __init__(self, app, match_id):
        super().__init__(application=app, transient_for=app.window, title='The Matchroom', default_width=900, default_height=760)
        self.app,self.match_id=app,match_id;self.add_css_class('footy');self.signature=None
        self.player_controls={};self.player_cards={};self.popover=None;self.popover_player=None;self.pinned=False
        self.hover_timer=self.leave_timer=None;self.flash_timers=[]
        self.root=box(True);header=Adw.HeaderBar();header.set_title_widget(label('THE MATCHROOM','eyebrow'));self.root.append(header)
        self.body=box(True,22)
        for side in ('start','end','bottom'):getattr(self.body,'set_margin_'+side)(24)
        self.heading=label('');self.source=label('');self.status=label('');self.timeline=label('')
        self.scoreboard=Gtk.Grid(column_homogeneous=True,column_spacing=16,css_classes=['match-scoreboard'])
        self.team_boxes={};self.goal_labels={}
        for side,col in (('home',0),('away',2)):
            column=box(True,8);column.set_halign(Gtk.Align.FILL)
            self.team_boxes[side]=box(True,8);column.append(self.team_boxes[side])
            goals=label('','match-goals',.5,True);column.append(goals);self.goal_labels[side]=goals
            self.scoreboard.attach(column,col,0,1,1)
        middle=box(True,6);middle.set_valign(Gtk.Align.START);middle.set_margin_top(10)
        self.score_label=label('','match-big-score',.5);middle.append(self.score_label)
        self.phase_label=label('','small muted',.5);middle.append(self.phase_label)
        self.scoreboard.attach(middle,1,0,1,1);self.body.append(self.scoreboard)
        self.notice=label('','small muted',.5,True);self.body.append(self.notice)
        self.stats_area=box(True,8,'club-card');self.stats_area.append(label('Team statistics','team-name'))
        from .stat_view import StatView
        self.stat_view=StatView();self.stats_area.append(self.stat_view);self.body.append(self.stats_area)
        sides=box(spacing=12);sides.append(label('Lineups','team-name'));sides.append(spacer())
        self.pin_button=button('Pin match',self.toggle_pin);sides.append(self.pin_button);self.body.append(sides)
        self.formation_label=label('','small muted',wrap=True);self.body.append(self.formation_label)
        self.lineup_area=box(True,14);self.body.append(self.lineup_area)
        self.scroll=Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,vexpand=True);self.scroll.set_child(self.body);self.root.append(self.scroll);self.set_content(self.root)
        self.team_signature=None
        self.scoreboard.set_focusable(True);self.set_focus(self.scoreboard)
        self.connect('close-request',self.cleanup);self.update(app.client.state)

    def toggle_pin(self):
        self.app.command('pin',fixture_id=None if self.app.client.state['pinned']==self.match_id else self.match_id)

    def player_label(self,player):
        suffix=' · sent off' if player.get('dismissed') else ''
        if 'subbed_out' in player:suffix+=f" · off {player['subbed_out']}′"
        if 'subbed_in' in player:suffix+=f" · on {player['subbed_in']}′"
        return f"{player.get('number') or '—'} · {player['name']}{suffix}"

    def control(self,ident,player,pitch=False):
        chip=button(self.player_label(player),lambda:self.show_player(ident,pin=True),'player' if pitch else 'lineup-player')
        chip.set_tooltip_text('Click for match statistics')
        self.player_controls.setdefault(ident,[]).append(chip)
        return chip

    def build_lineup(self, details):
        clear(self.lineup_area)
        self.player_controls = {}
        self.player_buttons = []
        self.lineup_columns = {}
        if not details["capabilities"]["lineups"]:
            self.formation_label.set_text("Lineups unavailable or not yet published by this feed.")
            self.lineup_area.append(label("Player details appear only when provided. No squad or formation is inferred.", "help-box small", wrap=True))
            return
        self.formation_label.set_text("Starting formations supplied by the feed; click a player for match statistics.")
        match = next(m for m in self.app.client.state['matches'] if m['id'] == self.match_id)
        grid = Gtk.Grid(column_homogeneous=True, column_spacing=16, row_spacing=10, hexpand=True)
        self.lineup_area.append(grid)
        players = details['players']
        for col, side in enumerate(('home','away')):
            lineup = details['lineups'].get(side,{})
            heading = box(True,4)
            heading.append(label(self.app.client.state['teams'][match[side]]['name'], 'team-name', .5, True))
            heading.append(label(lineup.get('formation') or 'Formation unavailable', 'small muted', .5))
            self.lineup_columns[side] = heading
            grid.attach(heading,col,0,1,1)
            if has_grid(lineup):
                grid.attach(self.lineup_pitch(lineup,players),col,1,1,1)
            else:
                grid.attach(label('Formation positions unavailable', 'small muted', .5, True),col,1,1,1)
        row = 2
        for field,title in (("starters","Starting lineup"),("substitutes","Substitutes")):
            for col in range(2):grid.attach(label(title,'small muted'),col,row,1,1)
            row += 1
            count = max(1,*(len(details['lineups'].get(side,{}).get(field,[])) for side in ('home','away')))
            for index in range(count):
                for col,side in enumerate(('home','away')):
                    items = details['lineups'].get(side,{}).get(field,[])
                    if index < len(items):
                        ident = items[index]['id']
                        control = self.control(ident,players[ident]);control.set_hexpand(True)
                        grid.attach(control,col,row+index,1,1)
                    elif index == 0:grid.attach(label('Not supplied','small muted'),col,row,1,1)
            row += count

    def lineup_pitch(self, lineup, players):
        overlay = Gtk.Overlay(css_classes=['pitch'])
        drawing = Gtk.DrawingArea(content_width=300, content_height=340, hexpand=True)
        drawing.set_draw_func(self.draw_pitch);overlay.set_child(drawing)
        fixed = Gtk.Fixed(hexpand=True,vexpand=True);overlay.add_overlay(fixed)
        located = []
        for item in lineup.get('starters',[]):
            ident = item['id'];chip = self.control(ident,players[ident],pitch=True)
            chip.set_label(f"{players[ident].get('number') or '—'}\n{players[ident]['name']}")
            chip.get_child().set_wrap(True);chip.get_child().set_max_width_chars(12)
            fixed.put(chip,0,0);located.append((chip,item['grid']));self.player_buttons.append(chip)
        def resized(area,width,height):
            for chip,(x,y) in located:
                preferred = chip.measure(Gtk.Orientation.HORIZONTAL,-1)[1]
                fixed.move(chip,max(0,min(width-preferred,x*width-preferred/2)),max(0,min(height-44,y*height-22)))
        drawing.connect('resize',resized)
        return overlay

    def show_player(self,ident,anchor=None,pin=False):
        if isinstance(ident,tuple):ident=next((k for k,v in self.detail()['players'].items() if v.get('number')==ident[0]),None)
        player=self.detail()['players'].get(ident)
        if not player:return
        card=self.player_cards.get(ident)
        if card is None:
            card=PlayerCard(self,ident);self.player_cards[ident]=card
            def closed(unused):
                self.player_cards.pop(ident,None)
                if self.popover is card:self.popover=None;self.popover_player=None;self.pinned=False
                return False
            card.connect('close-request',closed)
        card.update_player(player);self.popover=card;self.popover_player=ident;self.pinned=True;card.present()

    def update_popover(self,details):
        for ident,card in self.player_cards.items():
            if ident in details['players']:card.update_player(details['players'][ident])

    def cancel_hover(self):pass

    def close_popover(self):
        if self.popover:self.popover.close()
        self.popover=None;self.popover_player=None;self.pinned=False

    def detail(self):return self.app.client.state.get('details',{}).get(self.match_id,empty())

    def update(self,state):
        (self.add_css_class if Adw.StyleManager.get_default().get_dark() else self.remove_css_class)('dark')
        match=next((m for m in state['matches'] if m['id']==self.match_id),None)
        if not match:self.heading.set_text('Fixture is outside the loaded date window');return
        hidden=state.get('settings',{}).get('spoiler')
        self.score_label.set_text('— – —' if hidden else score_text(match))
        self.heading.set_text('Scores hidden' if hidden else score_text(match))
        self.phase_label.set_text('Scores hidden' if hidden else match_phase(match))
        details=state.get('details',{}).get(self.match_id,empty())
        signature=json.dumps([(side,state['teams'][match[side]].get('badge_path'),state['teams'][match[side]]['name']) for side in ('home','away')])
        if signature!=self.team_signature:
            self.team_signature=signature
            for side in ('home','away'):
                target=self.team_boxes[side];clear(target)
                badge=crest(state,match[side]);badge.set_halign(Gtk.Align.CENTER)
                if isinstance(badge,Gtk.Image):badge.set_pixel_size(52)
                target.append(badge);target.append(label(state['teams'][match[side]]['name'],'match-team-name',.5,True))
        for side in ('home','away'):self.goal_labels[side].set_text('' if hidden else '\n'.join(goal_rows(details,match[side])))
        status=state.get('detail_status',{}).get(self.match_id,'')
        self.notice.set_text('Loading match details…' if status.startswith('Fetching') else status)
        self.notice.set_visible(bool(status))
        self.pin_button.set_sensitive(match['status'] in {'LIVE','HALFTIME','EXTRA_TIME','PENALTIES'})
        self.pin_button.set_label('Unpin match' if state['pinned']==self.match_id else 'Pin match')
        self.lineup_area.set_visible(not hidden);self.formation_label.set_visible(not hidden);self.stats_area.set_visible(not hidden)
        if hidden:
            for card in list(self.player_cards.values()):card.close()
            return
        signature=json.dumps([details['capabilities']['lineups'],details['lineups'],[(side,state['teams'][match[side]]['name']) for side in ('home','away')]],sort_keys=True)
        if signature!=self.signature:self.signature=signature;self.build_lineup(details)
        for ident,controls in self.player_controls.items():
            if ident in details['players']:
                for control in controls:
                    if control.has_css_class('lineup-player'):control.set_label(self.player_label(details['players'][ident]))
        self.update_popover(details);self.stat_view.update(details['team_stats'] if details['capabilities']['team_stats'] else {},state)

    def cleanup(self,*unused):
        self.app.command('release_detail',fixture_id=self.match_id)
        for card in list(self.player_cards.values()):card.close()
        self.stat_view.stop()
        return False

    @staticmethod
    def draw_pitch(area, ctx, width, height):
        ctx.set_source_rgba(.87, .95, .80, .55)
        ctx.set_line_width(1.5)
        ctx.rectangle(9, 9, width - 18, height - 18)
        ctx.move_to(9, height / 2)
        ctx.line_to(width - 9, height / 2)
        ctx.stroke()
        ctx.arc(width / 2, height / 2, 39, 0, math.tau)
        ctx.stroke()
        ctx.rectangle(width * .26, 9, width * .48, 58)
        ctx.rectangle(width * .26, height - 67, width * .48, 58)
        ctx.stroke()
