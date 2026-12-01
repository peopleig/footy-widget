import tempfile
import unittest
from pathlib import Path

from footy_widget.domain import Engine
from footy_widget.network import DataCache, Scheduler
from test_provider import response


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.callback = None

    def get(self, path, callback):
        self.calls.append(path)
        self.callback = callback

    def reply(self, status=200, body=None, headers=None):
        callback, self.callback = self.callback, None
        callback(status, headers or {}, body if body is not None else response())

    def close(self):
        pass


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine(provider="football-data.org")
        self.addCleanup(self.engine.store.close)
        self.now = 1_800_000_000
        self.transport = FakeTransport()
        self.seen = []
        self.scheduler = Scheduler(self.engine, self.transport, self.seen.append, competitions=("PL",), clock=lambda: self.now)

    def test_clients_widgets_and_refreshes_share_inflight_request(self):
        for unused in range(7):
            self.engine.command({"action": "add_widget", "team": "football-data.org:team:57"})
        self.assertEqual(len(self.engine.widgets), 10)
        for unused in range(10):
            self.scheduler.tick(manual=True)
        self.assertEqual(len(self.transport.calls), 1)
        self.assertEqual(self.scheduler.cache.quota()["remaining"], 9)
        self.transport.reply()
        # A distinct standings resource, not another fixture request.
        self.assertEqual(len(self.transport.calls), 2)
        self.assertIn("standings", self.transport.calls[-1])
        self.assertTrue(self.engine.matches)

    def test_429_backoff_charged_and_retry_not_multiplied(self):
        self.scheduler.tick()
        self.transport.reply(429, headers={"Retry-After": "120"})
        self.assertEqual(len(self.transport.calls), 1)
        for unused in range(20):
            self.scheduler.tick(manual=True)
        self.assertEqual(len(self.transport.calls), 1)
        self.now += 121
        self.scheduler.tick()
        self.assertEqual(len(self.transport.calls), 2)
        self.assertEqual(self.scheduler.cache.quota()["remaining"], 9)

    def test_access_denied_not_retried_and_existing_data_kept(self):
        self.engine.apply_real(__import__('footy_widget.provider', fromlist=['normalize_matches']).normalize_matches(response()), self.now)
        self.scheduler.tick()
        denied = self.transport.calls[0]
        self.transport.reply(403)
        self.assertIn(denied, self.scheduler.denied)
        self.assertEqual(len(self.engine.matches), 1)
        self.assertIn("standings", self.transport.calls[-1])
        self.transport.reply(403)
        for unused in range(4):
            self.assertIn("status=FINISHED", self.transport.calls[-1])
            self.transport.reply(403)
        self.now += 600
        self.scheduler.tick(manual=True)
        self.assertEqual(len(self.transport.calls), 6)

    def test_lock_suspend_battery_and_inactivity_policy(self):
        self.scheduler.set_context(locked=True)
        self.scheduler.tick()
        self.assertEqual(self.transport.calls, [])
        self.scheduler.set_context(locked=False, suspended=True)
        self.scheduler.tick()
        self.assertEqual(self.transport.calls, [])
        self.scheduler.set_context(suspended=False)
        before = self.scheduler.interval(self.scheduler.paths()[0])
        self.scheduler.set_context(battery_saver=True)
        self.assertEqual(self.scheduler.interval(self.scheduler.paths()[0]), before * 4)
        self.scheduler.set_context(battery_saver=False, inactive=True)
        self.assertEqual(self.scheduler.interval(self.scheduler.paths()[0]), before * 4)

    def test_manual_refresh_cooldown_and_reserve(self):
        cache = self.scheduler.cache
        for unused in range(8):
            self.assertTrue(cache.charge(self.now))
        self.assertFalse(cache.charge(self.now))
        self.assertTrue(cache.charge(self.now, manual=True))
        self.assertTrue(cache.charge(self.now, manual=True))
        self.assertFalse(cache.charge(self.now, manual=True))
        self.assertTrue(cache.charge(self.now + 61))

    def test_cache_and_allowance_survive_restart_and_headers_reconcile(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "state.sqlite3")
            engine = Engine(path)
            cache = DataCache(engine.store.db)
            cache.charge(self.now)
            cache.reconcile({"X-RequestsAvailable": "3", "X-RequestCounter-Reset": "42"}, 200, self.now)
            cache.put("/test", {"matches": []}, self.now)
            engine.store.close()
            restored = Engine(path)
            self.addCleanup(restored.store.close)
            cache = DataCache(restored.store.db)
            self.assertEqual(cache.quota()["remaining"], 3)
            self.assertEqual(cache.quota()["reset"], self.now + 42)
            self.assertEqual(cache.get("/test"), ({"matches": []}, self.now))

    def test_cache_is_bounded_and_no_response_keys_in_snapshot(self):
        cache = self.scheduler.cache
        for index in range(35):
            cache.put(str(index), {"value": index}, self.now + index)
        self.assertIsNone(cache.get("0"))
        self.assertIsNotNone(cache.get("34"))
        with self.assertRaises(ValueError):
            cache.put("huge", {"data": "x" * cache.MAX_BYTES}, self.now)
        self.assertNotIn("token", str(self.engine.snapshot()))

    def test_real_local_fetch_owner_is_exclusive_and_cache_works_without_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "real.sqlite3")
            first = Engine(path, provider="football-data.org")
            one = Scheduler(first, None, lambda state: None, competitions=("PL",), clock=lambda: self.now)
            one.cache.put(one.paths()[0], response(), self.now - 600)
            one.start()
            second = Engine(path, provider="football-data.org")
            two = Scheduler(second, None, lambda state: None, competitions=("PL",), clock=lambda: self.now)
            try:
                with self.assertRaisesRegex(RuntimeError, "already owns"):
                    two.start()
                self.assertEqual(len(first.matches), 1)
                one.tick()
                self.assertTrue(first.freshness["stale"])
                self.assertEqual(first.freshness["status"], "unavailable")
            finally:
                two.close()
                one.close()
                second.store.close()
                first.store.close()

    def test_real_clock_advancing_during_tick_does_not_postpone_cold_start(self):
        calls = [self.now]
        def clock():
            calls[0] += .001
            return calls[0]
        self.scheduler.clock = clock
        self.scheduler.tick()
        self.assertEqual(len(self.transport.calls), 1)
