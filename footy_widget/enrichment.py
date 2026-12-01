"""Cached artwork and on-open TheSportsDB v1 details; never blocks the main loop."""
import copy
import hashlib
import json
import os
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from .details import empty, normalize

BASE = 'https://www.thesportsdb.com/api/v1/json/123/'
ALIASES = {'Man United': 'Manchester United', 'Man City': 'Manchester City',
           'Spurs': 'Tottenham Hotspur', 'Wolves': 'Wolverhampton Wanderers',
           'Brighton Hove': 'Brighton', 'Atlético': 'Atletico Madrid',
           'Barcelona': 'Barcelona', 'Barça': 'Barcelona',
           'Deportivo': 'Deportivo La Coruna', 'Athletic Club': 'Athletic Bilbao', 'Athletic': 'Athletic Bilbao'}


def key(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value or '').casefold() if c.isalnum() and not unicodedata.combining(c))


def supplemental_details(lineup, timeline, event, fetched):
    result = empty()
    result['source'] = 'TheSportsDB · partial free-plan data'
    result['updated_at'] = fetched
    result.pop('capabilities')
    for row in (lineup.get('lineup') or [])[:80]:
        if str(row.get('idEvent')) != str(event['idEvent']) or not row.get('idPlayer'):
            continue
        side = 'home' if row.get('strHome') == 'Yes' else 'away' if row.get('strHome') == 'No' else None
        if not side or str(row.get('idTeam')) != str(event.get('idHomeTeam' if side == 'home' else 'idAwayTeam')):
            continue
        ident = 'thesportsdb:player:' + str(row['idPlayer'])
        result['players'][ident] = {'id': ident, 'name': row.get('strPlayer') or 'Unknown player',
            'number': row.get('intSquadNumber'), 'position': row.get('strPosition'), 'stats': {}}
        side_data = result['lineups'].setdefault(side, {'formation': None, 'starters': [], 'substitutes': []})
        side_data['substitutes' if row.get('strSubstitute') == 'Yes' else 'starters'].append({'id': ident})
    for row in (timeline.get('timeline') or [])[:200]:
        if str(row.get('idEvent')) != str(event['idEvent']):
            continue
        kind = {'Goal': 'goal', 'Card': 'yellow', 'Substitution': 'substitution'}.get(row.get('strTimeline'))
        if not kind:
            continue
        if 'Red' in (row.get('strTimelineDetail') or ''):
            kind = 'red'
        minute = row.get('intTime')
        result['events'].append({'id': 'thesportsdb:event:' + str(row.get('idTimeline')), 'kind': kind,
            'minute': int(minute) if str(minute).isdigit() else None, 'player': row.get('strPlayer'),
            'player_id': 'thesportsdb:player:' + str(row['idPlayer']) if row.get('idPlayer') else None,
            'team': event.get('_home' if row.get('strHome') == 'Yes' else '_away'),
            'detail': row.get('strTimelineDetail'), 'genuine': False})
    return normalize(result)


def merge_details(primary, supplement):
    """A partial secondary feed fills gaps without replacing a fuller primary feed."""
    result = copy.deepcopy(primary)
    used = False
    for field in ('lineups', 'events', 'team_stats'):
        if not result.get(field) and supplement.get(field):
            result[field] = copy.deepcopy(supplement[field])
            used = True
    if not primary.get('lineups'):
        result['players'] = copy.deepcopy(supplement.get('players', {}))
    result.pop('capabilities', None)
    if used:
        result['source'] = supplement['source']
        result['updated_at'] = supplement.get('updated_at')
    return normalize(result)


