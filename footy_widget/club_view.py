"""Followed-club recent results, next fixture and cached reported transfers."""
import json
from gi.repository import Gtk, GLib
from .ui import box, button, label, clear, local_kickoff, score_text, crest


class ClubView(Gtk.Box):
    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.app, self.team, self.updating = app, None, False
        self.ids = []
        self.signature = None
        self.names = None
        self.picker = Gtk.DropDown()
        self.picker.connect('notify::selected',self.select)
        self.append(self.picker)
        self.content = box(True,12); self.append(self.content)
        self.update(app.client.state)

    def select(self, picker, unused):
        if not self.updating and picker.get_selected()<len(self.ids):
            team = self.ids[picker.get_selected()]
            if team == self.team:return
            self.team = team
            self.signature = None
            self.update(self.app.client.state)
            self.request()

    def request(self):
        team=self.team
        def fetch():
            if team and self.team==team:self.app.command('request_club',team=team)
            return False
        GLib.idle_add(fetch)

    def update(self, state):
        self.updating=True
        ids=[r[5:] for r in state['priorities'] if r.startswith('club:')]
        changed=self.team not in ids
        self.ids=ids
        if changed:self.team=ids[0] if ids else None
        names=[state['teams'][i]['name'] for i in ids]
        if names != self.names:
            self.names=names;self.picker.set_model(Gtk.StringList.new(names))
        if self.team and self.picker.get_selected()!=ids.index(self.team):self.picker.set_selected(ids.index(self.team))
        self.updating=False
        if changed:self.request()
        matches=[m for m in state['matches'] if self.team in (m['home'],m['away'])]
        team=state['teams'].get(self.team,{})
        info=state.get('club_info',{}).get(self.team,{})
        signature=json.dumps([self.team,team,matches,info],sort_keys=True)
        if self.signature==signature:return
        self.signature=signature;clear(self.content)
        if not self.team:
            self.content.append(label('Follow a club to see its recent games.','empty'));return
        heading=box(spacing=12);heading.append(crest(state,self.team));heading.append(label(team['name'],'section-title'));self.content.append(heading)
        self.content.append(label('Form: '+team.get('form','—'),'form'))
        upcoming=sorted((m for m in matches if m['status']=='UPCOMING'),key=lambda m:m.get('kickoff') or '')
        if upcoming:
            self.content.append(label('Next match','team-name'));self.match(upcoming[0],state)
        self.content.append(label('Last five matches','team-name'))
        finished=sorted((m for m in matches if m['status']=='FINISHED'),key=lambda m:m.get('kickoff') or '',reverse=True)[:5]
        for match in finished:self.match(match,state)
        if not finished:self.content.append(label('Recent results are still loading.','small muted'))
        self.content.append(label('Transfers & loans','team-name'))
        if info.get('status'):self.content.append(label(info['status'],'small muted',wrap=True))
        transfers=info.get('transfers',[])
        for transfer in transfers:
            text=f"{transfer.get('player') or 'Player unavailable'} · {transfer.get('date') or 'Date unavailable'}\n{transfer.get('from') or '—'} → {transfer.get('to') or '—'} · {transfer.get('type') or 'Type unavailable'}"
            self.content.append(label(text,'club-card small',wrap=True))
        if not transfers and not info.get('status'):
            self.content.append(label('No transfer records supplied.','small muted'))
        self.content.append(label('Reported current-season moves for the loaded squad · cached for seven days.','footnote',wrap=True))

    def match(self, match, state):
        text=f"{state['teams'][match['home']]['name']}  {score_text(match)}  {state['teams'][match['away']]['name']} · {local_kickoff(match)}"
        if match['status']=='FINISHED':
            own=match['home_score'] if self.team==match['home'] else match['away_score']
            other=match['away_score'] if self.team==match['home'] else match['home_score']
            result='—' if own is None or other is None else 'W' if own>other else 'L' if own<other else 'D'
            text=result+' · '+text
        self.content.append(button(text,lambda:self.app.open_match(match['id'])))
