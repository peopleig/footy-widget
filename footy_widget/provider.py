"""football-data.org v4 normalization. No GI, network, or invented match data."""
from datetime import datetime, timezone

PREFIX = "football-data.org"
BASE_URL = "https://api.football-data.org/v4"
CAPABILITIES = {"fixtures": True, "standings": True, "lineups": False,
                "events": False, "player_stats": False, "team_stats": False}
STATUSES = {"SCHEDULED": "UPCOMING", "TIMED": "UPCOMING", "IN_PLAY": "LIVE",
            "PAUSED": "HALFTIME", "EXTRA_TIME": "EXTRA_TIME", "PENALTY_SHOOTOUT": "PENALTIES",
            "FINISHED": "FINISHED", "SUSPENDED": "SUSPENDED", "POSTPONED": "POSTPONED",
            "CANCELLED": "CANCELLED", "AWARDED": "AWARDED"}
DEFAULT_TEAMS = {57: ("Arsenal", "ARS", 2021), 61: ("Chelsea", "CHE", 2021),
                 64: ("Liverpool", "LIV", 2021), 397: ("Brighton", "BHA", 2021),
                 81: ("Barcelona", "BAR", 2014), 78: ("Atlético", "ATM", 2014)}
DEFAULT_LEAGUES = {2021: "Premier League", 2014: "La Liga", 2001: "Champions League", 2002: "Bundesliga", 2013: "Campeonato Brasileiro Série A"}


def qualified(kind, value):
    if value is None:
        return None
    return f"{PREFIX}:{kind}:{value}"


