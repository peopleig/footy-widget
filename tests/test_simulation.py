import copy
import unittest
from footy_widget.domain import Engine
from footy_widget.simulation import prepare, advance, SCHEDULE, MATCH_ID
from footy_widget.presentation import goal_rows


class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.original=Engine(':memory:')
        self.addCleanup(self.original.store.close)
        self.original.teams['ars']['name']='Man United'
        self.original.teams['che']['name']='Brentford'
        self.original.rules['club:ars']='Man United'
        self.snapshot=self.original.snapshot()
        self.demo=Engine(':memory:')
        self.addCleanup(self.demo.store.close)

    def test_disposable_history_and_preferences(self):
        before=copy.deepcopy(self.snapshot)
        prepare(self.demo,self.snapshot)
        for seconds,event in SCHEDULE:advance(self.demo,seconds,event)
        self.assertEqual(self.snapshot,before)
        self.assertEqual(self.original.snapshot(),before)
        self.assertEqual(len(self.original.hub.history),0)
        self.assertEqual(len(self.demo.hub.history),12)
        self.assertFalse(self.demo.real)
        match=self.demo.matches[0]
        self.assertEqual((match['home_score'],match['away_score'],match['status']),(2,1,'FINISHED'))
        goals=goal_rows(self.demo.details[MATCH_ID],match['home'])
        self.assertEqual(len(goals),2)
        self.assertTrue(any('(P)' in row for row in goals))

    def test_selection_widget_identity_and_lineup_events(self):
        prepare(self.demo,self.snapshot)
        self.assertEqual(self.demo.selected,MATCH_ID)
        self.assertEqual(self.demo.priorities[0],'club:ars')
        self.assertEqual(self.demo.widgets,self.snapshot['widgets'])
        for seconds,event in SCHEDULE:
            advance(self.demo,seconds,event)
            if event=='halftime':self.assertEqual(self.demo.matches[0]['status'],'HALFTIME')
        players=self.demo.details[MATCH_ID]['players'].values()
        self.assertTrue(any(p.get('dismissed') for p in players))
        self.assertTrue(any('subbed_in' in p for p in players))

    def test_temporarily_provides_united_card_when_missing(self):
        self.snapshot['widgets']=[]
        prepare(self.demo,self.snapshot)
        self.assertEqual(self.demo.widgets[0]['team'],'ars')
        self.assertEqual(self.snapshot['widgets'],[])
