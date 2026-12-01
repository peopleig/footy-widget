"""Current-season BigBallsData match details, with explicit free-plan coverage."""
import json
import time
import re
from datetime import datetime,timezone
from urllib.request import Request,urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError
from .api_football import Client as BudgetClient, Unavailable
from .enrichment import key, ALIASES
from .details import normalize

BASE='https://api.bigballsdata.com'
def canonical(value):
    return key(re.sub(r'\b(?:fc|cf|afc|rc|rcd|ac)\b','',value or '',flags=re.I))


LEAGUES={'2021':'epl','2014':'laliga','2001':'ucl','2002':'bundesliga'}


class Client(BudgetClient):
    live_updates=True
    def __init__(self, token, directory, clock=time.time, opener=urlopen):
        super().__init__(token,directory,clock,opener,cache_name='bigballs.sqlite3',day_limit=1000,minute_limit=90,reserve=100)

    def charge(self, background=False):
        try: return super().charge(background)
        except Unavailable as error: raise Unavailable(str(error).replace('API-Football','BigBallsData')) from None

    def get(self, endpoint, params=None, *, ttl=7*86400, phase='static', background=False):
        path=endpoint+('?' + urlencode(sorted((params or {}).items())) if params else '')
        identity=phase+':'+path
        saved=self.cached(identity)
        if saved is not None:
            if '_error' in saved:raise Unavailable(saved['_error'])
            return saved
        self.charge(background)
        try:
            with self.opener(Request(BASE+path,headers={'Authorization':'Bearer '+self.token,'User-Agent':'FootyWidget/0.6'}),timeout=12) as response:
                body=response.read(2_000_001)
            if len(body)>2_000_000:raise Unavailable('BigBallsData response too large')
            value=json.loads(body)
            if value.get('error'):raise Unavailable('BigBallsData could not supply this resource')
            if 'data' not in value:raise Unavailable('Unsupported BigBallsData response')
            self.put(identity,value,ttl if value['data'] and value.get('meta',{}).get('available') is not False else min(ttl,300))
            return value
        except HTTPError as error:
            message={403:'BigBallsData free plan does not include this resource',401:'BigBallsData key could not be authenticated',404:'No BigBallsData record for this resource',429:'BigBallsData request allowance reached'}.get(error.code,'BigBallsData is temporarily unavailable')
            try:retry=max(60,min(86400,int(error.headers.get('Retry-After','60'))))
            except (TypeError,ValueError):retry=60
            duration=86400 if error.code in (401,403,404) else retry
            self.put(identity,{'_error':message},duration)
            if error.code==429:
                day=datetime.fromtimestamp(self.clock(),timezone.utc).strftime('%Y-%m-%d')
                with self.db() as db:db.execute('UPDATE budget SET blocked=? WHERE day=?',(self.clock()+retry,day))
            raise Unavailable(message) from None
        except (OSError,json.JSONDecodeError):
            self.put(identity,{'_error':'BigBallsData network unavailable'},60)
            raise Unavailable('BigBallsData network unavailable') from None

    def league(self, match):
        league=LEAGUES.get(match['league'].rsplit(':',1)[-1])
        if not league:raise Unavailable('This competition has no BigBallsData mapping')
        return league

    def fixture(self, match, teams, background=False):
        if match['id'].startswith('bigballs:fixture:'):
            return {'id':match['id'].split(':',2)[2], 'home':teams['home'],'away':teams['away']}
        rows=self.get('/v1/matches',{'league':self.league(match),'date':match['kickoff'][:10],'limit':100},ttl=86400,background=background)['data']
        def same(side,row):
            name=ALIASES.get(teams[side]['name'],teams[side]['name'])
            return canonical(name)==canonical(row.get('name')) or bool(teams[side].get('short') and str(teams[side]['short']).upper()==str(row.get('short_name') or '').upper())
        found=[row for row in rows if same('home',row.get('home') or {}) and same('away',row.get('away') or {})
               and (row.get('kickoff_utc') or '')[:10]==match['kickoff'][:10]]
        if len(found)!=1:raise Unavailable('This fixture is not covered by BigBallsData for the matching teams and date')
        return found[0]

    def details(self, match, teams, phase='final', background=False):
        fixture=self.fixture(match,teams,background);ident=fixture['id']
        values={};errors=[]
        paths={'lineups':f'/v1/stored/matches/{ident}/lineups','statistics':f'/v1/matches/{ident}/statistics',
               'stats':f'/v1/stored/matches/{ident}/stats','events':f'/v1/matches/{ident}/events'}
        wanted=('lineups',) if phase=='prematch' else ('events','statistics') if phase=='halftime' and background else ('lineups','events','statistics') if phase=='halftime' else (('events',) if background else ('lineups','events')) if phase.startswith('live:') else ('lineups','statistics','stats','events')
        for field in wanted:
            try:values[field]=self.get(paths[field],ttl=7*86400 if phase=='final' else 6*3600 if field=='lineups' else 600,phase=phase if field=='events' else 'final' if phase=='final' else 'prematch',background=background)
            except Unavailable as error:errors.append(str(error))
        if not values and errors:raise Unavailable(errors[0])
        result=normalize_details(values,match,fixture,self.clock())
        if errors:result['source']+=' · some fields unavailable'
        return result

    def transfer_cache_key(self, team_id):
        now=datetime.fromtimestamp(self.clock(),timezone.utc)
        return 'squad-transfers:'+team_id+':'+str(now.year if now.month>=7 else now.year-1)

    def cached_transfers(self, team_id):
        return self.cached(self.transfer_cache_key(team_id))

    def transfers(self, team_id, team):
        saved=self.cached_transfers(team_id)
        if saved is not None:return saved
        league=LEAGUES.get((team.get('league') or '').rsplit(':',1)[-1])
        if not league:raise Unavailable('No current squad mapping for transfer records')
        rows=self.get('/v1/teams',{'league':league,'sport':'football','limit':100},ttl=30*86400)['data']
        name=ALIASES.get(team['name'],team['name'])
        matched=[r for r in rows if canonical(r.get('name'))==canonical(name)]
        if len(matched)!=1:raise Unavailable('Club transfer coverage is unavailable')
        squad=self.get('/v1/players',{'teamId':matched[0]['id'],'sport':'football','limit':50},ttl=7*86400)['data']
        now=datetime.fromtimestamp(self.clock(),timezone.utc)
        start=f"{now.year if now.month>=7 else now.year-1}-07-01"
        moves=[]
        for player in squad[:30]:
            ident=player.get('id')
            if not ident:continue
            history=self.get('/v1/players/'+ident+'/transfers',ttl=7*86400)['data']
            if isinstance(history,dict):history=history.get('transfers',[])
            for move in history or []:
                date=move.get('date') or ''
                if start<=date<=now.date().isoformat():
                    moves.append({'player':player.get('name'),'date':date,'type':move.get('type'),
                        'from':move.get('from_club'),'to':move.get('to_club')})
        moves=sorted(moves,key=lambda m:m.get('date') or '',reverse=True)[:20]
        self.put(self.transfer_cache_key(team_id),moves,7*86400)
        return moves