class Enrichment:
    def __init__(self, engine, publish, cache_dir=None):
        self.engine, self.publish = engine, publish
        self.directory = Path(cache_dir or Path(os.environ.get('XDG_CACHE_HOME', Path.home()/'.cache'))/'footy-widget'/'enrichment')
        self.directory.mkdir(parents=True, exist_ok=True)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='footy-artwork')
        self.pending = set()
        self.closed = False
        self.last_request = 0
        self.cancel = threading.Event()
        self.supplements = {}
        self.badge_attempts = {}
        self.auto_seen = set()
        from .bigballs import Client
        self.api = Client(os.environ['BIG_BALLS_DATA_API_KEY'], self.directory) if os.environ.get('BIG_BALLS_DATA_API_KEY') else None

    def read(self, url, ttl=86400, image=False):
        path = self.directory / (hashlib.sha256(url.encode()).hexdigest() + ('.png' if image else '.json'))
        if path.exists() and time.time() - path.stat().st_mtime < ttl:
            return str(path) if image else json.loads(path.read_text())
        # One shared worker and at most 28 requests/minute, separate from football-data quota.
        if self.cancel.wait(max(0, 2.2 - (time.monotonic() - self.last_request))):
            raise RuntimeError('Stopped')
        self.last_request = time.monotonic()
        with urlopen(Request(url, headers={'User-Agent': 'FootyWidget/0.6 personal desktop app'}), timeout=8) as response:
            body = response.read(2_000_001)
        if len(body) > 2_000_000:
            raise ValueError('Response too large')
        value = body if image else json.loads(body)
        if image and not body.startswith(b'\x89PNG\r\n\x1a\n'):
            import gi
            gi.require_version('GdkPixbuf','2.0')
            from gi.repository import GdkPixbuf
            loader=GdkPixbuf.PixbufLoader.new();loader.set_size(128,128);loader.write(body);loader.close()
            picture=loader.get_pixbuf()
            if not picture:raise ValueError('Unsupported club artwork')
            unused,body=picture.save_to_bufferv('png',[],[])
        temp = path.with_suffix('.tmp')
        temp.write_bytes(body)
        temp.replace(path)
        return str(path) if image else value

    def get(self, endpoint, ttl=86400, **params):
        return self.read(BASE + endpoint + '.php?' + urlencode(params), ttl=ttl)

    def team(self, value):
        name = ALIASES.get(value['name'], value['name'])
        rows = self.get('searchteams', ttl=30*86400, t=name).get('teams') or []
        for row in rows:
            names = [row.get('strTeam'), *(row.get('strAlternate') or '').split(';')]
            from .bigballs import canonical
            if row.get('strSport') == 'Soccer' and canonical(name) in {canonical(n) for n in names}:
                return row
        return None

    def submit(self, identity, work, apply):
        if self.closed or identity in self.pending:
            return
        self.pending.add(identity)
        def finished(future):
            from gi.repository import GLib
            def deliver():
                self.pending.discard(identity)
                if not self.closed:
                    try:
                        apply(future.result())
                    except Exception:
                        pass  # Keep the primary feed and cached artwork on a lookup failure.
                return False
            GLib.idle_add(deliver)
        self.pool.submit(work).add_done_callback(finished)

    def badges(self, extra_teams=()):
        if not self.engine.tracking_enabled:
            return
        for ident in {w['team'] for w in self.engine.widgets} | set(extra_teams):
            if time.time() - self.badge_attempts.get(ident, 0) < 900:
                continue
            self.badge_attempts[ident] = time.time()
            team = copy.deepcopy(self.engine.teams[ident])
            if team.get('badge_path') and Path(team['badge_path']).is_file():
                continue
            def fetch(value=team):
                url=value.get('crest_url')
                if url and urlparse(url).scheme=='https':
                    try:return self.read(url,ttl=30*86400,image=True)
                    except Exception:pass
                row=self.team(value)
                url=(row or {}).get('strBadge') or (row or {}).get('strTeamBadge')
                if not url or urlparse(url).scheme!='https':return None
                return self.read(url,ttl=30*86400,image=True)
            def apply(path, club=ident):
                if path:
                    self.engine.teams[club]['badge_path'] = path
                    self.engine.revision += 1
                    self.publish(self.engine.snapshot())
            self.submit('badge:' + ident, fetch, apply)

    def request_detail(self, fixture_id):
        match = self.engine.fixture(fixture_id)
        if not match:
            return
        self.badges((match['home'],match['away']))
        if self.api:
            from datetime import datetime
            age = self.engine.clock()-datetime.fromisoformat(match['kickoff'].replace('Z','+00:00')).timestamp()
            phase = 'final' if match['status'] == 'FINISHED' else 'halftime' if match['status'] == 'HALFTIME' else 'live:'+str(max(0,int(age//600))) if match['status'] in ('LIVE','EXTRA_TIME','PENALTIES') else 'prematch'
            self.request_api(match, phase, background=False)
            return
        match = copy.deepcopy(match)
        teams = copy.deepcopy({side:self.engine.teams[match[side]] for side in ('home','away')})
        def fetch():
            home, away = self.team(teams['home']), self.team(teams['away'])
            if not home or not away:
                return None
            day = (match.get('kickoff') or '')[:10]
            events = self.get('searchevents', e=home['strTeam'] + '_vs_' + away['strTeam'], d=day).get('event') or []
            event = next((e for e in events if str(e.get('idHomeTeam')) == str(home['idTeam'])
                and str(e.get('idAwayTeam')) == str(away['idTeam']) and e.get('dateEvent') == day), None)
            if not event:
                return None
            event.update(_home=match['home'], _away=match['away'])
            ident = event['idEvent']
            ttl = 7*86400 if match['status'] == 'FINISHED' else 300
            return supplemental_details(self.get('lookuplineup', ttl=ttl, id=ident), self.get('lookuptimeline', ttl=ttl, id=ident), event, time.time())
        def apply(details):
            if details:
                self.supplements[fixture_id] = details
                self.engine.revision += 1
                self.engine.details[fixture_id] = merge_details(self.engine.details.get(fixture_id, empty()), details)
                self.trim_details()
                self.publish(self.engine.snapshot())
        self.submit('detail:' + fixture_id, fetch, apply)

    def trim_details(self):
        while len(self.engine.details)>12:
            key=next((k for k in self.engine.details if k not in self.engine.detail_consumers), next(iter(self.engine.details)))
            self.engine.details.pop(key)
        while len(self.supplements)>12:self.supplements.pop(next(iter(self.supplements)))
        while len(self.engine.detail_status)>32:self.engine.detail_status.pop(next(iter(self.engine.detail_status)))

    def request_api(self, match, phase, background=False):
        match = copy.deepcopy(match)
        ident = match['id']
        teams = copy.deepcopy({side:self.engine.teams[match[side]] for side in ('home','away')})
        self.engine.detail_status[ident] = 'Fetching extra match data…'
        def work():
            try:
                return self.api.details(match, teams, phase, background), None
            except Exception as error:
                from .api_football import Unavailable
                return None, str(error) if isinstance(error,Unavailable) else 'Extra match data is temporarily unavailable'
        def apply(result):
            details, error = result
            if details:
                from .details import reconcile
                # This is a requested data view, never a new goal notification.
                merged = merge_details(details, self.supplements.get(ident, self.engine.details.get(ident, empty())))
                self.supplements[ident] = merged
                self.engine.details[ident] = reconcile(merged)
                self.trim_details()
                self.engine.detail_status[ident] = '' if any(merged['capabilities'].values()) else 'No extra data supplied for this fixture'
            else:
                self.engine.detail_status[ident] = error
            self.engine.revision += 1
            self.publish(self.engine.snapshot())
        self.submit('api:'+ident+':'+phase, work, apply)

    def request_club(self, team_id):
        if not self.api:
            self.engine.club_info[team_id] = {'status':'Add BIG_BALLS_DATA_API_KEY for transfer records','transfers':[]}
            return
        cached=getattr(self.api,'cached_transfers',lambda unused:None)(team_id)
        if cached is not None:
            self.engine.club_info[team_id]={'status':'','transfers':cached}
            return
        team = copy.deepcopy(self.engine.teams[team_id])
        self.engine.club_info[team_id] = {'status':'Fetching transfer records…','transfers':[]}
        def work():
            try: return {'status':'','transfers':self.api.transfers(team_id,team)}
            except Exception:
                return {'status':'Transfer records are unavailable on the selected provider or request allowance','transfers':[]}
        def apply(info):
            self.engine.club_info[team_id] = info
            self.engine.revision += 1
            self.publish(self.engine.snapshot())
        self.submit('transfers:'+team_id,work,apply)

    def next_deadline(self):
        if not self.api or not self.engine.tracking_enabled: return None
        from datetime import datetime
        now = self.engine.clock()
        deadlines = []
        for match in self.engine.matches:
            if not any('club:'+match[side] in self.engine.priorities for side in ('home','away')): continue
            if match['status']=='UPCOMING' and match.get('kickoff') and (match['id'],'prematch') not in self.auto_seen:
                due = datetime.fromisoformat(match['kickoff'].replace('Z','+00:00')).timestamp()-900
                if due > now: deadlines.append(due)
            if getattr(self.api,'live_updates',False) and match['status'] in ('LIVE','EXTRA_TIME','PENALTIES') and match.get('kickoff'):
                kickoff=datetime.fromisoformat(match['kickoff'].replace('Z','+00:00')).timestamp()
                if 0 <= now-kickoff <= 6*3600:deadlines.append(kickoff+(int((now-kickoff)//600)+1)*600)
        return min(deadlines) if deadlines else None

    def watch(self):
        if not self.api or not self.engine.tracking_enabled: return
        from datetime import datetime
        now = self.engine.clock()
        for match in self.engine.matches:
            if not any('club:'+match[side] in self.engine.priorities for side in ('home','away')) or not match.get('kickoff'):continue
            age = now - datetime.fromisoformat(match['kickoff'].replace('Z','+00:00')).timestamp()
            phase = 'prematch' if match['status']=='UPCOMING' and -900<=age<0 else 'halftime' if match['status']=='HALFTIME' and 0<=age<=6*3600 else 'final' if match['status']=='FINISHED' and 0<=age<=6*3600 else None
            if getattr(self.api,'live_updates',False) and match['status'] in ('LIVE','EXTRA_TIME','PENALTIES') and 0<=age<=6*3600:phase='live:'+str(int(age//600))
            if phase and (match['id'],phase) not in self.auto_seen:
                self.auto_seen.add((match['id'],phase))
                self.request_api(match,phase,background=True)

    def close(self):
        self.closed = True
        self.cancel.set()
        self.pool.shutdown(wait=False, cancel_futures=True)
