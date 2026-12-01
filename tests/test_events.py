import copy
import tempfile
import unittest
from pathlib import Path
from footy_widget.domain import Engine
from footy_widget.events import validate_settings
from footy_widget.replay import run


class EventTests(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000.0
        self.engine = Engine(clock=lambda: self.now)
        self.addCleanup(self.engine.store.close)
        self.hub = self.engine.hub
        self.match = self.engine.matches[0]

    def show(self):
        self.now += .9
        self.hub.tick()
        return self.hub.visible

    def test_goal_identity_revision_and_duplicate(self):
        a = self.engine.emit_event(self.match, "goal", "Goal", identity="provider:event:1")
        b = self.engine.emit_event(self.match, "goal", "Goal", identity="provider:event:1")
        self.assertIsNone(b)
        self.assertEqual(len(self.hub.history), 1)
        self.assertEqual(self.show()["id"], a["id"])
        count = self.hub.open_count
        self.match["home_score"] = 1
        self.engine.emit_event(self.match, "goal", "Goal removed", identity="provider:event:1")
        self.assertEqual(self.hub.visible["kind"], "correction")
        self.assertEqual(self.hub.open_count, count)
        self.assertEqual(self.hub.history[-1]["revision"], 2)

    def test_delayed_unknown_never_claim_fresh_goal(self):
        for scenario, confidence in (("delayed-goal", "delayed"), ("unknown-timing", "unknown")):
            self.hub.clear()
            run(self.engine, scenario)
            event = self.show()
            self.assertEqual(event["confidence"], confidence)
            self.assertEqual(event["presentation"], "summary")

    def test_different_fixture_does_not_react_or_relabel(self):
        self.engine.emit_event(self.engine.matches[1], "goal", "Other fixture")
        self.assertEqual(self.hub.pending, [])
        self.engine.emit_event(self.match, "goal", "Selected fixture")
        visible = self.show()
        self.hub.select(self.engine.matches[1]["id"])
        self.assertEqual(self.hub.visible["fixture_id"], visible["fixture_id"])

    def test_burst_coalesces_and_queue_is_bounded(self):
        run(self.engine, "event-burst")
        self.assertEqual(len(self.hub.pending), 1)
        self.assertEqual(self.hub.pending[0]["count"], 4)
        self.assertEqual(self.show()["presentation"], "summary")
        for unused in range(8):
            self.now += 2.1
            self.engine.emit_event(self.match, "goal", "Burst")
        self.assertLessEqual(len(self.hub.pending), 2)
        self.now += 16
        self.hub.tick()
        self.hub.tick()
        self.assertIsNone(self.hub.visible)
        self.assertEqual(self.hub.pending, [])

    def test_hover_pause_is_bounded_and_dismiss_never_reopens(self):
        self.engine.emit_event(self.match, "goal", "Goal", identity="once")
        event = self.show()
        self.hub.hover(event["id"], True)
        self.now += 10
        self.hub.tick()
        self.assertIsNotNone(self.hub.visible)
        self.now += 6
        self.hub.tick()
        self.assertIsNone(self.hub.visible)
        self.engine.emit_event(self.match, "goal", "Goal", identity="once")
        self.assertEqual(self.hub.pending, [])

    def test_policy_clears_sensitive_cards_and_never_replays_backlog(self):
        self.engine.emit_event(self.match, "goal", "Goal")
        self.show()
        self.hub.configure(locked=True)
        self.assertIsNone(self.hub.visible)
        self.engine.emit_event(self.match, "goal", "Suppressed")
        self.assertEqual(self.hub.pending, [])
        self.hub.configure(locked=False)
        self.assertIsNone(self.hub.visible)
        for context in ("dnd", "suspended", "fullscreen", "overview"):
            self.hub.configure(**{context: True})
            self.engine.emit_event(self.match, "goal", context)
            self.assertEqual(self.hub.pending, [])
            self.hub.configure(**{context: False})

    def test_privacy_mute_categories_and_quiet_hours(self):
        for update in ({"spoiler": True}, {"notifications": False}, {"presentation": True},
                       {"muted_matches": [self.match["id"]]}, {"categories": []}, {"mute_until": self.now + 60},
                       {"quiet_enabled": True, "quiet_start": "00:00", "quiet_end": "23:59"}):
            settings = validate_settings(update)
            self.hub.configure(settings)
            self.engine.emit_event(self.match, "goal", "Suppressed")
            self.assertEqual(self.hub.pending, [], update)
        with self.assertRaises(ValueError):
            validate_settings({"quiet_start": "25:99"})

    def test_free_score_feed_baselines_start_resume_and_correction(self):
        matches = copy.deepcopy(self.engine.matches)
        self.hub.observe_matches(matches, self.engine.selected)
        self.assertEqual(self.hub.pending, [])
        matches[0]["home_score"] += 1
        self.hub.observe_matches(matches, self.engine.selected)
        self.assertEqual(self.show()["kind"], "score_update")
        self.assertEqual(self.hub.visible["confidence"], "unknown")
        matches[0]["home_score"] -= 1
        self.hub.observe_matches(matches, self.engine.selected)
        self.assertEqual(self.hub.visible["kind"], "correction")
        self.hub.baseline()
        matches[0]["home_score"] += 3
        self.hub.observe_matches(matches, self.engine.selected)
        self.assertEqual(self.hub.pending, [])

    def test_persistence_deduplicates_and_restart_never_presents_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "state.sqlite3")
            one = Engine(path, clock=lambda: self.now)
            one.emit_event(one.matches[0], "goal", "Goal", identity="stable")
            epoch = one.hub.epoch
            one.store.close()
            two = Engine(path, clock=lambda: self.now)
            self.addCleanup(two.store.close)
            self.assertNotEqual(two.hub.epoch, epoch)
            self.assertEqual(len(two.hub.history), 1)
            self.assertEqual(two.hub.pending, [])
            self.assertIsNone(two.emit_event(two.matches[0], "goal", "Goal", identity="stable"))

    def test_offside_requires_actual_incident_and_shootout_kept_separate(self):
        self.assertIsNone(self.hub.record(self.match["id"], "offside", "Aggregate increment", selected=self.engine.selected))
        before = self.match["home_score"]
        run(self.engine, "shootout")
        self.assertEqual(self.match["home_score"], before)
        self.assertEqual(self.match["shootout"]["home"], 3)

    def test_stopped_state_survives_reconnect_and_settings(self):
        self.engine.command({"action": "stop_tracking"})
        self.engine.command({"action": "set_settings", "values": {"background": True}})
        self.engine.command({"action": "goal"})
        self.assertEqual(self.hub.pending, [])
        self.assertFalse(self.engine.tracking_enabled)
        self.engine.command({"action": "resume_tracking"})
        self.engine.command({"action": "goal"})
        self.assertTrue(self.hub.pending)

    def test_later_match_total_does_not_revise_an_old_incident(self):
        first = self.engine.emit_event(self.match, "goal", "Goal by Player", identity="provider:goal:one")
        self.match["home_score"] += 1
        repeated = self.engine.emit_event(self.match, "goal", "Goal by Player", identity="provider:goal:one")
        self.assertIsNone(repeated)
        self.assertEqual(self.hub.history[-1]["revision"], 1)
