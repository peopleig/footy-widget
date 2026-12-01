"""GTK-free shared state, deterministic selection, and durable preferences."""

import copy
import json
import sqlite3
import time
import uuid
from pathlib import Path

from .demo import DEFAULT_PRIORITIES, LEAGUES, RULES, TABLES, TEAMS, fixtures
from .events import EventHub, validate_settings
from .widgets import instance, validate as validate_widget, available, vacant, repair_layout
from .details import demo_details, empty as empty_details, reconcile as reconcile_details

ACTIVE = {"LIVE", "HALFTIME", "EXTRA_TIME", "PENALTIES"}
DEFAULT_WIDGETS = [{"id": f"initial-{team}", "team": team} for team in ("ars", "bar", "liv")]


def choose_match(matches, priorities, current=None, pinned=None):
    """Earliest matching club/league rule wins; existing equal-rank match stays."""
    active = [match for match in matches if match["status"] in ACTIVE]
    if pinned:
        match = next((match for match in active if match["id"] == pinned), None)
        if match:
            return match
    ranked = []
    for match in active:
        rules = {f"club:{match['home']}", f"club:{match['away']}"}
        rank = next((i for i, rule in enumerate(priorities) if rule in rules), None)
        if rank is not None:
            ranked.append((rank, match["id"] != current, (match.get("kickoff") or ""), match["id"], match))
    return min(ranked, key=lambda row: row[:4])[-1] if ranked else None


class Store:
    def __init__(self, filename, rules=None, teams=None):
        if filename != ":memory:":
            Path(filename).parent.mkdir(parents=True, exist_ok=True)
        self.rules = RULES if rules is None else rules
        self.teams = TEAMS if teams is None else teams
        self.db = sqlite3.connect(filename)
        self.db.execute("CREATE TABLE IF NOT EXISTS preferences (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)")

    def load(self):
        row = self.db.execute("SELECT value FROM preferences WHERE id=1").fetchone()
        if row is None:
            return None
        value = json.loads(row[0])
        if not isinstance(value, dict):
            raise ValueError("Invalid preferences")
        order, widgets = value.get("priorities"), value.get("widgets")
        if (not isinstance(order, list) or len(order) != len(set(order))
                or any(rule not in self.rules for rule in order)):
            raise ValueError("Invalid saved priorities")
        if (not isinstance(widgets, list) or len(widgets) > 12
                or any(not isinstance(w, dict) or w.get("team") not in self.teams
                       or not isinstance(w.get("id"), str) for w in widgets)
                or len({w["id"] for w in widgets}) != len(widgets)):
            raise ValueError("Invalid saved widgets")
        return value

    def save(self, value):
        with self.db:
            self.db.execute("INSERT INTO preferences VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET value=excluded.value",
                            (json.dumps(value),))

    def close(self):
        self.db.close()


