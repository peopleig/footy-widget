"""One durable event journal and one bounded presentation queue for every surface."""
import copy
import hashlib
import json
import math
import time
import uuid
from datetime import datetime

from .widgets import CORNERS

CATEGORIES = {"goal", "yellow", "red", "second_yellow", "correction", "score_update", "full_time", "offside"}
DEFAULT_SETTINGS = {"autostart": False, "background": False, "notifications": True, "fallback": True, "motion": "system",
                    "corner": "bottom-left", "monitor": "primary", "quiet_enabled": False,
                    "quiet_start": "22:00", "quiet_end": "08:00", "presentation": False,
                    "spoiler": False, "mute_until": 0, "muted_matches": [],
                    "fullscreen": "suppress", "categories": sorted(CATEGORIES - {"offside"})}


def validate_settings(values, previous=None):
    if not isinstance(values, dict) or set(values) - set(DEFAULT_SETTINGS):
        raise ValueError("Unknown notification setting")
    result = copy.deepcopy(previous or DEFAULT_SETTINGS)
    result.update(copy.deepcopy(values))
    for key in ("autostart", "background", "notifications", "fallback", "quiet_enabled", "presentation", "spoiler"):
        if type(result[key]) is not bool:
            raise ValueError(f"{key} must be a boolean")
    if result["corner"] not in CORNERS or result["motion"] not in {"system", "reduced", "off"} or result["fullscreen"] not in {"suppress", "summary"}:
        raise ValueError("Invalid placement or motion policy")
    if not isinstance(result["monitor"], str) or not 0 < len(result["monitor"]) <= 160:
        raise ValueError("Invalid popup monitor")
    for key in ("quiet_start", "quiet_end"):
        value = result[key]
        if not isinstance(value, str) or len(value) != 5:
            raise ValueError("Quiet hours use HH:MM")
        try:
            datetime.strptime(value, "%H:%M")
        except ValueError as error:
            raise ValueError("Quiet hours use HH:MM") from error
    for key, allowed in (("categories", CATEGORIES), ("muted_matches", None)):
        value = result[key]
        if not isinstance(value, list) or len(value) > 64 or not all(isinstance(v, str) and len(v) <= 160 for v in value):
            raise ValueError(f"Invalid {key}")
        if len(set(value)) != len(value) or (allowed is not None and not set(value) <= allowed):
            raise ValueError(f"Invalid {key}")
    value = result["mute_until"]
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Invalid mute expiry")
    return result


