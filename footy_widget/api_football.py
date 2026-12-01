"""API-Football v3: shared persistent budgets, cached resources and strict fixture matching."""
import hashlib
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .details import normalize
from .enrichment import key, ALIASES

BASE = 'https://v3.football.api-sports.io'
LEAGUES = {'2021':39, '2014':140, '2001':2}
TEAMS = {'57':42, '61':49, '64':40, '66':33, '65':50, '81':529, '78':530}


class Unavailable(ValueError):
    pass


class Client:
    def __init__(self, token, directory, clock=time.time, opener=urlopen, cache_name="api-football.sqlite3", day_limit=100, minute_limit=10, reserve=10):
        self.token, self.clock, self.opener = token, clock, opener
        self.day_limit, self.minute_limit, self.reserve = day_limit, minute_limit, reserve
        self.path = Path(directory)/cache_name
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS cache (id TEXT PRIMARY KEY, value TEXT, expires REAL)')
            db.execute('CREATE TABLE IF NOT EXISTS budget (day TEXT PRIMARY KEY, count INTEGER, minute INTEGER, burst INTEGER, blocked REAL)')

    def db(self):
        return sqlite3.connect(self.path, timeout=5)

    def cached(self, ident):
        with self.db() as db: row = db.execute('SELECT value,expires FROM cache WHERE id=?',(ident,)).fetchone()
        return json.loads(row[0]) if row and row[1] > self.clock() else None

    def put(self, ident, value, ttl):
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO cache VALUES (?,?,?)',(ident,json.dumps(value),self.clock()+ttl))
            db.execute('DELETE FROM cache WHERE expires < ?', (self.clock()-86400,))

    def charge(self, background=False):
        now = self.clock(); day = datetime.fromtimestamp(now,timezone.utc).strftime('%Y-%m-%d'); minute = int(now//60)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT OR IGNORE INTO budget VALUES (?,0,?,0,0)',(day,minute))
            count, old_minute, burst, blocked = db.execute('SELECT count,minute,burst,blocked FROM budget WHERE day=?',(day,)).fetchone()
            burst = burst if old_minute == minute else 0
            if now < blocked or count >= (self.day_limit-self.reserve if background else self.day_limit) or burst >= self.minute_limit:
                raise Unavailable('API-Football allowance reached; cached data is kept')
            db.execute('UPDATE budget SET count=count+1,minute=?,burst=?,blocked=? WHERE day=?',(minute,burst+1,blocked,day))

    def get(self, endpoint, params=None, *, ttl=7*86400, phase='static', background=False):
        if not self.token: raise Unavailable('Add API_FOOTBALL_API_KEY for extra match data')
        params = params or {}
        path = endpoint+'?'+urlencode(sorted(params.items()))
        identity = phase+':'+path
        saved = self.cached(identity)
        if saved is not None:
            if isinstance(saved,dict) and '_error' in saved: raise Unavailable(saved['_error'])
            return saved
        season = params.get('season')
        restriction = self.cached('season:'+str(season)) if season is not None else None
        if restriction: raise Unavailable(restriction['_error'])
        self.charge(background)
        try:
            with self.opener(Request(BASE+path,headers={'x-apisports-key':self.token, 'User-Agent':'FootyWidget/0.6'}),timeout=10) as response:
                raw = response.read(2_000_001)
                remaining = response.headers.get('x-ratelimit-requests-remaining')
            if len(raw)>2_000_000: raise Unavailable('API-Football response too large')
            payload = json.loads(raw)
            errors = payload.get('errors')
            if errors:
                # Whitelist known reasons; never expose raw provider responses or keys.
                text = str(errors).lower()
                message = ('API-Football free plan does not include this season' if 'season' in text and 'plan' in text else
                           'API-Football free plan does not include this date' if 'date' in text and 'plan' in text else
                           'API-Football access or request limit unavailable')
                self.put(identity,{'_error':message},86400 if 'plan' in text else 60)
                if season is not None and 'season' in text and 'plan' in text: self.put('season:'+str(season),{'_error':message},86400)
                raise Unavailable(message)
            rows = payload.get('response')
            if not isinstance(rows,list): raise Unavailable('Unsupported API-Football response')
            self.put(identity,rows,ttl if rows else min(ttl,300))
            if remaining is not None:
                try:
                    day=datetime.fromtimestamp(self.clock(),timezone.utc).strftime('%Y-%m-%d')
                    with self.db() as db: db.execute('UPDATE budget SET count=MAX(count,?) WHERE day=?',(100-max(0,min(100,int(remaining))),day))
                except (ValueError,TypeError): pass
            return rows
        except HTTPError as error:
            message = 'API-Football request limit reached' if error.code==429 else 'API-Football access unavailable'
            self.put(identity,{'_error':message},60 if error.code==429 else 3600)
            raise Unavailable(message) from None
        except (OSError, json.JSONDecodeError):
            self.put(identity,{'_error':'API-Football network unavailable'},60)
            raise Unavailable('API-Football network unavailable') from None

    def fixture(self, match, teams, background=False):
        league = LEAGUES.get(match['league'].rsplit(':',1)[-1])
        if not league or not match.get('kickoff'): raise Unavailable('Competition mapping unavailable for extra data')
        date = datetime.fromisoformat(match['kickoff'].replace('Z','+00:00'))
        season = date.year if date.month >= 7 else date.year-1
        rows = self.get('/fixtures',{'league':league,'season':season,'date':date.date().isoformat()}, background=background)
        def same(side, value):
            ident = TEAMS.get(match[side].rsplit(':',1)[-1])
            if ident: return ident == value.get('id')
            name = ALIASES.get(teams[side]['name'], teams[side]['name'])
            return key(name) == key(value.get('name'))
        found = [r for r in rows if same('home',r.get('teams',{}).get('home',{})) and same('away',r.get('teams',{}).get('away',{}))
                 and (r.get('fixture',{}).get('date') or '')[:10] == date.date().isoformat()]
        if len(found)!=1: raise Unavailable('No matching fixture supplied by API-Football')
        return found[0]['fixture']['id']

    def details(self, match, teams, phase='final', background=False):
        fixture = self.fixture(match,teams,background)
        fields = ('lineups',) if phase=='prematch' else ('statistics','events') if phase=='halftime' else ('lineups','statistics','events','players')
        values, errors = {}, []
        for field in fields:
            try:
                values[field] = self.get('/fixtures/'+field, {'fixture':fixture}, phase=('prematch' if phase=='prematch' else 'final') if field=='lineups' else phase,
                    ttl=7*86400 if phase=='final' else 6*3600, background=background)
            except Unavailable as error:
                errors.append(str(error))
        if not any(values.values()) and errors: raise Unavailable(errors[0])
        result = normalize_details(values,match,teams,self.clock())
        if errors: result['source'] = 'API-Football · some details unavailable'
        return result

    def transfers(self, team_id, team):
        ident = TEAMS.get(team_id.rsplit(':',1)[-1])
        if not ident:
            name = ALIASES.get(team['name'],team['name'])
            rows = self.get('/teams',{'search':name},ttl=30*86400)
            matches = [r['team']['id'] for r in rows if key(r.get('team',{}).get('name'))==key(name)]
            if len(matches)!=1: raise Unavailable('Team mapping unavailable for transfers')
            ident=matches[0]
        rows=self.get('/transfers',{'team':ident},ttl=7*86400)
        moves=[]
        for player in rows:
            for move in player.get('transfers') or []:
                moves.append({'player':(player.get('player') or {}).get('name'),'date':move.get('date'),
                    'type':move.get('type'),'from':((move.get('teams') or {}).get('out') or {}).get('name'),
                    'to':((move.get('teams') or {}).get('in') or {}).get('name')})
        return sorted(moves,key=lambda m:m.get('date') or '',reverse=True)[:20]


def normalize_details(values, match, teams, fetched):
    result={'lineups':{},'players':{},'events':[],'team_stats':{},'source':'API-Football','updated_at':fetched}
    def side_of(row):
        ident=(row.get('team') or {}).get('id')
        for side in ('home','away'):
            if TEAMS.get(match[side].rsplit(':',1)[-1]) == ident: return side
            if key((row.get('team') or {}).get('name'))==key(ALIASES.get(teams[side]['name'],teams[side]['name'])): return side
        return None
    def player_id(value): return 'api-football:player:'+str(value) if value is not None else None
    for row in values.get('lineups',[]):
        side=side_of(row)
        if not side: continue
        lineup={'formation':row.get('formation'),'starters':[],'substitutes':[]}
        for field,target in (('startXI','starters'),('substitutes','substitutes')):
            for item in row.get(field) or []:
                player=item.get('player') or {}; ident=player_id(player.get('id'))
                if not ident: continue
                result['players'][ident]={'id':ident,'name':player.get('name') or 'Unknown player','number':player.get('number'),'position':player.get('pos'),'stats':{}}
                lineup[target].append({'id':ident})
        if lineup['starters'] or lineup['substitutes']:result['lineups'][side]=lineup
    for row in values.get('statistics',[]):
        side=side_of(row)
        if not side: continue
        for stat in (row.get('statistics') or [])[:32]:
            if stat.get('type'):result['team_stats'].setdefault(stat['type'],{'home':None,'away':None})[side]=stat.get('value')
    for row in values.get('players',[]):
        if not side_of(row):continue
        for item in row.get('players') or []:
            player=item.get('player') or {}; ident=player_id(player.get('id'))
            if not ident:continue
            entry=result['players'].setdefault(ident,{'id':ident,'name':player.get('name') or 'Unknown player','stats':{}})
            stats=(item.get('statistics') or [{}])[0]
            for group, fields in {'games':['minutes','rating'],'shots':['total','on'],'goals':['total','assists','saves'],'passes':['total','key','accuracy'],'tackles':['total','blocks','interceptions'],'duels':['total','won'],'dribbles':['attempts','success'],'fouls':['drawn','committed']}.items():
                for field in fields:
                    value=(stats.get(group) or {}).get(field)
                    if value is not None:entry['stats'][('Rating' if field=='rating' else group.title()+' '+field.replace('_',' '))]=value
    for index,row in enumerate(values.get('events',[])):
        side=side_of(row)
        if not side:continue
        detail=row.get('detail') or ''; typ=row.get('type'); player=row.get('player') or {}; assist=row.get('assist') or {}; moment=row.get('time') or {}
        kind={'Goal':'goal','Card':'red' if 'Red' in detail else 'second_yellow' if 'Second Yellow' in detail else 'yellow','subst':'substitution','Var':'correction'}.get(typ,'other')
        result['events'].append({'id':f"api-football:{match['id']}:{index}",'kind':kind,'minute':moment.get('elapsed'),'added_time':moment.get('extra'),
            'player':player.get('name'),'player_id':player_id(player.get('id')),'team':match[side],'detail':detail,
            'text':detail+(' · '+player['name'] if player.get('name') else '')+(' → '+assist['name'] if typ=='subst' and assist.get('name') else ''),
            'player_out':player_id(player.get('id')) if typ=='subst' else None,'player_in':player_id(assist.get('id')) if typ=='subst' else None,'genuine':False})
    return normalize(result)