def normalize_details(values, match, fixture, fetched):
    result={'lineups':{},'players':{},'events':[],'team_stats':{},'source':'BigBallsData · supplied match data','updated_at':fetched}
    def pid(value):return 'bigballs:player:'+str(value) if value else None
    lineups=values.get('lineups',{});lineup_data=lineups.get('data') or {};formations=lineups.get('meta',{}).get('formation') or {}
    for side in ('home','away'):
        lineup={'formation':formations.get(side),'starters':[],'substitutes':[]}
        for item in lineup_data.get(side) or []:
            ident=pid(item.get('player_id'))
            if not ident or not item.get('name'):continue
            player={'id':ident,'name':item['name'],'position':item.get('position'),'number':item.get('jersey_number'),'stats':{}}
            result['players'][ident]=player
            target='starters' if item.get('starter') is True else 'substitutes'
            lineup[target].append({'id':ident})
        if lineup['starters'] or lineup['substitutes']:result['lineups'][side]=lineup
    statistics=values.get('statistics',{}).get('data') or {}
    for side in ('home','away'):
        for field,value in (statistics.get(side) or {}).items():
            if field in ('team_id','team_name') or field.endswith('_as_of') or value is None:continue
            if isinstance(value,(int,float,str)):
                result['team_stats'].setdefault(field.replace('_',' ').title(),{'home':None,'away':None})[side]=value
    stats=values.get('stats',{}).get('data') or {}
    for item in stats.get('players') or []:
        ident=pid(item.get('id'))
        if not ident or not item.get('name'):continue
        player=result['players'].setdefault(ident,{'id':ident,'name':item['name'],'number':item.get('jersey_number'),'position':item.get('position'),'stats':{}})
        for field,stat in (item.get('stats') or {}).items():
            if len(player['stats'])>=32:break
            if not isinstance(stat,dict) or stat.get('value') in (None,''):continue
            value=stat['value'];label=stat.get('label') or field.replace('_',' ').title()
            if field=='rating':label='Rating'
            player['stats'][label]=value
    for index,event in enumerate(values.get('events',{}).get('data') or []):
        typ=event.get('event_type') or '';detail=event.get('event_detail') or typ
        kind='goal' if typ.lower()=='goal' else 'substitution' if typ.lower() in ('subst','substitution') else 'red' if event.get('card_class')=='straight_red' else 'second_yellow' if event.get('card_class')=='second_yellow' else 'yellow' if typ.lower()=='card' else 'other'
        side=next((s for s in ('home','away') if event.get('team_id') and event['team_id']==(fixture.get(s) or {}).get('id')),None)
        if not side and event.get('team'):
            name=ALIASES.get(event['team'],event['team'])
            side=next((s for s in ('home','away') if canonical(name)==canonical((fixture.get(s) or {}).get('name'))),None)
        if not side:
            side=next((s for s,lineup in result['lineups'].items() if any(p['id']==pid(event.get('player_id')) for p in lineup['starters']+lineup['substitutes'])),None)
            if side and 'own' in detail.lower():side='away' if side=='home' else 'home'
        result['events'].append({'id':f"bigballs:{fixture['id']}:{event.get('sequence_number',index)}",'kind':kind,'minute':event.get('elapsed'),
            'added_time':event.get('elapsed_extra'),'player':event.get('player_name'),'player_id':pid(event.get('player_id')),
            'assist_id':pid(event.get('assist_player_id') or event.get('assist_id')),'assist':event.get('assist_name'),
            'team':match.get(side) if side else None,'detail':detail,'text':detail+(' · '+event['player_name'] if event.get('player_name') else '')+(' · assist '+event['assist_name'] if event.get('assist_name') else ''),'genuine':False})
    for player in result['players'].values():
        preferred = ['Minutes','Rating','Saves','Passes','Pass Accuracy'] if str(player.get('position','')).upper() in ('G','GK','GOALKEEPER') else ['Minutes','Rating','Goals','Assists','Shots','Shots On Target','Passes','Pass Accuracy','Dribbles','Tackles']
        player['stats'] = dict(sorted(player['stats'].items(), key=lambda pair:(preferred.index(pair[0]) if pair[0] in preferred else len(preferred),pair[0])))
    result=normalize(result)
    return result
