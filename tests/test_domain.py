import tempfile
import unittest
from pathlib import Path

from footy_widget.demo import fixtures
from footy_widget.domain import Engine, choose_match, panel_text


class SelectionTests(unittest.TestCase):
    def test_club_can_outrank_other_league(self):
        self.assertEqual(choose_match(fixtures(), ["club:bar", "league:pl"])["id"], "demo:bar-atm")

    def test_legacy_league_rule_cannot_select_unfollowed_club(self):
        self.assertEqual(choose_match(fixtures(), ["league:pl", "club:bar"])["id"], "demo:bar-atm")

    def test_unfollowed_and_upcoming_do_not_take_panel(self):
        self.assertIsNone(choose_match(fixtures(), ["club:liv"]))

    def test_two_followed_clubs_are_one_candidate(self):
        self.assertEqual(choose_match(fixtures(), ["club:che", "club:ars"])["id"], "demo:ars-che")

    def test_tie_keeps_current_then_earlier_kickoff(self):
        matches = fixtures()
        matches[1]["home"] = "ars"
        self.assertEqual(choose_match(matches, ["club:ars"], current="demo:bar-atm")["id"], "demo:bar-atm")
        self.assertEqual(choose_match(matches, ["club:ars"])["id"], "demo:ars-che")

    def test_halftime_is_active_but_finished_is_not(self):
        matches = fixtures()
        matches[0]["status"] = "HALFTIME"
        self.assertEqual(choose_match(matches, ["club:ars", "club:bar"])["id"], "demo:ars-che")
        matches[0]["status"] = "FINISHED"
        self.assertEqual(choose_match(matches, ["club:ars", "club:bar"])["id"], "demo:bar-atm")


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.addCleanup(self.engine.store.close)

    def test_goal_updates_only_target_and_emits_identified_event(self):
        state = self.engine.command({"action": "goal", "fixture_id": "demo:bar-atm", "side": "away"})
        self.assertEqual(state["matches"][0]["home_score"], 2)
        self.assertEqual(state["matches"][1]["away_score"], 2)
        self.assertEqual(state["selected"], "demo:ars-che")
        self.assertEqual(state["events"][-1]["fixture_id"], "demo:bar-atm")
        self.assertTrue(state["events"][-1]["id"])

    def test_pin_then_reorder_then_unpin(self):
        self.engine.command({"action": "pin", "fixture_id": "demo:ars-che"})
        order = self.engine.priorities.copy()
        order[0], order[1] = order[1], order[0]
        self.engine.command({"action": "set_order", "order": order})
        self.assertEqual(self.engine.selected, "demo:ars-che")
        self.engine.command({"action": "pin", "fixture_id": None})
        self.assertEqual(self.engine.selected, "demo:bar-atm")

    def test_finished_pin_expires(self):
        self.engine.command({"action": "pin", "fixture_id": "demo:ars-che"})
        self.engine.matches[0]["minute"] = 94
        state = self.engine.command({"action": "advance"})
        self.assertIsNone(state["pinned"])
        self.assertEqual(state["selected"], "demo:bar-atm")

    def test_invalid_commands_do_not_change_state(self):
        previous = self.engine.snapshot()
        for payload in ({"action": "goal", "side": "invalid"},
                        {"action": "goal", "fixture_id": "demo:liv-bha"},
                        {"action": "set_order", "order": ["club:ars"] * 5},
                        {"action": "set_playing", "value": "false"},
                        {"action": "pin", "fixture_id": "missing"},
                        {"action": "add_widget", "team": "missing"},
                        {"action": "remove_widget", "id": "missing"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.engine.command(payload)
            self.assertEqual(self.engine.snapshot(), previous)

    def test_duplicate_widgets_have_independent_ids(self):
        state = self.engine.command({"action": "add_widget", "team": "ars"})
        old_id, new_id = state["widgets"][0]["id"], state["widgets"][-1]["id"]
        self.assertNotEqual(old_id, new_id)
        state = self.engine.command({"action": "remove_widget", "id": new_id})
        self.assertIn(old_id, [w["id"] for w in state["widgets"]])

    def test_widget_and_event_payloads_are_bounded(self):
        for unused in range(9):
            self.engine.command({"action": "add_widget", "team": "ars"})
        with self.assertRaises(ValueError):
            self.engine.command({"action": "add_widget", "team": "ars"})
        for unused in range(25):
            self.engine.command({"action": "card"})
        self.assertEqual(len(self.engine.events), 20)
        self.assertEqual(len({event["id"] for event in self.engine.events}), 20)

    def test_reset_keeps_preferences_but_clears_replay(self):
        self.engine.command({"action": "add_widget", "team": "ars"})
        self.engine.command({"action": "goal"})
        self.engine.command({"action": "reset"})
        self.assertEqual(len(self.engine.widgets), 4)
        self.assertEqual(self.engine.events, [])
        self.assertEqual(self.engine.matches[0]["home_score"], 2)

    def test_snapshots_are_isolated(self):
        state = self.engine.snapshot()
        state["matches"][0]["home_score"] = 999
        state["widgets"].clear()
        self.assertEqual(self.engine.matches[0]["home_score"], 2)
        self.assertEqual(len(self.engine.widgets), 3)

    def test_panel_text_reflects_selected_score(self):
        self.assertEqual(panel_text(self.engine.snapshot()), "ARS 2–1 CHE · 67′")
        self.assertEqual(panel_text(self.engine.command({"action": "goal"})), "ARS 3–1 CHE · 67′")

    def test_preferences_survive_service_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "preferences.sqlite3")
            engine = Engine(path)
            order = list(reversed(engine.priorities))
            engine.command({"action": "set_order", "order": order})
            engine.command({"action": "add_widget", "team": "bar"})
            engine.command({"action": "set_animations", "value": False})
            engine.command({"action": "goal"})
            engine.store.close()
            restored = Engine(path)
            self.addCleanup(restored.store.close)
            self.assertEqual(restored.priorities, order)
            self.assertEqual(len(restored.widgets), 4)
            self.assertFalse(restored.animations)
            self.assertEqual(restored.events, [])


if __name__ == "__main__":
    unittest.main()
