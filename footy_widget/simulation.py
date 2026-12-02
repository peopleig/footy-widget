"""An offline, disposable Manchester United match for the desktop demo."""
import copy
from datetime import datetime, timezone

from .details import demo_details, reconcile
from .events import CATEGORIES

MATCH_ID = 'demo:desktop-manchester-united'
SCHEDULE = ((4, 'kickoff'), (16, 'home_goal'), (28, 'yellow'),
            (39, 'away_goal'), (50, 'halftime'), (61, 'resume'),
            (72, 'penalty'), (83, 'substitution'), (94, 'disallowed_goal'),
            (101, 'correction'), (107, 'red'), (113, 'full_time'))


def prepare(engine, snapshot):
    """Copy presentation preferences; all writes stay in the demo's memory DB."""
    engine.teams = copy.deepcopy(snapshot['teams'])
    home = next(k for k, t in engine.teams.items()
                if 'manchester united' in t['name'].lower() or t['name'] == 'Man United')
    sample = next((m for m in snapshot['matches'] if home in (m['home'], m['away'])
                   and snapshot.get('details', {}).get(m['id'], {}).get('lineups')), None)
    away = (sample['away'] if sample['home'] == home else sample['home']) if sample else next(
        k for k, t in engine.teams.items() if 'Brentford' in t['name'])
    engine.rules = copy.deepcopy(snapshot['rules'])
    engine.leagues = copy.deepcopy(snapshot['leagues'])
    engine.priorities = ['club:'+home] + [r for r in snapshot['priorities'] if r != 'club:'+home]
    engine.widgets = copy.deepcopy(snapshot['widgets'])
    if not any(w['team']==home for w in engine.widgets):
        if engine.widgets:engine.widgets[0]['team']=home
        else:
            from .widgets import instance
            engine.widgets=[instance({'id':'demo:united-card','team':home})]
    engine.tables = copy.deepcopy(snapshot.get('tables', {}))
    engine.table_groups = copy.deepcopy(snapshot.get('table_groups', {}))
    engine.settings = copy.deepcopy(snapshot['settings'])
    engine.settings.update(background=True, notifications=True, spoiler=False, presentation=False,
                           quiet_enabled=False, mute_until=0, muted_matches=[], categories=sorted(CATEGORIES))
    engine.hub.configure(engine.settings, enabled=True)
    engine.tracking_enabled = True
    engine.playing = False
    engine.matches = [dict(id=MATCH_ID, home=home, away=away, home_score=0, away_score=0,
                          minute=0, status='LIVE', league=engine.teams[home]['league'],
                          kickoff=datetime.now(timezone.utc).isoformat())]
    detail = copy.deepcopy(snapshot['details'][sample['id']]) if sample else demo_details(MATCH_ID)
    if sample and sample['home'] != home:
        detail['lineups'] = {side: detail['lineups'][other] for side, other in (('home','away'),('away','home'))}
    detail['events'] = []
    detail['source'] = 'Disposable desktop simulation · fictional match and statistics'
    detail['capabilities'].update(events=True, team_stats=True, player_stats=True)
    for player in detail['players'].values():
        player['stats'] = {'Minutes':0, 'Rating':6.0, 'Shots':0, 'Touches':0}
    engine.details = {MATCH_ID: detail}
    engine.detail_status = {}
    engine.form_matches = []
    engine.pinned = engine.selected = None
    engine.events = []
    engine.freshness = {'status':'demo', 'updated_at':None, 'message':'Two-minute offline simulation'}
    engine._select()
    return engine.matches[0]


def advance(engine, seconds, event=None):
    match = engine.matches[0]
    match['minute'] = min(90, round(seconds*45/50) if seconds < 50 else
                          45 if seconds < 61 else round(45+(seconds-61)*45/52))
    detail = engine.details[MATCH_ID]
    def player(side, index):
        return detail['players'][detail['lineups'][side]['starters'][index]['id']]
    def emit(kind, text, side='home', index=8, **extra):
        p = player(side,index)
        return engine.emit_event(match, kind, text, player=p['name'], player_id=p['id'],
                                 team=match[side], **extra)
    if event == 'kickoff':emit('score_update', 'Demo kickoff · Manchester United · 2-minute simulation')
    elif event in ('home_goal','away_goal','penalty','disallowed_goal'):
        side = 'away' if event == 'away_goal' else 'home'
        match[side+'_score'] += 1
        assist = player(side,7)
        emit('goal', 'Demo penalty goal!' if event == 'penalty' else 'Demo goal!', side,
             detail='PENALTY' if event == 'penalty' else 'REGULAR', assist_id=assist['id'])
    elif event in ('yellow','red'):emit(event, 'Demo '+event+' card', 'away',3)
    elif event == 'halftime':
        match['status']='HALFTIME';emit('score_update','Demo half-time · 1–1')
    elif event == 'resume':
        match['status']='LIVE';emit('score_update','Demo second half')
    elif event == 'substitution':
        outgoing=player('home',10)
        bench=detail['lineups']['home'].get('substitutes',[])
        if bench:
            incoming=detail['players'][bench[0]['id']]
            engine.emit_event(match,'substitution','Demo substitution',team=match['home'],
                              player_out=outgoing['id'],player_in=incoming['id'])
    elif event == 'correction':
        match['home_score']-=1
        goal=next(e for e in reversed(detail['events']) if e['kind']=='goal')
        goal['removed']=True
        emit('correction','Demo VAR · goal disallowed',detail='VAR confirmed')
    elif event == 'full_time':
        match['status']='FINISHED';match['minute']=90
        emit('full_time','Demo full-time · Manchester United win 2–1')
    detail = engine.details[MATCH_ID] = reconcile(engine.details[MATCH_ID])
    detail['team_stats'] = {'Shots':{'home':round(seconds/7),'away':round(seconds/12)},
                            'Shots on target':{'home':match['home_score']+1,'away':match['away_score']+1},
                            'Possession':{'home':'58%','away':'42%'}}
    for p in detail['players'].values():
        p['stats'].update(Minutes=match['minute'],Touches=round(seconds/2),Rating=round(6+seconds/90,1))
    engine._select()
    engine.revision += 1
    return engine.snapshot()
