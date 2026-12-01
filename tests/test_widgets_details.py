import copy
import unittest
from footy_widget.domain import Engine
from footy_widget.details import demo_details, has_grid, reconcile
from footy_widget.widgets import instance, place, popup_position, relative
from footy_widget.provider import normalize_details
from footy_widget.replay import run


class WidgetTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.addCleanup(self.engine.store.close)

    def test_migration_duplicate_undo_and_locked_moves(self):
        widget = self.engine.widgets[0]
        with self.assertRaises(ValueError):
            self.engine.command({"action": "update_widget", "id": widget["id"], "values": {"x": .5}})
        self.engine.command({"action": "duplicate_widget", "id": widget["id"]})
        self.assertNotEqual(self.engine.widgets[-1]["id"], widget["id"])
        self.assertNotEqual(self.engine.widgets[-1]["x"], widget["x"])
        self.engine.command({"action": "undo_layout"})
        self.assertEqual(len(self.engine.widgets), 3)
        self.assertEqual(self.engine.widgets[0]["id"], widget["id"])

    def test_compact_migrates_to_only_supported_size(self):
        old = instance({"id":"saved", "team":"ars", "size":"compact", "color":"#123456", "x":.75, "y":.5})
        self.assertEqual(old["size"], "comfortable")
        self.assertEqual((old["id"],old["color"],old["x"],old["y"]), ("saved","#123456",.75,.5))
        self.assertEqual((place(old,{"x":0,"y":0,"width":1920,"height":1080})["width"],
                          place(old,{"x":0,"y":0,"width":1920,"height":1080})["height"]), (304,208))
        with self.assertRaises(ValueError):
            self.engine.command({"action":"update_widget", "id":self.engine.widgets[0]["id"], "values":{"size":"compact"}})

    def test_monitor_bounds_scaling_and_popup_corners(self):
        value = instance({"id": "one", "team": "ars", "x": 1, "y": 1})
        for width, height in ((1920, 1080), (640, 480), (200, 100)):
            work = {"x": -width, "y": 24, "width": width, "height": height}
            rect = place(value, work)
            self.assertGreaterEqual(rect["x"], work["x"])
            self.assertLessEqual(rect["x"] + rect["width"], work["x"] + width)
            self.assertLessEqual(rect["y"] + rect["height"], work["y"] + height)
            for corner in ("top-left", "top-right", "bottom-left", "bottom-right"):
                x, y = popup_position(work, 350, 104, corner)
                self.assertGreaterEqual(x, work["x"])
                self.assertGreaterEqual(y, work["y"])

    def test_snap_and_one_atomic_placement_write(self):
        work = {"x": 0, "y": 24, "width": 1920, "height": 1000}
        result = relative(8, 30, "comfortable", work)
        self.assertEqual(result["x"], 0)
        self.assertEqual(result["y"], 0)
        writes = []
        self.engine.store.db.set_trace_callback(lambda sql: writes.append(sql) if sql.startswith("INSERT INTO preferences") else None)
        self.engine.command({"action": "set_edit_mode", "value": True})
        self.engine.command({"action": "update_widget", "id": self.engine.widgets[0]["id"], "values": {"x": .8, "y": .6}})
        self.assertEqual(len(writes), 1)
        with self.assertRaises(ValueError):
            self.engine.command({"action": "update_widget", "id": self.engine.widgets[0]["id"], "values": {"x": float("nan")}})


class DetailTests(unittest.TestCase):
    def test_grid_fallback_and_substitution_dismissal_reconciliation(self):
        value = demo_details("demo:one")
        self.assertTrue(has_grid(value["lineups"]["home"]))
        player = value["lineups"]["home"]["starters"][0]["id"]
        incoming = value["lineups"]["home"]["substitutes"][0]["id"]
        value["events"] = [{"kind": "red", "player_id": player}, {"kind": "substitution", "player_out": player, "player_in": incoming, "minute": 70}]
        current = reconcile(value)
        self.assertTrue(current["players"][player]["dismissed"])
        self.assertEqual(current["players"][incoming]["subbed_in"], 70)
        current["lineups"]["home"]["starters"][0].pop("grid")
        self.assertFalse(has_grid(current["lineups"]["home"]))
        value["events"] = []
        self.assertFalse(reconcile(value)["players"][player]["dismissed"])

    def test_free_missing_data_never_fabricates_details(self):
        value = normalize_details({"id": 1, "homeTeam": {}, "awayTeam": {}})
        detail = value["details"]["football-data.org:fixture:1"]
        self.assertFalse(any(detail["capabilities"].values()))
        self.assertEqual(detail["players"], {})

    def test_supplied_lineup_is_list_without_grid_and_null_stats_preserved(self):
        value = normalize_details({"id": 1, "homeTeam": {"formation": "4-3-3", "lineup": [{"id": 9, "name": "Player", "shirtNumber": 9, "statistics": {"shots": None}}]}, "awayTeam": {}})
        detail = value["details"]["football-data.org:fixture:1"]
        self.assertTrue(detail["capabilities"]["lineups"])
        self.assertFalse(has_grid(detail["lineups"]["home"]))
        self.assertIsNone(detail["players"]["football-data.org:player:9"]["stats"]["shots"])

    def test_detail_consumers_share_request_and_last_close_releases_it(self):
        engine = Engine()
        self.addCleanup(engine.store.close)
        fetched, released = [], []
        engine.detail_handler = fetched.append
        engine.detail_release_handler = released.append
        fixture = engine.matches[0]["id"]
        for consumer in ("one", "two"):
            engine.command({"action": "request_detail", "fixture_id": fixture, "consumer_id": consumer})
        self.assertEqual(fetched, [fixture])
        engine.command({"action": "release_detail", "fixture_id": fixture, "consumer_id": "one"})
        self.assertEqual(released, [])
        engine.release_details("two")
        self.assertEqual(released, [fixture])
