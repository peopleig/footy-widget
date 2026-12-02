import json
import tempfile
import unittest
from pathlib import Path
from footy_widget.api_football import Client, Unavailable, normalize_details
from footy_widget.domain import Engine
from footy_widget.enrichment import Enrichment
from footy_widget.widgets import instance, place, available


class Response:
    headers={}
    def __init__(self, payload):self.payload=payload
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,size):return json.dumps(self.payload).encode()


class UpdatedIssuesTests(unittest.TestCase):
    def test_install_manifest_excludes_live_user_databases(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('footy_setup',Path(__file__).resolve().parent.parent/'scripts/setup-user.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            prefix=Path(directory);root=prefix/'share/footy-widget';(root/'footy_widget').mkdir(parents=True)
            (root/'footy_widget/app.py').write_text('')
            (root/'football-data.org.sqlite3').write_text('private state')
            (root/'football-data.org.sqlite3.fetch.lock').write_text('')
            paths=module.installed_files(prefix)
            self.assertIn(root/'footy_widget/app.py',paths)
            self.assertNotIn(root/'football-data.org.sqlite3',paths)
            self.assertNotIn(root/'football-data.org.sqlite3.fetch.lock',paths)

    def test_real_enrichment_initializes_with_optional_key_without_network(self):
        from unittest.mock import patch
        import os
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{'BIG_BALLS_DATA_API_KEY':'test-key'}):
            engine=Engine(provider='football-data.org')
            manager=Enrichment(engine,lambda state:None,cache_dir=directory)
            self.assertIsInstance(manager.api,Client)
            self.assertFalse(manager.pending)
            manager.close();engine.store.close()

    def test_margins_and_collision_rejection(self):
        e=Engine();self.addCleanup(e.store.close)
        work={'id':'primary','x':0,'y':32,'width':1280,'height':768,'primary':True}
        for x in (0,1):
            rect=place(instance({'id':'x','team':'ars','x':x,'y':x}),work)
            self.assertGreaterEqual(rect['x'],24);self.assertGreaterEqual(rect['y'],56)
            self.assertLessEqual(rect['x']+rect['width'],1256)
            self.assertLessEqual(rect['y']+rect['height'],776)
        e.command({'action':'set_edit_mode','value':True})
        first,other=e.widgets[:2]
        before=e.snapshot()
        self.assertFalse(available({**first,'x':other['x'],'y':other['y']},e.widgets,[]))
        with self.assertRaisesRegex(ValueError,'overlaps'):
            e.command({'action':'update_widget','id':first['id'],'values':{'x':other['x'],'y':other['y']}})
        self.assertEqual(e.snapshot(),before)

    def test_default_colors_numbering_and_hex_injection(self):
        e=Engine();self.addCleanup(e.store.close)
        self.assertEqual(e.widgets[0]['color'],'#000000')
        self.assertEqual(e.widgets[0]['border_color'],'#ffffff')
        old=e.widgets[0]['number']
        e.command({'action':'duplicate_widget','id':e.widgets[0]['id']})
        self.assertEqual(len({w['number'] for w in e.widgets}),len(e.widgets))
        self.assertEqual(e.widgets[0]['number'],old)
        with self.assertRaises(ValueError):
            e.command({'action':'update_widget','id':e.widgets[0]['id'],'values':{'color':'#000000; color: red'}})

    def test_recent_result_can_open_outside_schedule_window(self):
        e=Engine();self.addCleanup(e.store.close)
        match={**e.matches[0],'id':'older:game','status':'FINISHED','kickoff':'2026-11-01T12:00:00Z'}
        e.form_matches=[match]
        self.assertIn(match,e.snapshot()['matches'])
        calls=[];e.detail_handler=calls.append
        e.command({'action':'request_detail','fixture_id':match['id']})
        self.assertEqual(calls,[match['id']])
        e.command({'action':'open','fixture_id':match['id']})
        self.assertEqual(e.open_request['fixture_id'],match['id'])

    def test_cache_phase_dedup_and_restart_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            now=[1800000000];calls=[]
            def get(request,timeout):calls.append(request.full_url);return Response({'errors':[],'response':[{'ok':True}]})
            client=Client('test',directory,clock=lambda:now[0],opener=get)
            client.get('/fixtures/events',{'fixture':1},phase='halftime')
            client.get('/fixtures/events',{'fixture':1},phase='halftime')
            client.get('/fixtures/events',{'fixture':1},phase='final')
            restarted=Client('test',directory,clock=lambda:now[0],opener=get)
            restarted.get('/fixtures/events',{'fixture':1},phase='final')
            self.assertEqual(len(calls),2)
            with restarted.db() as db:self.assertEqual(db.execute('SELECT count FROM budget').fetchone()[0],2)

    def test_http_200_plan_error_is_not_an_empty_success_or_repeated_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            calls=[]
            def get(request,timeout):calls.append(1);return Response({'errors':{'plan':'Free plans do not have access to this season'},'response':[]})
            client=Client('test',directory,opener=get)
            for day in ('2026-12-01','2026-12-02'):
                with self.assertRaisesRegex(Unavailable,'season'):
                    client.get('/fixtures',{'season':2026,'date':day})
            self.assertEqual(len(calls),1)

    def test_daily_budget_reserves_calls_for_manual_and_resets_utc(self):
        with tempfile.TemporaryDirectory() as directory:
            now=[1800000000];client=Client('test',directory,clock=lambda:now[0])
            for unused in range(90):client.charge(True);now[0]+=7
            with self.assertRaises(Unavailable):client.charge(True)
            for unused in range(10):client.charge();now[0]+=7
            with self.assertRaises(Unavailable):client.charge()
            now[0]+=86400;client.charge()

    def test_live_phase_resources_are_not_continuously_polled(self):
        with tempfile.TemporaryDirectory() as directory:
            client=Client('test',directory)
            client.fixture=lambda *args,**kwargs:123
            calls=[]
            client.get=lambda endpoint,params,**kwargs:(calls.append((endpoint,kwargs['phase'])) or [])
            match={'id':'m','home':'football-data.org:team:57','away':'football-data.org:team:61'}
            teams={'home':{'name':'Arsenal'},'away':{'name':'Chelsea'}}
            client.details(match,teams,'prematch',True)
            self.assertEqual(calls,[('/fixtures/lineups','prematch')])
            calls.clear();client.details(match,teams,'halftime',True)
            self.assertEqual(calls,[('/fixtures/statistics','halftime'),('/fixtures/events','halftime')])
            calls.clear();client.details(match,teams,'final',True)
            self.assertEqual([name for name,phase in calls],['/fixtures/lineups','/fixtures/statistics','/fixtures/events','/fixtures/players'])

    def test_minute_limit_is_shared_persisted_and_recovers(self):
        with tempfile.TemporaryDirectory() as directory:
            now=[1800000000];client=Client('test',directory,clock=lambda:now[0])
            for unused in range(10):client.charge()
            restarted=Client('test',directory,clock=lambda:now[0])
            with self.assertRaises(Unavailable):restarted.charge()
            now[0]+=60;restarted.charge()

    def test_lineup_ratings_scorers_substitutions_and_statistics_normalize(self):
        match={'id':'football-data.org:fixture:1','home':'football-data.org:team:57','away':'football-data.org:team:61'}
        teams={'home':{'name':'Arsenal'},'away':{'name':'Chelsea'}}
        values={'lineups':[{'team':{'id':42},'formation':'4-3-3','startXI':[{'player':{'id':1,'name':'One','number':9,'pos':'F'}}],'substitutes':[{'player':{'id':2,'name':'Two'}}]}],
            'statistics':[{'team':{'id':42},'statistics':[{'type':'Ball Possession','value':'60%'}]},{'team':{'id':49},'statistics':[{'type':'Ball Possession','value':'40%'}]}],
            'players':[{'team':{'id':42},'players':[{'player':{'id':1,'name':'One'},'statistics':[{'games':{'rating':'7.5','minutes':60}}]}]}],
            'events':[{'team':{'id':42},'time':{'elapsed':30},'type':'Goal','detail':'Normal Goal','player':{'id':1,'name':'One'}},
                      {'team':{'id':42},'time':{'elapsed':60},'type':'subst','player':{'id':1,'name':'One'},'assist':{'id':2,'name':'Two'}}]}
        details=normalize_details(values,match,teams,100)
        self.assertEqual(details['players']['api-football:player:1']['stats']['Rating'],'7.5')
        self.assertEqual(details['team_stats']['Ball Possession'],{'home':'60%','away':'40%'})
        self.assertEqual(details['events'][0]['player'],'One')
        self.assertEqual(details['events'][1]['player_in'],'api-football:player:2')
        self.assertTrue(all(details['capabilities'].values()))

    def test_only_followed_fixtures_at_pre_half_and_final_are_automatic(self):
        now=[1800000000];e=Engine(clock=lambda:now[0]);self.addCleanup(e.store.close)
        from datetime import datetime,timezone
        kickoff=now[0]+901
        e.matches[0]['kickoff']=datetime.fromtimestamp(kickoff,timezone.utc).isoformat()
        e.matches[0]['status']='UPCOMING'
        e.priorities=['club:ars']
        manager=Enrichment.__new__(Enrichment);manager.api=object();manager.engine=e;manager.auto_seen=set()
        calls=[];manager.request_api=lambda match,phase,background=False:calls.append((match['id'],phase))
        manager.watch();self.assertFalse(calls);self.assertEqual(manager.next_deadline(),now[0]+1)
        now[0]+=2;manager.watch();manager.watch();self.assertEqual([p for _,p in calls],['prematch'])
        now[0]=kickoff+3000;e.matches[0]['status']='HALFTIME';manager.watch();manager.watch()
        e.matches[0]['status']='FINISHED';manager.watch();manager.watch()
        self.assertEqual([p for _,p in calls],['prematch','halftime','final'])
        e.tracking_enabled=False;manager.auto_seen.clear();manager.watch();self.assertEqual(len(calls),3)