class EventHub:
    """Pure clock-driven state. GLib is used only by the transport owning this hub."""
    def __init__(self, db, clock=time.time):
        self.db, self.clock = db, clock
        db.execute("CREATE TABLE IF NOT EXISTS event_journal (identity TEXT PRIMARY KEY, revision INTEGER, fingerprint TEXT, envelope TEXT, watermark INTEGER, observed REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS match_baseline (fixture TEXT PRIMARY KEY, value TEXT)")
        db.commit()
        self.watermark = db.execute("SELECT COALESCE(MAX(watermark), 0) FROM event_journal").fetchone()[0]
        self.epoch = uuid.uuid4().hex
        self.generation = 0
        self.visible = None
        self.pending = []
        self.history = self._history()
        self.opened = []
        self.scope = None
        self.settings = copy.deepcopy(DEFAULT_SETTINGS)
        self.enabled = True
        self.context = dict(locked=False, suspended=False, dnd=False, fullscreen=False, overview=False)
        self.baselined = set()  # New process: its first provider snapshot is always a baseline.
        self.due = None
        self.hovered = False
        self.pause_started = None
        self.summary_opened = False
        self.open_count = 0
        self.presented_ids = set()

    def _history(self):
        rows = self.db.execute("SELECT envelope FROM event_journal ORDER BY watermark DESC LIMIT 50").fetchall()
        return [json.loads(row[0]) for row in reversed(rows)]

    def policy(self, event=None):
        settings, now = self.settings, self.clock()
        if not self.enabled or not settings["notifications"] or settings["spoiler"] or settings["presentation"]:
            return False
        if any(self.context[key] for key in ("locked", "suspended", "dnd", "overview")):
            return False
        if self.context["fullscreen"] and settings["fullscreen"] == "suppress":
            return False
        if now < settings["mute_until"]:
            return False
        if settings["quiet_enabled"]:
            local = datetime.fromtimestamp(now).strftime("%H:%M")
            start, end = settings["quiet_start"], settings["quiet_end"]
            if (start <= local < end) if start < end else (local >= start or local < end):
                return False
        return event is None or (event["fixture_id"] not in settings["muted_matches"] and event["kind"] in settings["categories"])

    def configure(self, settings=None, enabled=None, **context):
        was_blocked = not self.policy()
        privacy_change = settings is not None and any(settings.get(k) != self.settings[k] for k in ("spoiler", "presentation", "categories", "muted_matches", "notifications"))
        if settings is not None:
            self.settings = copy.deepcopy(settings)
        if enabled is not None:
            self.enabled = enabled
        self.context.update(context)
        if not self.policy() or privacy_change:
            self.clear()
        if was_blocked and self.policy():
            self.generation += 1
            self.baselined.clear()  # Resume never interprets the lock/suspend backlog as new.

    def select(self, fixture):
        if fixture != self.scope:
            self.scope = fixture
            self.generation += 1
            self.baselined.discard(fixture)
            self.pending = [p for p in self.pending if p.get("preview")]
            # Keep a visible card tied to its original fixture, never relabel it.

    def baseline(self):
        self.generation += 1
        self.baselined.clear()
        self.clear()

    def clear(self):
        self.visible = None
        self.pending.clear()
        self.due = None
        self.hovered = False
        self.pause_started = None

    def record(self, fixture, kind, text, *, identity=None, revision=None, occurred_at=None,
               minute=None, score=None, player=None, team=None, selected=None,
               genuine=False, fresh_demo=False, baseline=False, removed=False, **extra):
        """A semantic event revision is stored once, even if feeds are repeated/amended."""
        if kind not in CATEGORIES and kind not in {"substitution", "shootout"}:
            return None
        if kind == "offside" and not genuine:
            return None
        now = self.clock()
        identity = identity or f"local:{uuid.uuid4().hex}"
        if len(identity) > 240 or len(fixture) > 160 or len(text) > 400:
            raise ValueError("Event exceeds envelope bounds")
        canonical = dict(fixture_id=fixture, kind=kind, text=text, minute=minute, score=score,
                         player=player, team=team, removed=bool(removed), **extra)
        semantic = {key: value for key, value in canonical.items() if key != "score" or kind in {"score_update", "correction", "full_time", "shootout"}}
        # A later authoritative match total does not revise every earlier incident.
        # Provider incident-specific score, when supplied, is fingerprinted separately.
        fingerprint = hashlib.sha256(json.dumps(semantic, sort_keys=True).encode()).hexdigest()
        old = self.db.execute("SELECT revision, fingerprint, envelope FROM event_journal WHERE identity=?", (identity,)).fetchone()
        if old and (old[1] == fingerprint or (revision is not None and revision <= old[0])):
            return None
        number = revision if revision is not None else (old[0] + 1 if old else 1)
        confidence = "fresh" if fresh_demo else "unknown"
        if occurred_at is not None and not fresh_demo:
            # A provider must explicitly mark its timing reliable. football-data is delayed/unknown.
            age = now - occurred_at
            confidence = "fresh" if genuine and -5 <= age <= 90 else "delayed"
        envelope = {"schema": 1, "id": identity, "event_id": identity, "revision": number,
                    "epoch": self.epoch, "provider": fixture.split(":")[0], "watermark": self.watermark + 1,
                    "occurred_at": occurred_at, "observed_at": json.loads(old[2])["observed_at"] if old else now,
                    "admitted_selected": selected, "confidence": confidence, "genuine": genuine,
                    **canonical}
        if old:
            envelope["kind"] = "correction"
            envelope["text"] = "Score corrected" if not removed else "Event corrected"
        self.watermark += 1
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO event_journal VALUES (?, ?, ?, ?, ?, ?)",
                (identity, number, fingerprint, json.dumps(envelope), self.watermark, now))
            self.db.execute("DELETE FROM event_journal WHERE identity NOT IN (SELECT identity FROM event_journal ORDER BY watermark DESC LIMIT 1000)")
        self.history = self._history()
        if not baseline and selected == fixture and self.policy(envelope):
            self.admit(envelope)
        return envelope

    def observe_matches(self, matches, selected, *, baseline=False):
        """Free-feed score changes get qualified summaries, never invented incidents."""
        emitted = []
        for match in matches:
            ident = match["id"]
            row = self.db.execute("SELECT value FROM match_baseline WHERE fixture=?", (ident,)).fetchone()
            current = {key: match.get(key) for key in ("home_score", "away_score", "status", "minute")}
            first = ident not in self.baselined or baseline
            if row and not first:
                previous = json.loads(row[0])
                before = (previous["home_score"], previous["away_score"])
                after = (current["home_score"], current["away_score"])
                if after != before and all(type(v) is int for v in before + after):
                    correction = any(new < old for old, new in zip(before, after))
                    item = self.record(ident, "correction" if correction else "score_update",
                        "Score corrected" if correction else "Score updated",
                        score={"home": after[0], "away": after[1]}, minute=match.get("minute"), selected=selected)
                    if item:
                        emitted.append(item)
                if current["status"] == "FINISHED" and previous["status"] != "FINISHED":
                    item = self.record(ident, "full_time", "Final result", score={"home": after[0], "away": after[1]}, selected=selected)
                    if item:
                        emitted.append(item)
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO match_baseline VALUES (?, ?)", (ident, json.dumps(current)))
                self.db.execute("DELETE FROM match_baseline WHERE rowid NOT IN (SELECT rowid FROM match_baseline ORDER BY rowid DESC LIMIT 500)")
            self.baselined.add(ident)
        return emitted

    def admit(self, envelope):
        item = copy.deepcopy(envelope)
        now = self.clock()
        item["queued_at"] = now
        if item["confidence"] != "fresh" or self.context["fullscreen"]:
            item["presentation"] = "summary"
            item["title"] = "Match update"
        else:
            item["presentation"] = "event"
            item["title"] = {"goal": "Goal", "yellow": "Yellow card", "red": "Red card", "second_yellow": "Second yellow · sent off",
                              "correction": "Score corrected", "full_time": "Full time", "offside": "Offside"}.get(item["kind"], "Score updated")
        if item.get("conceded"):
            item["title"] = "Goal conceded"
        if item["kind"] == "correction":
            self.pending = [p for p in self.pending if p["fixture_id"] != item["fixture_id"]]
            if self.visible and self.visible["fixture_id"] == item["fixture_id"]:
                # Update the same card, bounded by its original attention/display cap.
                expires, cap = self.visible["expires_at"], self.visible["cap_at"]
                self.visible.update(item)
                self.visible.update(expires_at=min(cap, max(expires, now + 5)), cap_at=cap)
                self.due = self.visible["expires_at"]
                return
        same = next((p for p in self.pending if p["fixture_id"] == item["fixture_id"] and now - p["queued_at"] <= 2), None)
        if same:
            count, queued = same.get("count", 1) + 1, same["queued_at"]
            same.update(item)
            same.update(count=count, queued_at=queued, presentation="summary", title="Match update · several changes")
        else:
            if len(self.pending) >= 2:
                low = next((i for i, p in enumerate(self.pending) if p["kind"] not in {"correction", "red", "second_yellow"}), None)
                if item["kind"] not in {"correction", "red", "second_yellow"} or low is None:
                    return
                self.pending.pop(low)
            self.pending.append(item)
        if not self.visible:
            self.due = min(p["queued_at"] for p in self.pending) + .8

    def tick(self):
        now = self.clock()
        self.pending = [p for p in self.pending if now - p["queued_at"] < 10 and (p.get("preview") or p["fixture_id"] == self.scope) and self.policy(p)]
        if not self.policy():
            self.clear()
            return
        if self.visible:
            if now >= self.visible["cap_at"] or (not self.hovered and now >= self.visible["expires_at"]):
                self.visible = None
                self.hovered = False
                self.pause_started = None
                self.due = now + .8 if self.pending else None
            else:
                self.due = self.visible["cap_at"] if self.hovered else min(self.visible["expires_at"], self.visible["cap_at"])
            return
        if not self.pending:
            self.due = None
            return
        if self.due is not None and now < self.due:
            return
        self.opened = [stamp for stamp in self.opened if now - stamp < 30]
        item = self.pending.pop(0)
        if len(self.opened) >= 3:
            if self.summary_opened:
                self.due = now + .8 if self.pending else None
                return
            item.update(presentation="summary", title="Match updates · attention limit", count=item.get("count", 1) + len(self.pending))
            self.pending.clear()
            self.summary_opened = True
        else:
            self.summary_opened = False
        self.opened.append(now)
        self.open_count += 1
        self.presented_ids.add((item["id"], item["revision"]))
        item.update(shown_at=now, expires_at=now + (5 if item["kind"] == "correction" else 4), cap_at=now + 15)
        self.visible = item
        self.due = item["expires_at"]

    def dismiss(self, identity):
        if self.visible and self.visible["id"] == identity:
            self.visible = None
            self.hovered = False
            self.pause_started = None
            self.due = self.clock() + .8 if self.pending else None
        self.pending = [p for p in self.pending if p["id"] != identity]

    def hover(self, identity, value):
        if not self.visible or identity != self.visible["id"]:
            return
        now = self.clock()
        if value and not self.hovered:
            self.pause_started = now
        elif not value and self.hovered:
            self.visible["expires_at"] = min(self.visible["cap_at"], self.visible["expires_at"] + now - self.pause_started)
            self.pause_started = None
        self.hovered = value
        self.due = self.visible["cap_at"] if value else self.visible["expires_at"]

    def snapshot(self):
        return {"visible": copy.deepcopy(self.visible), "pending_count": len(self.pending), "epoch": self.epoch,
                "watermark": self.watermark, "opened_count": self.open_count, "enabled": self.enabled, "scope": self.scope}
