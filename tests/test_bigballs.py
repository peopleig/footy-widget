import json
import tempfile
import unittest
from footy_widget.bigballs import Client, normalize_details, canonical
from footy_widget.domain import Engine
from footy_widget.enrichment import Enrichment
from footy_widget.api_football import Unavailable
from test_updated_issues import Response


class BigBallsTests(unittest.TestCase):
    def test_null_error_envelope_is_success_and_cache_is_shared(self):
        with tempfile.TemporaryDirectory() as directory:
            calls=[]
            def get(req,timeout):
                self.assertEqual(req.get_header('Authorization'),'Bearer test')
                calls.append(req.full_url);return Response({'data':[{'id':'m'}],'error':None,'meta':{}})
            first=Client('test',directory,opener=get)
            self.assertEqual(first.get('/v1/matches')['data'][0]['id'],'m')
            second=Client('test',directory,opener=get)
            second.get('/v1/matches');self.assertEqual(len(calls),1)

    def test_1000_daily_cap_and_background_reservation(self):
        with tempfile.TemporaryDirectory() as directory:
            now=[1800000000];client=Client('test',directory,clock=lambda:now[0])
            for unused in range(900):client.charge(True);now[0]+=7
            with self.assertRaises(Unavailable):client.charge(True)
            for unused in range(100):client.charge();now[0]+=7
            with self.assertRaises(Unavailable):client.charge()

    def test_canonical_club_prefix_does_not_break_fixture_mapping(self):
        self.assertEqual(canonical('RC Deportivo La Coruña'),canonical('Deportivo La Coruna'))
        with tempfile.TemporaryDirectory() as directory:
            client=Client('test',directory)
            client.get=lambda *args,**kwargs:{'data':[{'id':'right','home':{'name':'RC Deportivo La Coruña'},'away':{'name':'Barcelona'},'kickoff_utc':'2026-11-29T15:15:00Z'}]}
            match={'id':'football-data.org:fixture:1','league':'football-data.org:competition:2014','kickoff':'2026-11-29T15:15:00Z'}
            teams={'home':{'name':'Deportivo'},'away':{'name':'Barça'}}
            self.assertEqual(client.fixture(match,teams)['id'],'right')
            teams['away']['name']='Real Madrid'
            with self.assertRaises(Unavailable):client.fixture(match,teams)

    def test_match_ratings_stats_and_goal_identity_remain_fixture_specific(self):
        values={'lineups':{'data':{'home':[{'player_id':'p','name':'Keeper','position':'G','starter':True,'jersey_number':1}],'away':[]},'meta':{'formation':{'home':'4-3-3'}}},
            'stats':{'data':{'players':[{'id':'p','name':'Keeper','stats':{'rating':{'value':'8.2','label':'Rating'},'saves':{'value':'6','label':'Saves'},'minutes':{'value':'90','label':'Minutes'}}}]}},
            'statistics':{'data':{'home':{'shots_on_target':5,'ball_possession':40,'stats_as_of':'2026-12-01'},'away':{'shots_on_target':3,'ball_possession':60}}},
            'events':{'data':[{'event_type':'Goal','player_name':'Keeper','player_id':'p','elapsed':5,'event_detail':'Penalty'}]}}
        details=normalize_details(values,{'id':'m','home':'h','away':'a'},{'id':'bbs'},100)
        self.assertEqual(details['players']['bigballs:player:p']['stats']['Rating'],'8.2')
        self.assertEqual(list(details['players']['bigballs:player:p']['stats'])[:3],['Minutes','Rating','Saves'])
        self.assertEqual(details['events'][0]['team'],'h')
        self.assertNotIn('Stats As Of',details['team_stats'])
        self.assertTrue(all(details['capabilities'].values()))

    def test_live_goal_updates_are_ten_minutes_and_stop_between_games(self):
        now=[1800000000];engine=Engine(clock=lambda:now[0]);self.addCleanup(engine.store.close)
        from datetime import datetime,timezone
        kickoff=now[0]-610;engine.matches[0]['kickoff']=datetime.fromtimestamp(kickoff,timezone.utc).isoformat()
        engine.priorities=['club:ars']
        manager=Enrichment.__new__(Enrichment);manager.api=type('Api',(),{'live_updates':True})();manager.engine=engine;manager.auto_seen=set()
        calls=[];manager.request_api=lambda match,phase,background=False:calls.append(phase)
        manager.watch();manager.watch();self.assertEqual(calls,['live:1'])
        self.assertEqual(manager.next_deadline(),kickoff+1200)
        now[0]=kickoff+1200;manager.watch();self.assertEqual(calls,['live:1','live:2'])
        engine.matches[0]['status']='FINISHED';manager.watch()
        self.assertEqual(calls[-1],'final');self.assertIsNone(manager.next_deadline())
