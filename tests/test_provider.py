import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from footy_widget.config import load_env
from footy_widget.domain import Engine, panel_text
from footy_widget.provider import normalize_matches, normalize_standings, qualified


def response(status="IN_PLAY", score=None, minute=None):
    return {"matches": [{"id": 123, "utcDate": "2026-12-01T12:30:00+00:00",
        "lastUpdated": "2026-12-01T12:31:00Z", "status": status, "minute": minute,
        "competition": {"id": 2021, "name": "Premier League"}, "season": {"id": 2502},
        "homeTeam": {"id": 57, "name": "Arsenal", "tla": "ARS"},
        "awayTeam": {"id": 61, "name": "Chelsea", "tla": "CHE"},
        "score": {"fullTime": score or {"home": None, "away": None}}}]}


def standings():
    return {"competition": {"id": 2021, "name": "Premier League"}, "season": {"id": 2502},
        "standings": [{"stage": "GROUP_STAGE", "type": "TOTAL", "group": group,
            "table": [{"position": 1, "team": {"id": 57, "name": "Arsenal"},
                       "playedGames": 4, "won": 2, "draw": 1, "lost": 1, "points": 7}]}
                      for group in ("A", "B")]}


class ProviderTests(unittest.TestCase):
    def test_provider_ids_nulls_utc_and_unknown_status(self):
        normalized = normalize_matches(response("NEW_PHASE"))
        match = normalized["matches"][0]
        self.assertEqual(match["id"], "football-data.org:fixture:123")
        self.assertEqual(match["season"], "football-data.org:season:2502")
        self.assertEqual(match["kickoff"], "2026-12-01T12:30:00Z")
        self.assertIsNone(match["home_score"])
        self.assertIsNone(match["minute"])
        self.assertEqual(match["status"], "UNKNOWN")
        self.assertFalse(match["capabilities"]["lineups"])

    def test_phases_and_missing_minute_do_not_invent_information(self):
        engine = Engine(provider="football-data.org")
        self.addCleanup(engine.store.close)
        for raw, phase in [("PAUSED", "HALFTIME"), ("EXTRA_TIME", "EXTRA_TIME"), ("PENALTY_SHOOTOUT", "PENALTIES")]:
            engine.apply_real(normalize_matches(response(raw)), 100)
            self.assertEqual(engine.matches[0]["status"], phase)
            self.assertIn("—–—", panel_text(engine.snapshot()))
            self.assertNotIn("None", panel_text(engine.snapshot()))

    def test_table_groups_and_missing_stats_are_preserved(self):
        data = normalize_standings(standings())
        self.assertEqual(len(data["tables"]), 2)
        self.assertEqual({g["group"] for g in data["table_groups"].values()}, {"A", "B"})
        self.assertIsNone(next(iter(data["tables"].values()))[0]["gf"])

    def test_real_never_contains_or_accepts_synthetic_replay(self):
        engine = Engine(provider="football-data.org")
        self.addCleanup(engine.store.close)
        self.assertEqual(engine.matches, [])
        self.assertEqual(engine.tables, {})
        self.assertEqual(engine.events, [])
        self.assertFalse(engine.snapshot()["demo"])
        for action in ("goal", "card", "advance", "reset", "set_playing"):
            with self.assertRaises(ValueError):
                engine.command({"action": action})

    def test_discovered_follows_and_widgets_survive_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "real.sqlite3")
            engine = Engine(path, provider="football-data.org")
            data = response()
            data["matches"][0]["homeTeam"]["id"] = 99
            engine.apply_real(normalize_matches(data), 100)
            rule = f"club:{qualified('team', 99)}"
            engine.command({"action": "set_followed", "order": [rule]})
            engine.command({"action": "add_widget", "team": qualified("team", 99)})
            engine.store.close()
            restored = Engine(path, provider="football-data.org")
            self.addCleanup(restored.store.close)
            self.assertEqual(restored.priorities, [rule])
            self.assertEqual(restored.widgets[-1]["team"], qualified("team", 99))

    def test_dotenv_is_literal_and_does_not_override_environment(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            path = Path(directory) / ".env"
            path.write_text('FOOTBALL_DATA_API_KEY="$(touch bad)"\nHOME=/not-allowed\nFOOTY_COMPETITIONS=PL,PD\n')
            load_env(path)
            self.assertEqual(os.environ["FOOTBALL_DATA_API_KEY"], "$(touch bad)")
            self.assertNotIn("HOME", os.environ)
            path.write_text("FOOTBALL_DATA_API_KEY=replaced")
            load_env(path)
            self.assertEqual(os.environ["FOOTBALL_DATA_API_KEY"], "$(touch bad)")

    def test_cup_table_does_not_overwrite_domestic_rank(self):
        engine = Engine(provider="football-data.org")
        self.addCleanup(engine.store.close)
        data = standings()
        engine.apply_real(normalize_standings(data), 100)
        club = "football-data.org:team:57"
        self.assertEqual(engine.teams[club]["position"], 1)
        data["competition"] = {"id": 2001, "name": "Champions League", "type": "CUP"}
        data["standings"][0]["table"][0]["position"] = 7
        engine.apply_real(normalize_standings(data), 101)
        self.assertEqual(engine.teams[club]["league"], "football-data.org:competition:2021")
        self.assertEqual(engine.teams[club]["position"], 1)

    def test_keyring_unavailable_uses_only_session_memory(self):
        from footy_widget.config import Credentials
        credentials = Credentials()
        credentials.secret = None
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(credentials.set("sample-token", remember=True))
            self.assertEqual(credentials.get(), "sample-token")