class Engine:
    def __init__(self, filename=":memory:", provider="demo", clock=time.time):
        self.clock = clock
        self.real = provider != "demo"
        self.teams, self.leagues = copy.deepcopy(TEAMS), LEAGUES.copy()
        defaults = DEFAULT_PRIORITIES.copy()
        if self.real:
            from .provider import defaults as real_defaults
            self.teams, self.leagues, defaults = real_defaults()
        self.rules = {**{f"club:{k}": v["name"] for k, v in self.teams.items()},
                      **{f"league:{k}": v for k, v in self.leagues.items()}}
        self.store = Store(filename, self.rules, self.teams)
        if self.real:
            self.store.db.execute("CREATE TABLE IF NOT EXISTS catalog (id INTEGER PRIMARY KEY, value TEXT)")
            catalog = self.store.db.execute("SELECT value FROM catalog WHERE id=1").fetchone()
            if catalog:
                catalog = json.loads(catalog[0])
                self.teams.update(catalog["teams"])
                self.leagues.update(catalog["leagues"])
                self.rules.update({**{f"club:{k}": v["name"] for k, v in self.teams.items()},
                                   **{f"league:{k}": v for k, v in self.leagues.items()}})
        saved = self.store.load() or {}
        self.priorities = [r for r in saved.get("priorities", defaults) if r.startswith("club:")]
        if saved and self.priorities != saved["priorities"]:
            self.store.save({**saved, "priorities": self.priorities})
        self.widgets = saved.get("widgets", ([{"id": f"initial-{i}", "team": rule[5:]} for i, rule in enumerate(defaults[:3])] if self.real else copy.deepcopy(DEFAULT_WIDGETS)))
        self.widgets = repair_layout([instance(value, i) for i, value in enumerate(self.widgets)], [])
        self.settings = validate_settings(saved.get("settings", {}))
        self.tracking_enabled = saved.get("tracking_enabled", True) is True
        self.edit_mode = False
        self.monitors = []
        self.layout_undo = None
        self.presenter = None
        self.hub = EventHub(self.store.db, clock=clock)
        self.hub.configure(self.settings, enabled=self.tracking_enabled)
        self.details = {}
        self.detail_status = {}
        self.club_info = {}
        self.club_handler = None
        self.detail_baselined = {}
        self.artwork_handler = None
        self.detail_handler = None
        self.detail_release_handler = None
        self.detail_consumers = {}
        self.lifecycle_handler = None
        self.animations = saved.get("animations", True) is True
        self.revision = 0
        self.open_request = None
        self.quit_request = None
        self.freshness = {"status": "unavailable" if self.real else "demo", "updated_at": None,
                          "stale": False, "message": "Waiting for provider data" if self.real else "Fictional offline data"}
        self.resource_status = {}
        self.form_matches = []
        self.table_groups = {}
        self.tables = {} if self.real else copy.deepcopy(TABLES)
        self.refresh_handler = None
        self.reset()

    def apply_real(self, data, fetched, resource=None):
        for key, value in data.get("teams", {}).items():
            old = self.teams.get(key, {})
            value = dict(value)
            for field in ("form", "crest_url"):
                if value.get(field) in (None, "—", "unavailable"):
                    value.pop(field, None)
            self.teams[key] = {**old, **value}
            if value.get("league") is None:
                self.teams[key]["league"] = old.get("league")
            if value.get("position") is None:
                self.teams[key]["position"] = old.get("position") if self.teams[key].get("league") == old.get("league") else None
        self.leagues.update(data.get("leagues", {}))
        self.rules.update({**{f"club:{k}": v["name"] for k, v in self.teams.items()},
                           **{f"league:{k}": v for k, v in self.leagues.items()}})
        with self.store.db:
            self.store.db.execute("INSERT OR REPLACE INTO catalog VALUES (1, ?)",
                                  (json.dumps({"teams": self.teams, "leagues": self.leagues}),))
        if "form_matches" in data:
            self.form_matches = list({m["id"]: m for m in self.form_matches + data["form_matches"]}.values())[-1000:]
        if "matches" in data:
            self.matches = data["matches"]
            self._select()
            self.hub.observe_matches(self.matches, self.selected)
            self.events = self.hub.history[-20:]
            self.freshness["updated_at"] = fetched
        if "tables" in data:
            leagues = set(data.get("leagues", {}))
            for key in list(self.table_groups):
                if self.table_groups[key]["league"] in leagues:
                    self.table_groups.pop(key)
                    self.tables.pop(key, None)
            self.tables.update(data["tables"])
            self.table_groups.update({k: {**v, "updated_at": fetched} for k, v in data["table_groups"].items()})
        if "details" in data:
            for key, value in data["details"].items():
                old_events = {e["id"]: e for e in self.details.get(key, {}).get("events", [])}
                new_events = {e["id"]: e for e in value.get("events", [])}
                baseline = self.detail_baselined.get(key) != self.hub.generation
                match = next((m for m in self.matches if m["id"] == key), {})
                for ident, event in new_events.items():
                    self.hub.record(key, event["kind"], event.get("player") or event["kind"].replace("_", " ").capitalize(),
                        identity=ident, minute=event.get("minute"), player=event.get("player"), team=event.get("team"),
                        genuine=event.get("genuine", False), selected=self.selected, baseline=baseline,
                        score={"home": match.get("home_score"), "away": match.get("away_score")}, detail=event.get("detail"), incident_score=event.get("score"))
                for ident, event in old_events.items():
                    if ident not in new_events:
                        self.hub.record(key, "correction", "Event removed from the feed", identity=ident,
                                        selected=self.selected, baseline=baseline, removed=True,
                                        score={"home": match.get("home_score"), "away": match.get("away_score")})
                self.detail_baselined[key] = self.hub.generation
                self.events = self.hub.history[-20:]
                self.details[key] = reconcile_details(value)
                while len(self.details) > 12:
                    self.details.pop(next(iter(self.details)))
        from .form import recent_form
        combined = {m["id"]: m for m in self.form_matches + self.matches}
        forms = recent_form(combined.values(), self.teams)
        for key, form in forms.items():
            self.teams[key]["form"] = form
        for table, rows in self.tables.items():
            league = self.table_groups.get(table, {}).get("league")
            table_forms = recent_form([m for m in combined.values() if m.get("league") == league], self.teams)
            for row in rows:
                if row["id"] in table_forms:
                    row["form"] = table_forms[row["id"]]
        if resource:
            self.resource_status[resource] = "Available"
        self._select()

    def reset(self):
        self.hub.baseline()
        self.matches = [] if self.real else fixtures()
        self.events = []
        self.pinned = None
        self.selected = None
        self.playing = False
        self.details = {} if self.real else {m["id"]: demo_details(m["id"]) for m in self.matches if m["status"] != "UPCOMING"}
        self._select()

    def _select(self):
        if self.pinned and not any(m["id"] == self.pinned and m["status"] in ACTIVE for m in self.matches):
            self.pinned = None
        match = choose_match(self.matches, self.priorities, self.selected, self.pinned)
        self.selected = match["id"] if match else None
        self.hub.select(self.selected)

    def _save(self, priorities=None, **values):
        self.store.save({"priorities": self.priorities if priorities is None else priorities,
                         "widgets": self.widgets, "animations": self.animations,
                         "settings": self.settings, "tracking_enabled": self.tracking_enabled, **values})

    def fixture(self, ident):
        return next((m for m in self.matches + self.form_matches if m['id'] == ident), None)

    def visible_matches(self):
        combined = {m['id']:m for m in self.matches}
        for rule in self.priorities:
            if not rule.startswith('club:'): continue
            recent = sorted((m for m in self.form_matches if rule[5:] in (m['home'],m['away']) and m['status']=='FINISHED'), key=lambda m:m.get('kickoff') or '',reverse=True)[:5]
            for match in recent: combined.setdefault(match['id'],match)
        return list(combined.values())[:500]

    def snapshot(self):
        return copy.deepcopy({
            "version": 1, "revision": self.revision, "provider": "football-data.org" if self.real else "Synthetic offline replay",
            "demo": not self.real, "freshness": self.freshness, "table_groups": self.table_groups,
            "epoch": self.hub.epoch, "event_watermark": self.hub.watermark, "presentation": self.hub.snapshot(),
            "history": self.hub.history, "details": self.details, "settings": self.settings,
            "tracking_enabled": self.tracking_enabled, "edit_mode": self.edit_mode, "monitors": self.monitors,
            "presenter": self.presenter, "policy_context": self.hub.context, "layout_undo_available": bool(self.layout_undo and self.clock() < self.layout_undo[1]),
            "resource_status": self.resource_status,
            "capabilities": {"fixtures": True, "standings": True, **{key: any(v["capabilities"].get(key, False) for v in self.details.values()) for key in ("lineups", "events", "player_stats", "team_stats")}},
            "matches": self.visible_matches(), "detail_status": self.detail_status, "club_info": self.club_info, "teams": self.teams, "leagues": self.leagues, "tables": self.tables,
            "rules": self.rules, "priorities": self.priorities, "selected": self.selected,
            "pinned": self.pinned, "widgets": self.widgets, "events": self.events,
            "playing": self.playing, "animations": self.animations, "open_request": self.open_request, "quit_request": self.quit_request,
        })

    def command(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("Command must be an object")
        if len(json.dumps(payload).encode()) > 16384:
            raise ValueError("Command is too large")
        action = payload.get("action")
        if not isinstance(action, str):
            raise ValueError("Expected an action string")
        if self.real and action in {"goal", "card", "advance", "reset", "set_playing"}:
            raise ValueError("Replay controls are available only in demo mode")
        match_id = payload.get("fixture_id", self.selected)
        match = self.fixture(match_id)
        if action in {"stop_tracking", "stop_and_quit", "resume_tracking"}:
            enabled = action == "resume_tracking"
            self._save(tracking_enabled=enabled)
            self.tracking_enabled = enabled
            if action == "stop_and_quit":
                self.quit_request = uuid.uuid4().hex
            self.hub.configure(enabled=enabled)
            self.hub.baseline()
            if not enabled:
                self.playing = False
                self.edit_mode = False
            if self.lifecycle_handler:
                self.lifecycle_handler()
        elif action == "set_settings":
            settings = validate_settings(payload.get("values"), self.settings)
            from .desktop import set_autostart
            changed_autostart = settings["autostart"] != self.settings["autostart"]
            if changed_autostart:
                set_autostart(settings["autostart"])
            try:
                self._save(settings=settings)
            except sqlite3.Error:
                if changed_autostart:
                    set_autostart(self.settings["autostart"])
                raise ValueError("Could not save preferences")
            self.settings = settings
            self.hub.configure(settings)
            if self.lifecycle_handler:
                self.lifecycle_handler()
        elif action == "set_edit_mode":
            if type(payload.get("value")) is not bool:
                raise ValueError("Expected a boolean")
            self.edit_mode = payload["value"]
        elif action in {"update_widget", "duplicate_widget", "undo_layout", "set_widget_image"}:
            self._widget_command(action, payload)
        elif action == "set_context":
            values = payload.get("values")
            if not isinstance(values, dict) or set(values) - set(self.hub.context) or any(type(v) is not bool for v in values.values()):
                raise ValueError("Invalid desktop context")
            self.hub.configure(**values)
        elif action in {"dismiss_event", "hover_event"}:
            identity = payload.get("id")
            if not isinstance(identity, str):
                raise ValueError("Expected an event identity")
            if action == "dismiss_event":
                self.hub.dismiss(identity)
            else:
                if type(payload.get("value")) is not bool:
                    raise ValueError("Expected a boolean")
                self.hub.hover(identity, payload["value"])
        elif action == "preview_popup":
            self.hub.record(self.selected or "demo:placement", "score_update", "Placement preview · synthetic", selected=self.selected or "demo:placement", fresh_demo=True,
                            identity=f"preview:{uuid.uuid4().hex}", preview=True)
            if not self.selected:
                self.hub.select("demo:placement")
        elif action == "replay_scenario":
            if self.real:
                raise ValueError("Replay scenarios require demo mode")
            from .replay import run
            run(self, payload.get("name"))
        elif action == "request_club":
            team = payload.get('team')
            if team not in self.teams or 'club:'+team not in self.priorities:
                raise ValueError('Choose a followed club')
            if self.club_handler: self.club_handler(team)
        elif action in {"request_detail", "release_detail"}:
            consumer = payload.get("consumer_id", "local")
            if not isinstance(consumer, str) or len(consumer) > 80:
                raise ValueError("Invalid detail consumer")
            if action == "request_detail":
                if not match:
                    raise ValueError("Unknown match")
                if match_id not in self.detail_consumers and len(self.detail_consumers) >= 12:
                    raise ValueError("Close a match before opening more details")
                first = match_id not in self.detail_consumers
                self.detail_consumers.setdefault(match_id, set()).add(consumer)
                if first and self.detail_handler:
                    self.detail_handler(match_id)
            else:
                self.release_details(consumer, match_id)
        elif action in {"goal", "card"}:
            if not match or match["status"] not in ACTIVE:
                raise ValueError("Choose an active match first")
            if action == "goal":
                side = payload.get("side", "home")
                if side not in {"home", "away"}:
                    raise ValueError("Unknown scoring side")
                match[f"{side}_score"] += 1
                text = f"Goal for {self.teams[match[side]]['name']}!"
            else:
                text = f"Yellow card · {self.teams[match['away']]['name']}"
            self.emit_event(match, "goal" if action == "goal" else "yellow", text,
                            team=match[side] if action == "goal" else match["away"])
        elif action == "advance":
            for item in self.matches:
                if item["status"] in ACTIVE:
                    item["minute"] += 1
                    if item["minute"] >= 95:
                        item["status"] = "FINISHED"
                        self.emit_event(item, "full_time", "Full time")
        elif action == "refresh":
            if self.refresh_handler:
                self.refresh_handler()
            return self.snapshot()
        elif action == "set_followed":
            order = payload.get("order")
            if (not isinstance(order, list) or len(order) > 64
                    or not all(isinstance(r, str) and r.startswith("club:") and r in self.rules for r in order)
                    or len(set(order)) != len(order)):
                raise ValueError("Choose up to 64 distinct clubs")
            self._save(priorities=order)
            self.priorities = order.copy()
        elif action == "set_order":
            order = payload.get("order")
            if (not isinstance(order, list) or not all(isinstance(rule, str) for rule in order)
                    or len(order) != len(self.priorities) or set(order) != set(self.priorities)):
                raise ValueError("Order must contain each followed rule exactly once")
            if "expected_order" in payload and payload["expected_order"] != self.priorities:
                raise ValueError("Priorities changed elsewhere. Please try again.")
            if order == self.priorities:
                return self.snapshot()
            try:
                self._save(priorities=order)
            except sqlite3.Error as error:
                raise ValueError("Could not save priorities. The previous order is unchanged.") from error
            self.priorities = order.copy()
        elif action == "pin":
            if match_id is not None and (not match or match["status"] not in ACTIVE):
                raise ValueError("Only active matches can be pinned")
            self.pinned = match_id
        elif action == "add_widget":
            team = payload.get("team")
            if not isinstance(team, str) or team not in self.teams or len(self.widgets) >= 12:
                raise ValueError("Choose a valid club; at most 12 widgets are allowed")
            number = max((w['number'] for w in self.widgets), default=0) + 1
            item = vacant(instance({"id": uuid.uuid4().hex, "team": team, "number": number}), self.widgets, self.monitors)
            if not item:
                raise ValueError("No free position on this monitor")
            widgets = self.widgets + [item]
            self._commit_widgets(widgets)
        elif action == "remove_widget":
            instance_id = payload.get("id")
            if not any(w["id"] == instance_id for w in self.widgets):
                raise ValueError("Unknown widget instance")
            self._commit_widgets([w for w in self.widgets if w["id"] != instance_id])
        elif action in {"set_playing", "set_animations"}:
            value = payload.get("value")
            if type(value) is not bool:
                raise ValueError("Expected a boolean")
            if action == "set_playing":
                self.playing = value
            else:
                self.animations = value
                self._save()
        elif action == "reset":
            with self.store.db:
                self.store.db.execute("DELETE FROM event_journal")
                self.store.db.execute("DELETE FROM match_baseline")
            self.hub.history = []
            self.reset()
        elif action == "open":
            if not match:
                raise ValueError("Unknown match")
            self.open_request = {"id": uuid.uuid4().hex, "fixture_id": match_id}
        else:
            raise ValueError("Unknown command")
        self._select()
        self.revision += 1
        return self.snapshot()

    def release_details(self, consumer, fixture=None):
        for ident in list(self.detail_consumers):
            if fixture is not None and ident != fixture:
                continue
            self.detail_consumers[ident].discard(consumer)
            if not self.detail_consumers[ident]:
                self.detail_consumers.pop(ident)
                if self.detail_release_handler:
                    self.detail_release_handler(ident)

    def emit_event(self, match, kind, text, **values):
        selected = self.selected
        followed = {r[5:] for r in self.priorities if r.startswith("club:")}
        side_team = values.get("team")
        conceded = kind == "goal" and side_team is not None and side_team not in followed and len(followed.intersection({match["home"], match["away"]})) == 1
        event = self.hub.record(match["id"], kind, text, selected=selected,
            score={"home": match["home_score"], "away": match["away_score"]}, minute=match.get("minute"),
            fresh_demo=not self.real, conceded=conceded, genuine=not self.real, **values)
        self.events = self.hub.history[-20:]
        if event and match["id"] in self.details:
            detail = copy.deepcopy(self.details[match["id"]])
            detail["events"] = [e for e in detail["events"] if e.get("id") != event["id"]] + [event]
            detail["events"] = detail["events"][-200:]
            detail["capabilities"]["events"] = True
            self.details[match["id"]] = reconcile_details(detail)
        return event

    def _commit_widgets(self, widgets):
        try:
            self._save(widgets=widgets)
        except sqlite3.Error as error:
            raise ValueError("Could not save the layout. Previous placement is unchanged.") from error
        self.layout_undo = (copy.deepcopy(self.widgets), self.clock() + 6)
        self.widgets = widgets
        if self.artwork_handler:
            self.artwork_handler()

    def _widget_command(self, action, payload):
        if action == "undo_layout":
            if not self.layout_undo or self.clock() >= self.layout_undo[1]:
                raise ValueError("Layout Undo has expired")
            widgets = repair_layout(copy.deepcopy(self.layout_undo[0]), self.monitors)
            self._save(widgets=widgets)
            self.widgets = widgets
            self.layout_undo = None
            return
        widgets = copy.deepcopy(self.widgets)
        item = next((w for w in widgets if w["id"] == payload.get("id")), None)
        if item is None:
            raise ValueError("Unknown widget instance")
        if action == 'set_widget_image':
            from .media import import_background
            item.update(import_background(payload.get('path')))
            validate_widget(item)
        elif action == "duplicate_widget":
            if len(widgets) >= 12:
                raise ValueError("At most 12 widgets are allowed")
            item = vacant({**item, "id": uuid.uuid4().hex, "number": max(w['number'] for w in widgets)+1}, widgets, self.monitors)
            if not item:
                raise ValueError("No free position on this monitor")
            widgets.append(item)
        else:
            changes = payload.get("values")
            if not isinstance(changes, dict) or set(changes) - {"team", "monitor", "x", "y", "color", "border_color", "image_fit", "text_color"}:
                raise ValueError("Invalid widget settings")
            if any(key in changes for key in ("x", "y", "monitor")) and not self.edit_mode:
                raise ValueError("Unlock desktop editing before moving a widget")
            item.update(changes)
            validate_widget(item)
            if not available(item, widgets, self.monitors):
                raise ValueError("That position overlaps another card")
            if item["team"] not in self.teams:
                raise ValueError("Unknown club")
        self._commit_widgets(widgets)


def panel_text(state):
    match = next((m for m in state["matches"] if m["id"] == state["selected"]), None)
    if not match:
        return "⚽  None of your clubs is playing"
    home, away = (state["teams"][match[side]]["short"] for side in ("home", "away"))
    score = lambda side: "—" if match[f"{side}_score"] is None else match[f"{side}_score"]
    phase = f"{match['minute']}′" if match.get("minute") is not None else match["status"].replace("_", " ")
    return f"{home} {score('home')}–{score('away')} {away} · {phase}"
