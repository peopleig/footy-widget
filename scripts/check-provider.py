#!/usr/bin/python3
"""Opt-in, sequential entitlement check (up to eight requests by default). Never prints tokens."""
import argparse
import json
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gi.repository import GLib
from footy_widget.config import Credentials, load_env
from footy_widget.domain import Engine
from footy_widget.network import DataCache, SoupTransport
from footy_widget.provider import normalize_matches, normalize_standings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=Path(".runtime/provider-check.json"))
    args = parser.parse_args()
    load_env()
    token = Credentials().get()
    if not token:
        parser.exit(1, "FOOTBALL_DATA_API_KEY is missing. Add it to .env.\n")
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "provider": "football-data.org",
              "endpoints": []}
    paths = ["/matches?competitions=PL,PD,CL"]
    for code in ("PL", "PD", "CL"):
        paths += [f"/competitions/{code}", f"/competitions/{code}/standings"]
    loop = GLib.MainLoop()
    transport = SoupTransport(token)
    with tempfile.TemporaryDirectory() as directory:
        engine = Engine(str(Path(directory) / "check.sqlite3"), provider="football-data.org")
        cache = DataCache(engine.store.db)
        def next_request():
            if not paths:
                loop.quit()
                return False
            if not cache.charge(time.time(), manual=True):
                GLib.timeout_add_seconds(5, next_request)
                return False
            path = paths.pop(0)
            def received(status, headers, body):
                cache.reconcile(headers, status, time.time())
                row = {"path": path, "http_status": status, "quota_headers": headers}
                if status == 200:
                    if "matches" in body:
                        normalized = normalize_matches(body)
                        row.update(fixtures=len(normalized["matches"]), seasons=sorted({m["season"] for m in normalized["matches"] if m["season"]}),
                                   statuses=sorted({m["status"] for m in normalized["matches"]}))
                        if path.startswith("/matches?") and body["matches"]:
                            paths.append(f"/matches/{body['matches'][0]['id']}")
                    if path.startswith("/matches/"):
                        row["detail_fields"] = {"home_lineup": bool(body.get("homeTeam", {}).get("lineup")),
                                                "away_lineup": bool(body.get("awayTeam", {}).get("lineup")),
                                                "goals": bool(body.get("goals")), "bookings": bool(body.get("bookings")),
                                                "home_statistics": bool(body.get("homeTeam", {}).get("statistics"))}
                    if "standings" in body:
                        normalized = normalize_standings(body)
                        row.update(groups=len(normalized["tables"]), rows=sum(map(len, normalized["tables"].values())))
                    if "currentSeason" in body:
                        season = body["currentSeason"]
                        row["current_season"] = {key: season.get(key) for key in ("id", "startDate", "endDate", "currentMatchday")}
                report["endpoints"].append(row)
                print(f"{path}: HTTP {status}", flush=True)
                if status in {0, 401, 429}:
                    loop.quit()
                else:
                    GLib.idle_add(next_request)
            transport.get(path, received)
            return False
        GLib.idle_add(next_request)
        watchdog = GLib.timeout_add_seconds(120, lambda: (loop.quit(), False)[1])
        loop.run()
        GLib.source_remove(watchdog)
        transport.close()
        engine.store.close()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Sanitized report: {args.report}")
    return 0 if len(report["endpoints"]) >= 7 and all(r["http_status"] == 200 for r in report["endpoints"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
