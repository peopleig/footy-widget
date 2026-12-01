"""Shared display rules for the compact club card and match scoreboard."""
from datetime import datetime


def ordinal(value):
    if not isinstance(value,int):return '—'
    suffix='th' if 10<=value%100<=20 else {1:'st',2:'nd',3:'rd'}.get(value%10,'th')
    return str(value)+suffix


def standing_lines(state, team_id):
    team=state['teams'][team_id]
    result=[f"{ordinal(team.get('position'))} · {state['leagues'].get(team.get('league'),'League')}"]
    seen={team.get('league')}
    for key,group in state.get('table_groups',{}).items():
        league=group.get('league','')
        if league.rsplit(':',1)[-1] not in ('2001','2146') or league in seen or group.get('type')!='TOTAL':continue
        row=next((row for row in state.get('tables',{}).get(key,[]) if row['id']==team_id),None)
        if row and isinstance(row.get('position'),int):
            result.append(f"{ordinal(row['position'])} · {state['leagues'].get(league,'Competition')}");seen.add(league)
    return result


def card_fixture(state, team_id, match):
    if not match:return 'No upcoming match'
    opponent=match['away'] if match['home']==team_id else match['home']
    short=state['teams'][opponent]['short']
    if state.get('settings',{}).get('spoiler'):return short+' · Score hidden'
    if match['status']=='UPCOMING' and match.get('kickoff'):
        when=datetime.fromisoformat(match['kickoff'].replace('Z','+00:00')).astimezone()
        return f"{short} · {when:%b} {when.day}, {when:%I:%M %p}"
    score=f"{match['home_score'] if match.get('home_score') is not None else '—'}–{match['away_score'] if match.get('away_score') is not None else '—'}"
    return short+' · '+score+(f" · {match['minute']}′" if match.get('minute') is not None else '')


def goal_rows(details, team_id):
    rows=[]
    for event in details.get('events',[]):
        if event.get('kind')!='goal' or event.get('removed') or event.get('team')!=team_id:continue
        minute=event.get('minute');extra=event.get('added_time')
        text=event.get('player') or 'Scorer unavailable'
        if minute is not None:text+=' '+str(minute)+(f'+{extra}' if extra else '')+"'"
        assist=details.get('players',{}).get(event.get('assist_id'),{})
        if assist.get('number') is not None:text+=f" (Ast. #{assist['number']})"
        detail=(event.get('detail') or '').lower()
        if 'penalty' in detail:text+=' (P)'
        elif 'own' in detail:text+=' (OG)'
        rows.append(text)
    return rows
