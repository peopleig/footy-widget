import sqlite3
import unittest
from unittest.mock import patch

from footy_widget.domain import Engine
from footy_widget.priorities import PriorityEditor


class PriorityTests(unittest.TestCase):
    def test_draft_cancel_and_noop_do_not_commit(self):
        editor = PriorityEditor(["a", "b", "c"])
        editor.begin("b")
        editor.move_to(0)
        self.assertEqual(editor.committed, ["a", "b", "c"])
        editor.cancel()
        self.assertEqual(editor.draft, editor.committed)
        editor.begin("b")
        self.assertIsNone(editor.prepare())

    def test_one_commit_undo_expiry_and_external_changes(self):
        editor = PriorityEditor(["a", "b", "c"])
        editor.begin("b")
        editor.move_to(0)
        request = editor.prepare()
        self.assertEqual(request, {"order": ["b", "a", "c"], "expected_order": ["a", "b", "c"]})
        self.assertFalse(editor.begin("c"))
        self.assertTrue(editor.finish(request["order"], 100))
        self.assertIsNone(editor.prepare_undo(107))
        editor.begin("a")
        self.assertTrue(editor.synchronize(["a", "c", "b"]))
        self.assertIsNone(editor.grabbed)
        self.assertIsNone(editor.undo)

    def test_undo_reverts_only_order(self):
        engine = Engine()
        self.addCleanup(engine.store.close)
        editor = PriorityEditor(engine.priorities)
        editor.begin("club:bar")
        editor.move_to(0)
        request = editor.prepare()
        state = engine.command({"action": "set_order", **request})
        editor.finish(state["priorities"], 100)
        engine.command({"action": "set_animations", "value": False})
        engine.command({"action": "goal", "fixture_id": "demo:bar-atm"})
        engine.command({"action": "set_order", **editor.prepare_undo(101)})
        self.assertFalse(engine.animations)
        self.assertEqual(engine.matches[1]["home_score"], 2)
        self.assertEqual(engine.priorities[0], "club:ars")

    def test_persistence_failure_is_atomic_and_concurrent_order_rejected(self):
        engine = Engine()
        self.addCleanup(engine.store.close)
        before = engine.snapshot()
        order = list(reversed(engine.priorities))
        with patch.object(engine.store, "save", side_effect=sqlite3.OperationalError("disk full")):
            with self.assertRaisesRegex(ValueError, "previous order is unchanged"):
                engine.command({"action": "set_order", "order": order})
        self.assertEqual(engine.snapshot(), before)
        with self.assertRaisesRegex(ValueError, "changed elsewhere"):
            engine.command({"action": "set_order", "order": order, "expected_order": order})
        self.assertEqual(engine.snapshot(), before)
