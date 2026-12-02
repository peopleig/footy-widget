import tempfile
import unittest
from pathlib import Path

from footy_widget.domain import Engine, choose_match
from footy_widget.enrichment import merge_details, supplemental_details
from footy_widget.details import empty
from footy_widget.form import recent_form
from footy_widget.widgets import instance


class IssueFixTests(unittest.TestCase):
    def test_league_priorities_migrate_and_last_club_can_be_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory)/'state.db')
            engine = Engine(path)
            engine._save(priorities=['league:pl', 'club:ars'])
            engine.store.close()
            engine = Engine(path)
            self.assertEqual(engine.priorities, ['club:ars'])
            engine.command({'action':'set_followed', 'order':[]})
            self.assertIsNone(engine.selected)
            engine.store.close()
            engine = Engine(path)
            self.assertEqual(engine.priorities, [])
            self.assertIsNone(engine.selected)
            with self.assertRaises(ValueError):
                engine.command({'action':'set_followed','order':['league:pl']})
            engine.store.close()

    def test_grid_position_and_color_are_independent_and_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory)/'state.db')
            engine = Engine(path)
            first, second = engine.widgets[:2]
            engine.command({'action':'update_widget','id':first['id'],'values':{'color':'#123456'}})
            self.assertEqual(engine.widgets[0]['color'],'#123456')
            self.assertEqual(engine.widgets[1]['color'],'#000000')
            with self.assertRaises(ValueError):
                engine.command({'action':'update_widget','id':first['id'],'values':{'x':1}})
            engine.command({'action':'set_edit_mode','value':True})
            engine.command({'action':'update_widget','id':first['id'],'values':{'x':.75,'y':1/3}})
            engine.store.close()
            restored = Engine(path)
            self.assertEqual(restored.widgets[0]['x'],.75)
            self.assertEqual(restored.widgets[0]['color'],'#123456')
            with self.assertRaises(ValueError):
                restored.command({'action':'update_widget','id':first['id'],'values':{'color':'invalid'}})
            restored.store.close()

    def test_form_is_side_specific_ignores_unplayed_and_keeps_last_five(self):
        matches = [{'id':str(i),'kickoff':f'2026-11-{i+1:02d}', 'home':'a','away':'b',
                    'home_score':i,'away_score':2,'status':'FINISHED'} for i in range(7)]
        matches.append({'id':'unknown','kickoff':'2026-12-01','home':'a','away':'b',
                        'home_score':None,'away_score':None,'status':'FINISHED'})
        forms = recent_form(matches, ['a','b'])
        self.assertEqual(forms, {'a':'DWWWW','b':'DLLLL'})

    def test_overlapping_result_windows_do_not_erase_or_duplicate_form(self):
        engine = Engine(provider='football-data.org')
        self.addCleanup(engine.store.close)
        home, away = list(engine.teams)[:2]
        first = {'id':'one','kickoff':'2026-11-20','home':home,'away':away,
                 'home_score':1,'away_score':0,'status':'FINISHED'}
        second = {**first, 'id':'two', 'kickoff':'2026-11-27','home_score':0,'away_score':2}
        engine.apply_real({'form_matches':[first]}, 1)
        engine.apply_real({'form_matches':[first,second]}, 2)
        engine.apply_real({'teams':{home:{'form':'unavailable'}}}, 3)
        self.assertEqual(engine.teams[home]['form'], 'WL')
        self.assertEqual(len(engine.form_matches), 2)

    def test_supplement_only_uses_matching_event_and_labels_partial_data(self):
        event = {'idEvent':'7','idHomeTeam':'1','idAwayTeam':'2','_home':'a','_away':'b'}
        row = {'idEvent':'7','idTeam':'1','idPlayer':'11','strPlayer':'Test Player',
               'strHome':'Yes','strSubstitute':'No','intSquadNumber':'9'}
        details = supplemental_details({'lineup':[row,{**row,'idPlayer':'12','idEvent':'8'}]},
            {'timeline':[{'idEvent':'7','idTimeline':'3','strTimeline':'Goal','strPlayer':'Test Player',
                          'strHome':'Yes','intTime':'23'}]}, event, 100)
        self.assertEqual(len(details['players']), 1)
        self.assertIn('partial',details['source'])
        self.assertTrue(details['capabilities']['lineups'])
        self.assertFalse(details['capabilities']['player_stats'])
        self.assertEqual(details['events'][0]['team'], 'a')
        merged = merge_details(empty(),details)
        self.assertEqual(merged['lineups'],details['lineups'])
        primary = {**details,'source':'Primary full data'}
        self.assertEqual(merge_details(primary,empty())['source'],'Primary full data')
