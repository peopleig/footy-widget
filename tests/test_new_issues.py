import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from footy_widget.domain import Engine
from footy_widget.presentation import ordinal, standing_lines, goal_rows
from footy_widget.media import import_background, image_mode
from footy_widget.bigballs import Client
from footy_widget.enrichment import Enrichment


class NewIssuesTests(unittest.TestCase):
    def test_standings_only_include_the_club_current_cup_rows(self):
        state={'teams':{'club':{'league':'league:pl','position':19}},'leagues':{'league:pl':'Premier League','competition:2001':'Champions League'},
               'table_groups':{'cl':{'league':'competition:2001','type':'TOTAL'}},'tables':{'cl':[{'id':'other','position':1}]}}
        self.assertEqual(standing_lines(state,'club'),['19th · Premier League'])
        state['tables']['cl'].append({'id':'club','position':7})
        self.assertEqual(standing_lines(state,'club'),['19th · Premier League','7th · Champions League'])
        self.assertEqual([ordinal(i) for i in (1,2,3,11,12,13,21)],['1st','2nd','3rd','11th','12th','13th','21st'])

    def test_goals_use_match_assist_number_added_time_and_penalty_marker(self):
        details={'players':{'a':{'number':11}},'events':[
            {'kind':'goal','team':'home','player':'Calum Wilson','minute':19,'assist_id':'a','detail':'Normal Goal'},
            {'kind':'goal','team':'home','player':'Keeper','minute':90,'added_time':1,'detail':'Penalty'},
            {'kind':'goal','team':'away','player':'Other','minute':1},
            {'kind':'goal','team':'home','player':'Removed','removed':True}]}
        self.assertEqual(goal_rows(details,'home'),["Calum Wilson 19' (Ast. #11)","Keeper 90+1' (P)"])
        self.assertNotIn('Normal Goal',' '.join(goal_rows(details,'home')))

    def test_transfer_cache_is_persistent_seven_days_without_fetching_state(self):
        with tempfile.TemporaryDirectory() as directory:
            now=[1800000000]
            first=Client('test',directory,clock=lambda:now[0])
            moves=[{'player':'Test','date':'2026-12-01'}]
            first.put(first.transfer_cache_key('club'),moves,7*86400)
            client=Client('test',directory,clock=lambda:now[0])
            manager=Enrichment.__new__(Enrichment);manager.api=client
            manager.engine=Engine();self.addCleanup(manager.engine.store.close)
            manager.engine.teams['club']={'name':'Test'}
            manager.submit=lambda *args: self.fail('Cache hit queued a fetch')
            manager.request_club('club')
            self.assertEqual(manager.engine.club_info['club'],{'status':'','transfers':moves})
            now[0]+=7*86400-1;self.assertEqual(client.cached_transfers('club'),moves)
            now[0]+=2;self.assertIsNone(client.cached_transfers('club'))

    def test_imported_image_modes_persist_and_missing_files_fall_back(self):
        import gi
        gi.require_version('GdkPixbuf','2.0')
        from gi.repository import GdkPixbuf
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ',{'XDG_CACHE_HOME':directory}):
            source=Path(directory)/'small.png';image=GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB,False,8,16,16);image.fill(0xff0000ff);image.savev(str(source),'png',[],[])
            path=str(Path(directory)/'state.db');e=Engine(path)
            ident=e.widgets[0]['id'];e.command({'action':'update_widget','id':ident,'values':{'text_color':'#102030'}});e.command({'action':'set_widget_image','id':ident,'path':str(source)})
            item=e.widgets[0];self.assertEqual(item['image_width'],16);self.assertEqual(image_mode(item),'stretch')
            e.command({'action':'update_widget','id':ident,'values':{'image_fit':'cover'}});self.assertEqual(image_mode(e.widgets[0]),'cover')
            e.store.close();e=Engine(path);self.assertEqual(e.widgets[0]['background_image'],item['background_image']);self.assertEqual(e.widgets[0]['text_color'],'#102030');e.store.close()
            Path(item['background_image']).unlink();e=Engine(path);self.assertIsNone(e.widgets[0]['background_image']);e.store.close()

    def test_background_paths_cannot_be_injected_via_widget_updates(self):
        e=Engine();self.addCleanup(e.store.close)
        with self.assertRaises(ValueError):e.command({'action':'update_widget','id':e.widgets[0]['id'],'values':{'background_image':'/etc/passwd'}})
        with self.assertRaises(ValueError):e.command({'action':'set_widget_image','id':e.widgets[0]['id'],'path':'/etc/passwd'})

    def test_text_icon_color_persists_validates_and_can_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/'state.db');e=Engine(path)
            ident=e.widgets[0]['id'];self.assertIsNone(e.widgets[0]['text_color'])
            e.command({'action':'update_widget','id':ident,'values':{'text_color':'#123456'}})
            e.store.close();e=Engine(path)
            self.assertEqual(e.widgets[0]['text_color'],'#123456')
            for invalid in ('red','#123','url(file:///etc/passwd)',42):
                with self.assertRaises(ValueError):e.command({'action':'update_widget','id':ident,'values':{'text_color':invalid}})
            e.command({'action':'update_widget','id':ident,'values':{'text_color':None}})
            self.assertIsNone(e.widgets[0]['text_color']);e.store.close()
