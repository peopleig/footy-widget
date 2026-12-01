import copy
import unittest
from datetime import datetime, timezone
from footy_widget.domain import Engine
from footy_widget.scheduling import fixture_deadline, watch_window


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.engine=Engine()
        self.addCleanup(self.engine.store.close)
        self.now=1800000000
        self.engine.matches=[copy.deepcopy(self.engine.matches[0])]
        self.match=self.engine.matches[0]
        self.match['status']='UPCOMING'

    def kickoff(self,offset):
        self.match['kickoff']=datetime.fromtimestamp(self.now+offset,timezone.utc).isoformat()

    def test_idle_is_daily_discovery_and_kickoff_has_its_own_wakeup(self):
        self.kickoff(3*86400)
        self.assertEqual(fixture_deadline(self.engine,self.now,self.now),self.now+86400)
        self.kickoff(3600)
        self.assertEqual(fixture_deadline(self.engine,self.now,self.now),self.now+3540)
        self.assertFalse(watch_window(self.engine,self.now)[0])

    def test_live_and_extra_time_poll_every_two_minutes(self):
        for status in ('LIVE','HALFTIME','EXTRA_TIME','PENALTIES'):
            self.match['status']=status
            self.kickoff(-7200)
            self.assertEqual(fixture_deadline(self.engine,self.now,self.now),self.now+120)
            self.assertEqual(fixture_deadline(self.engine,self.now,self.now,slow=True),self.now+480)

    def test_stale_live_flag_does_not_poll_forever(self):
        self.match['status']='LIVE'
        self.kickoff(-7*3600)
        self.assertEqual(fixture_deadline(self.engine,self.now,self.now),self.now+86400)

    def test_unfollowed_non_widget_game_does_not_wake_the_tracker(self):
        self.engine.priorities=['club:bar']
        self.engine.widgets=[]
        self.kickoff(30)
        self.assertFalse(watch_window(self.engine,self.now)[0])
        self.assertEqual(fixture_deadline(self.engine,self.now,self.now),self.now+86400)

    def test_final_window_and_ten_widgets_share_a_single_deadline(self):
        self.match['status']='FINISHED'
        self.kickoff(-7200)
        self.engine.widgets=[{**self.engine.widgets[0],'id':str(i)} for i in range(10)]
        self.assertEqual(fixture_deadline(self.engine,self.now,self.now,final_until=self.now+300),self.now+120)
