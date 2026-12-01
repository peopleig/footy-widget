"""One quota ledger and bounded resource cache per shared service."""
import json
import time
from contextlib import contextmanager


class DataCache:
    MAX_BYTES = 2_000_000

    def __init__(self, db):
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS resources (path TEXT PRIMARY KEY, body TEXT NOT NULL, fetched REAL NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS quota (id INTEGER PRIMARY KEY CHECK(id=1), remaining INTEGER, reset REAL, blocked REAL, failures INTEGER)")
        db.execute("INSERT OR IGNORE INTO quota VALUES (1, 10, 0, 0, 0)")
        db.commit()

    def get(self, path):
        row = self.db.execute("SELECT body, fetched FROM resources WHERE path=?", (path,)).fetchone()
        return (json.loads(row[0]), row[1]) if row else None

    def put(self, path, body, now):
        raw = json.dumps(body)
        if len(raw.encode()) > self.MAX_BYTES:
            raise ValueError("Provider response exceeds cache size limit")
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO resources VALUES (?, ?, ?)", (path, raw, now))
            self.db.execute("DELETE FROM resources WHERE path NOT IN (SELECT path FROM resources ORDER BY fetched DESC LIMIT 32)")

    def quota(self):
        remaining, reset, blocked, failures = self.db.execute("SELECT remaining, reset, blocked, failures FROM quota WHERE id=1").fetchone()
        return dict(remaining=remaining, reset=reset, blocked=blocked, failures=failures)

    def charge(self, now, manual=False):
        # BEGIN IMMEDIATE also guards allowance across restarts/independent processes.
        with self.transaction():
            quota = self.quota()
            if now >= quota["reset"]:
                quota.update(remaining=10, reset=now + 60)
            allowed = now >= quota["blocked"] and quota["remaining"] > (0 if manual else 2)
            if allowed:
                quota["remaining"] -= 1
            self.db.execute("UPDATE quota SET remaining=?, reset=? WHERE id=1", (quota["remaining"], quota["reset"]))
        return allowed

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def reconcile(self, headers, status, now):
        headers = {k.lower(): v for k, v in headers.items()}
        quota = self.quota()
        try:
            available = max(0, min(10, int(headers["x-requestsavailable"])))
            quota["remaining"] = min(quota["remaining"], available)
        except (KeyError, TypeError, ValueError):
            pass
        try:
            quota["reset"] = now + min(3600, max(1, int(headers["x-requestcounter-reset"])))
        except (KeyError, TypeError, ValueError):
            pass
        if status == 429 or status == 0 or status >= 500:
            quota["failures"] = min(8, quota["failures"] + 1)
            try:
                retry = float(headers.get("retry-after", 0))
            except ValueError:
                retry = 0
            quota["blocked"] = now + min(3600, max(30 * 2 ** (quota["failures"] - 1), retry))
        elif status < 400:
            quota.update(failures=0, blocked=0)
        with self.db:
            self.db.execute("UPDATE quota SET remaining=:remaining, reset=:reset, blocked=:blocked, failures=:failures WHERE id=1", quota)


class SoupTransport:
    def __init__(self, token):
        import gi
        gi.require_version("Soup", "3.0")
        from gi.repository import Gio, Soup
        self.Gio, self.Soup = Gio, Soup
        self.session = Soup.Session(timeout=20, user_agent="FootyWidget/0.2 (personal desktop app)")
        self.token = token
        self.cancel = Gio.Cancellable()

    def get(self, path, completed):
        from .provider import BASE_URL
        message = self.Soup.Message.new("GET", BASE_URL + path)
        message.get_request_headers().append("X-Auth-Token", self.token)
        # Streaming read limits memory as well as cached response size.
        def opened(session, result):
            try:
                stream = session.send_finish(result)
                headers = {}
                for name in ("X-RequestsAvailable", "X-RequestCounter-Reset", "Retry-After"):
                    value = message.get_response_headers().get_one(name)
                    if value is not None:
                        headers[name] = value
                chunks = bytearray()

                def read_finished(source, read_result):
                    try:
                        data = source.read_bytes_finish(read_result).get_data()
                        if data:
                            chunks.extend(data)
                            if len(chunks) > DataCache.MAX_BYTES:
                                raise ValueError("Response too large")
                            source.read_bytes_async(65536, 0, self.cancel, read_finished)
                        else:
                            source.close(None)
                            completed(message.get_status(), headers, json.loads(chunks) if chunks else {})
                    except Exception:
                        source.close(None)
                        completed(0, headers, {})
                stream.read_bytes_async(65536, 0, self.cancel, read_finished)
            except Exception:
                completed(0, {}, {})
        self.session.send_async(message, 0, self.cancel, opened)

    def cancel_pending(self):
        self.cancel.cancel()
        self.session.abort()
        self.cancel = self.Gio.Cancellable()

    def close(self):
        self.cancel.cancel()
        self.session.abort()


class Scheduler:
    """Resource deduplication, manual refresh, retries and polling have one owner."""
    def __init__(self, engine, transport, publish, competitions=("PL", "PD", "CL", "BL1", "BSA"), clock=time.time):
        import re
        if not competitions or len(competitions) > 12 or any(not re.fullmatch(r"[A-Z0-9]{2,4}", c) for c in competitions):
            raise ValueError("Choose up to 12 valid competition codes")
        self.engine, self.transport, self.publish = engine, transport, publish
        self.cache = DataCache(engine.store.db)
        self.competitions, self.clock = tuple(dict.fromkeys(competitions)), clock
        self.pending = False
        self.closed = False
        self.timer = None
        self.denied = set()
        self.last_manual = 0
        self.request_count = 0
        self.context = dict(locked=False, suspended=False, battery_saver=False, inactive=False)
        self.connections = []
        self.subscriptions = []
        self.held_lock = None
        self.detail_requests = []
        self.club_requests = []
        self.generation = 0
        self.started = False
        self.final_until = 0
        self.dirty_standings = set()
        self.enrichment = None

    def paths(self):
        from datetime import datetime, timedelta, timezone
        today = datetime.fromtimestamp(self.clock(), timezone.utc).date()
        matches = f"/matches?competitions={','.join(self.competitions)}&dateFrom={today - timedelta(days=2)}&dateTo={today + timedelta(days=7)}"
        # This endpoint rejects date windows over ten days. Cache four bounded
        # windows rather than requesting an invalid multi-week period.
        forms = [f"/matches?competitions={','.join(self.competitions)}&status=FINISHED&dateFrom={today - timedelta(days=end)}&dateTo={today - timedelta(days=end-10)}"
                 for end in (10, 20, 30, 40)]
        return [matches] + [f"/competitions/{code}/standings" for code in self.competitions] + list(self.detail_requests) + list(self.club_requests) + forms

    def start(self):
        from gi.repository import GLib
        # Local real mode is exclusive too: it must not silently multiply streams.
        import fcntl
        import os
        filename = self.engine.store.db.execute("PRAGMA database_list").fetchone()[2]
        if filename:
            self.held_lock = open(filename + ".fetch.lock", "a")
            try:
                fcntl.flock(self.held_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self.held_lock.close()
                self.held_lock = None
                raise RuntimeError("A real-data engine already owns this state file. Connect over D-Bus instead of starting another local client.")
            os.chmod(filename + ".fetch.lock", 0o600)
        for path in self.paths():
            saved = self.cached(path)
            if saved:
                try:
                    self.apply(path, saved[0], saved[1])
                    if path.startswith("/matches?"):
                        self.engine.freshness.update(status="delayed", message="Cached data")
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                    pass
        self.started = True
        self.install_policy_monitors()
        self.initial_timer = GLib.timeout_add_seconds(2, self._initial_tick)

    def request_detail(self, fixture_id):
        from .provider import PREFIX
        prefix = f"{PREFIX}:fixture:"
        if not fixture_id.startswith(prefix) or not fixture_id[len(prefix):].isdigit():
            raise ValueError("Unknown provider fixture")
        path = "/matches/" + fixture_id[len(prefix):]
        if path not in self.detail_requests:
            self.detail_requests = (self.detail_requests + [path])[-12:]
        if self.enrichment:
            self.enrichment.request_detail(fixture_id)
        saved = self.cache.get(path)
        if saved:
            self.apply(path, saved[0], saved[1])
            self.notify()
        self.tick()

    def request_club(self, team_id):
        ident = team_id.rsplit(':',1)[-1]
        if not ident.isdigit(): raise ValueError('Unknown provider club')
        path = '/teams/'+ident+'/matches?status=FINISHED&limit=5'
        self.club_requests = (self.club_requests + [path])[-12:] if path not in self.club_requests else self.club_requests
        if self.enrichment: self.enrichment.request_club(team_id)
        saved = self.cache.get(path)
        if saved: self.apply(path,saved[0],saved[1]); self.notify()
        self.tick()

    def release_detail(self, fixture_id):
        path = "/matches/" + fixture_id.rsplit(":", 1)[-1]
        self.detail_requests = [value for value in self.detail_requests if value != path]

    def pause_requests(self):
        # Any completion already queued by libsoup belongs to the old generation.
        self.generation += 1
        self.pending = False
        if self.transport and hasattr(self.transport, "cancel_pending"):
            self.transport.cancel_pending()

    def cached(self, path):
        saved = self.cache.get(path)
        if saved is None and path.startswith("/matches?") and "status=FINISHED" not in path:
            prefix = path.split("&dateFrom=", 1)[0] + "&dateFrom=%"
            row = self.cache.db.execute("SELECT body, fetched FROM resources WHERE path LIKE ? ORDER BY fetched DESC LIMIT 1", (prefix,)).fetchone()
            saved = (json.loads(row[0]), row[1]) if row else None
        return saved

    def interval(self, path):
        from .scheduling import watch_window
        if path.startswith("/matches/"):
            match = self.engine.fixture('football-data.org:fixture:'+path.rsplit('/',1)[-1])
            return 7*86400 if match and match['status']=='FINISHED' else 600
        if path.startswith("/teams/"): return 86400
        if path.startswith("/competitions/"):
            return 6 * 3600 if self.context.get("gui_open", False) else 86400
        active, kickoff = watch_window(self.engine, self.clock())
        return (120 if active or self.clock() < self.final_until else 86400) * (4 if self.context["battery_saver"] or self.context["inactive"] else 1)

    def deadline(self, path, saved):
        from .scheduling import fixture_deadline
        now = self.clock()
        if saved is None:
            return now
        if "status=FINISHED" in path:
            return saved[1] + 86400
        if path.startswith("/matches?"):
            return fixture_deadline(self.engine, saved[1], now,
                slow=self.context["battery_saver"] or self.context["inactive"], final_until=self.final_until)
        if path in self.dirty_standings:
            return now
        return saved[1] + self.interval(path)

    def _initial_tick(self):
        self.initial_timer = None
        self.tick()
        return False

    def _wake(self):
        self.timer = None
        self.tick()
        return False

    def arm(self):
        from gi.repository import GLib
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None
        if (not self.started or self.closed or self.pending or self.transport is None or not self.engine.tracking_enabled
                or self.context.get("tracking_paused", False) or self.context["locked"] or self.context["suspended"]):
            return
        now = self.clock()
        quota = self.cache.quota()
        if quota["blocked"] > now:
            due = quota["blocked"]
        elif quota["remaining"] <= 2 and quota["reset"] > now:
            due = quota["reset"]
        else:
            deadlines = [self.deadline(path, self.cached(path)) for path in self.paths() if path not in self.denied]
            if not deadlines:
                return
            due = min(deadlines)
            extra = self.enrichment.next_deadline() if self.enrichment else None
            if extra is not None: due = min(due, extra)
        self.engine.freshness["next_check_at"] = due
        self.timer = GLib.timeout_add_seconds(max(1, min(86400, round(due - now))), self._wake)

    def reschedule(self):
        if not self.closed:
            self.arm()

    def tick(self, manual=False):
        if self.closed:
            return False
        now = self.clock()
        if self.enrichment and not any(self.context[k] for k in ('locked','suspended')) and not self.context.get('tracking_paused'):
            self.enrichment.watch()
        self.engine.freshness["stale"] = self.engine.freshness.get("updated_at") is not None and now - self.engine.freshness["updated_at"] > max(300, self.interval(self.paths()[0]) * 2)
        from datetime import datetime
        from .scheduling import ACTIVE
        if any(m["status"] in ACTIVE and m.get("kickoff") and now - datetime.fromisoformat(m["kickoff"].replace("Z", "+00:00")).timestamp() > 6 * 3600 for m in self.engine.matches):
            self.engine.freshness["stale"] = True
        if self.transport is None:
            self.engine.freshness.update(status="unavailable", message="Add FOOTBALL_DATA_API_KEY to .env, then restart in real mode")
            self.notify()
            self.arm()
            return True
        self.engine.freshness["quota"] = self.cache.quota()
        if not self.engine.tracking_enabled or self.context.get("tracking_paused", False) or self.pending or self.context["locked"] or self.context["suspended"]:
            self.arm()
            return True
        if self.cache.quota()["blocked"] > now:
            self.notify()
            self.arm()
            return True
        if manual and now - self.last_manual < 30:
            return True
        if manual:
            self.last_manual = now
        for path in self.paths():
            saved = self.cached(path)
            due = now if saved is None or path in self.dirty_standings else saved[1] + 30 if manual else self.deadline(path, saved)
            if path in self.denied or due > now:
                continue
            # Finals/overrun may consume the two calls held back from background work.
            from .domain import ACTIVE
            final_check = path.startswith("/matches?") and any(
                m["status"] in ACTIVE and ((m.get("minute") or 0) >= 85 or m["status"] in {"EXTRA_TIME", "PENALTIES"})
                for m in self.engine.matches)
            if not self.cache.charge(now, manual=manual or final_check):
                self.engine.freshness.update(status="quota", message="Request allowance reserved or exhausted; waiting for reset")
                self.notify()
                self.arm()
                return True
            self.pending = True
            self.request_count += 1
            self.engine.freshness["session_requests"] = self.request_count
            generation = self.generation
            self.transport.get(path, lambda status, headers, body, p=path, g=generation: self.received(p, status, headers, body) if g == self.generation else None)
            return True
        self.arm()
        self.notify()
        return True

    def apply(self, path, body, fetched):
        from .provider import normalize_matches, normalize_standings, normalize_details
        if path.startswith("/matches/"):
            data = normalize_details(body, fetched)
        else:
            data = normalize_matches(body) if path.startswith(("/matches?", "/teams/")) else normalize_standings(body)
        if "status=FINISHED" in path:
            data["form_matches"] = data.pop("matches")
        if "matches" in data:
            previous = {m["id"]: m["status"] for m in self.engine.matches}
            from .scheduling import ACTIVE
            for match in data["matches"]:
                if match["status"] == "FINISHED" and previous.get(match["id"]) in ACTIVE:
                    self.final_until = self.clock() + 300
                    for code in self.competitions:
                        self.dirty_standings.add(f"/competitions/{code}/standings")
        if self.enrichment and 'details' in data:
            from .enrichment import merge_details
            for ident, details in data['details'].items():
                if ident in self.enrichment.supplements:
                    data['details'][ident] = merge_details(details, self.enrichment.supplements[ident])
        self.engine.apply_real(data, fetched, resource=path)

    def received(self, path, status, headers, body):
        if self.closed:
            return
        self.pending = False
        now = self.clock()
        self.cache.reconcile(headers, status, now)
        # Persist only quota headers; no authentication identifiers or body errors.
        self.engine.freshness["response_headers"] = {k: v for k, v in headers.items() if k.lower() in {"x-requestsavailable", "x-requestcounter-reset", "retry-after"}}
        if status == 200:
            try:
                self.apply(path, body, now)
                self.cache.put(path, body, now)
                self.dirty_standings.discard(path)
                self.engine.freshness.update(status="delayed", message="Data available")
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                self.engine.freshness.update(status="unavailable", message="Unsupported provider response; keeping last good data")
                self.cache.reconcile({}, 0, now)
        elif 400 <= status < 500 and status != 429:
            self.denied.add(path)
            self.engine.freshness.update(status="unavailable", message=f"HTTP {status}: key or endpoint access unavailable; automatic retries stopped")
            self.engine.resource_status[path] = f"Unavailable (HTTP {status})"
        else:
            self.engine.freshness.update(status="offline" if status == 0 else "delayed", message=f"{'Network unavailable' if status == 0 else 'HTTP ' + str(status)} · backing off; keeping cached data")
        self.notify()
        # Fill each distinct resource once, respecting quota and failure backoff.
        self.tick()

    def notify(self):
        self.engine.freshness["quota"] = self.cache.quota()
        if self.enrichment:
            self.enrichment.badges()
        self.engine.revision += 1
        self.publish(self.engine.snapshot())

    def set_context(self, **values):
        if self.closed:
            return
        was_paused = self.context["locked"] or self.context["suspended"]
        self.context.update(values)
        self.engine.hub.configure(**{k: v for k, v in values.items() if k in self.engine.hub.context})
        if not was_paused and (self.context["locked"] or self.context["suspended"]):
            self.pause_requests()
        self.engine.freshness["paused"] = self.context["locked"] or self.context["suspended"]
        self.arm()
        self.notify()

    def install_policy_monitors(self):
        from gi.repository import Gio, GLib
        # Missing desktop services must never prevent cached browsing.
        for bus, name, path, interface, signal, field in [
            (Gio.BusType.SESSION, "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver", "ActiveChanged", "locked"),
            (Gio.BusType.SESSION, "org.gnome.SessionManager", "/org/gnome/SessionManager/Presence", "org.gnome.SessionManager.Presence", "StatusChanged", "inactive"),
            (Gio.BusType.SYSTEM, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep", "suspended"),
        ]:
            try:
                connection = Gio.bus_get_sync(bus, None)
                def changed(conn, sender, object_path, iface, member, params, f=field):
                    value = params.unpack()[0]
                    self.set_context(**{f: value == 3 if f == "inactive" else bool(value)})
                ident = connection.signal_subscribe(name, interface, signal, path, None, Gio.DBusSignalFlags.NONE, changed)
                self.subscriptions.append((connection, ident))
                if field in {"locked", "inactive"}:
                    def initial(conn, result, f=field):
                        try:
                            value = conn.call_finish(result).unpack()[0]
                            if f == "inactive":
                                value = value.unpack() if hasattr(value, "unpack") else value
                            self.set_context(**{f: value == 3 if f == "inactive" else bool(value)})
                        except GLib.Error:
                            pass
                    connection.call(name, path, interface if field == "locked" else "org.freedesktop.DBus.Properties",
                        "GetActive" if field == "locked" else "Get",
                        None if field == "locked" else GLib.Variant("(ss)", (interface, "status")), None,
                        Gio.DBusCallFlags.NO_AUTO_START, 1500, None, initial)
            except GLib.Error:
                pass
        try:
            self.power = Gio.PowerProfileMonitor.dup_default()
            ident = self.power.connect("notify::power-saver-enabled", lambda monitor, prop: self.set_context(battery_saver=monitor.get_power_saver_enabled()))
            self.connections.append((self.power, ident))
            self.context["battery_saver"] = self.power.get_power_saver_enabled()
        except (AttributeError, GLib.Error):
            pass

    def close(self):
        from gi.repository import GLib
        self.closed = True
        if self.enrichment:
            self.enrichment.close()
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        if getattr(self, "initial_timer", None):
            # Initial callback clears itself before the repeating timer is relevant.
            source = GLib.MainContext.default().find_source_by_id(self.initial_timer)
            if source:
                GLib.source_remove(self.initial_timer)
        if self.transport:
            self.transport.close()
        for connection, ident in self.subscriptions:
            connection.signal_unsubscribe(ident)
        for obj, ident in self.connections:
            obj.disconnect(ident)
        if self.held_lock:
            self.held_lock.close()


def attach_real(engine, publish):
    import os
    from .config import Credentials, load_env
    load_env()
    token = Credentials().get()
    scheduler = Scheduler(engine, SoupTransport(token) if token else None, publish,
                          tuple(os.environ.get("FOOTY_COMPETITIONS", "PL,PD,CL,BL1,BSA").split(",")))
    from .enrichment import Enrichment
    scheduler.enrichment = Enrichment(engine, publish)
    engine.artwork_handler = scheduler.enrichment.badges
    engine.club_handler = scheduler.request_club
    engine.refresh_handler = lambda: scheduler.tick(manual=True)
    engine.detail_handler = scheduler.request_detail
    engine.detail_release_handler = scheduler.release_detail
    scheduler.start()
    scheduler.enrichment.badges()
    return scheduler