def utc_timestamp(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Provider returned a timestamp without timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def team(value, league=None):
    return {"name": value.get("shortName") or value.get("name") or "Unknown club",
            "short": value.get("tla") or (value.get("name") or "?")[:3].upper(),
            "colour": "blue", "position": None, "league": league, "crest_url": value.get("crest")}


def defaults():
    teams = {qualified("team", key): team({"name": name, "tla": short}, qualified("competition", league))
             for key, (name, short, league) in DEFAULT_TEAMS.items()}
    leagues = {qualified("competition", key): name for key, name in DEFAULT_LEAGUES.items()}
    order = [f"club:{qualified('team', key)}" for key in (57, 81, 64)]
    return teams, leagues, order


def normalize_matches(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("matches"), list) or len(payload["matches"]) > 500:
        raise ValueError("Expected a bounded provider match list")
    matches, teams, leagues = [], {}, {}
    for value in payload["matches"]:
        competition = value["competition"]
        league = qualified("competition", competition["id"])
        leagues[league] = competition["name"]
        for side in ("homeTeam", "awayTeam"):
            item = value[side]
            teams[qualified("team", item["id"])] = team(item, league if competition.get("type", "LEAGUE") == "LEAGUE" else None)
        score = value.get("score") or {}
        full = score.get("fullTime") or {}
        # Free tier may omit minutes entirely; do not infer them from wall-clock time.
        matches.append({"id": qualified("fixture", value["id"]),
            "season": qualified("season", (value.get("season") or {}).get("id")),
            "home": qualified("team", value["homeTeam"]["id"]),
            "away": qualified("team", value["awayTeam"]["id"]), "league": league,
            "status": STATUSES.get(value.get("status"), "UNKNOWN"),
            "kickoff": utc_timestamp(value.get("utcDate")), "minute": value.get("minute"),
            "home_score": full.get("home"), "away_score": full.get("away"),
            "half_time": score.get("halfTime"), "duration": score.get("duration"),
            "shootout": score.get("penalties"), "regular_time": score.get("regularTime"),
            "last_updated": utc_timestamp(value.get("lastUpdated")),
            "stage": value.get("stage"), "group": value.get("group"),
            "capabilities": CAPABILITIES.copy()})
    return {"matches": matches, "teams": teams, "leagues": leagues}


def normalize_standings(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("standings"), list) or len(payload["standings"]) > 64:
        raise ValueError("Expected bounded provider standings")
    competition = payload["competition"]
    league = qualified("competition", competition["id"])
    season = qualified("season", (payload.get("season") or {}).get("id"))
    tables, groups, teams = {}, {}, {}
    for index, group in enumerate(payload.get("standings", [])):
        # Keep TOTAL/HOME/AWAY and groups separate; never concatenate their ranks.
        key = f"{league}:{season}:{group.get('stage')}:{group.get('type')}:{group.get('group')}:{index}"
        if not isinstance(group.get("table"), list) or len(group["table"]) > 128:
            raise ValueError("Expected a bounded table group")
        rows = []
        for item in group["table"]:
            ident = qualified("team", item["team"]["id"])
            teams[ident] = team(item["team"], league if competition.get("type", "LEAGUE") == "LEAGUE" else None)
            if group.get("type") == "TOTAL" and competition.get("type", "LEAGUE") == "LEAGUE":
                teams[ident]["position"] = item.get("position")
            rows.append({"id": ident, "team": teams[ident]["name"], "position": item.get("position"),
                **{dest: item.get(src) for dest, src in {"p": "playedGames", "w": "won", "d": "draw",
                   "l": "lost", "gf": "goalsFor", "ga": "goalsAgainst", "gd": "goalDifference", "pts": "points"}.items()},
                "form": (item.get("form") or "—").replace(",", "")})
            if group.get("type") == "TOTAL" and competition.get("type", "LEAGUE") == "LEAGUE":
                teams[ident]["form"] = (item.get("form") or "unavailable").replace(",", "")
        tables[key] = rows
        groups[key] = {"league": league, "season": season, "stage": group.get("stage"),
                       "type": group.get("type"), "group": group.get("group"),
                       "name": " · ".join(str(v) for v in (competition["name"], group.get("stage"),
                                  group.get("group"), group.get("type")) if v)}
    return {"tables": tables, "table_groups": groups, "teams": teams,
            "leagues": {league: competition["name"]}}


def normalize_details(payload, fetched=None):
    """Use only fields the authenticated endpoint actually supplies; never infer grids."""
    from .details import normalize
    if not isinstance(payload, dict) or not isinstance(payload.get("id"), int):
        raise ValueError("Expected a match-detail response")
    result = {"lineups": {}, "players": {}, "events": [], "team_stats": {},
              "source": "football-data.org", "updated_at": fetched}
    for side, key in (("home", "homeTeam"), ("away", "awayTeam")):
        value = payload.get(key) or {}
        starters, substitutes = [], []
        for field, target in (("lineup", starters), ("bench", substitutes)):
            for item in value.get(field) or []:
                ident = qualified("player", item.get("id"))
                if not ident:
                    continue
                stats = item.get("statistics") or {}
                if not isinstance(stats, dict):
                    stats = {}
                player = {"id": ident, "name": item.get("name") or "Unknown player", "number": item.get("shirtNumber"),
                          "position": item.get("position") or "Position unavailable", "stats": stats}
                result["players"][ident] = player
                target.append({"id": ident})
        if starters or substitutes:
            result["lineups"][side] = {"formation": value.get("formation"), "starters": starters, "substitutes": substitutes}
        for name, amount in (value.get("statistics") or {}).items():
            result["team_stats"].setdefault(name, {"home": None, "away": None})[side] = amount
    for field, kind in (("goals", "goal"), ("bookings", "yellow"), ("substitutions", "substitution")):
        for index, item in enumerate(payload.get(field) or []):
            card = item.get("card")
            event_kind = {"RED": "red", "YELLOW_RED": "second_yellow"}.get(card, kind)
            player = item.get("scorer") or item.get("player") or {}
            result["events"].append({"id": qualified("event", item.get("id") or f"{payload['id']}:{field}:{index}"),
                "kind": event_kind, "minute": item.get("minute"), "added_time": item.get("injuryTime"),
                "player_id": qualified("player", player.get("id")), "player": player.get("name"),
                "team": qualified("team", (item.get("team") or {}).get("id")),
                "player_in": qualified("player", (item.get("playerIn") or {}).get("id")),
                "player_out": qualified("player", (item.get("playerOut") or {}).get("id")),
                "detail": item.get("type"), "score": item.get("score"), "genuine": True})
    return {"details": {qualified("fixture", payload["id"]): normalize(result)}}
