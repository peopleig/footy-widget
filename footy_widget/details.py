"""Capability-aware, cached match details; no UI or network access here."""
import copy
import json

CAPS = ("lineups", "events", "team_stats", "player_stats")


def empty():
    return {"capabilities": {key: False for key in CAPS}, "lineups": {}, "players": {},
            "events": [], "team_stats": {}, "source": "Not available from this feed"}


def has_grid(lineup):
    starters = lineup.get("starters", [])
    return bool(starters) and bool(lineup.get("formation")) and all(
        isinstance(p.get("grid"), (list, tuple)) and len(p["grid"]) == 2
        and all(type(v) in (int, float) and 0 <= v <= 1 for v in p["grid"]) for p in starters)


def normalize(value):
    """Bound normalized providers/replays and retain missing statistics as None."""
    result = empty()
    if len(json.dumps(value).encode()) > 65536:
        raise ValueError("Match details exceed the bounded snapshot size")
    if not isinstance(value, dict):
        raise ValueError("Expected match details")
    players = value.get("players", {})
    if not isinstance(players, dict) or len(players) > 80:
        raise ValueError("Too many players")
    result["players"] = copy.deepcopy(players)
    for key, player in result["players"].items():
        if not isinstance(key, str) or not isinstance(player, dict) or not isinstance(player.get("name"), str):
            raise ValueError("Invalid player")
        player.setdefault("stats", {})
        if not isinstance(player["stats"], dict) or len(player["stats"]) > 32:
            raise ValueError("Invalid player statistics")
    for side, lineup in value.get("lineups", {}).items():
        if side not in {"home", "away"} or not isinstance(lineup, dict):
            raise ValueError("Invalid lineup side")
        if any(not isinstance(lineup.get(key, []), list) or len(lineup.get(key, [])) > 30 for key in ("starters", "substitutes")):
            raise ValueError("Invalid lineup list")
        result["lineups"][side] = copy.deepcopy(lineup)
        for player in lineup.get("starters", []) + lineup.get("substitutes", []):
            if player.get("id") not in players:
                raise ValueError("Lineup player is not cached")
    events = value.get("events", [])
    if not isinstance(events, list) or len(events) > 200:
        raise ValueError("Invalid event timeline")
    result["events"] = copy.deepcopy(events)
    stats = value.get("team_stats", {})
    if not isinstance(stats, dict) or len(stats) > 32:
        raise ValueError("Invalid team statistics")
    result["team_stats"] = copy.deepcopy(stats)
    actual = {"lineups": bool(result["lineups"]), "events": bool(events),
              "player_stats": any(p.get("stats") for p in players.values()), "team_stats": bool(stats)}
    declared = value.get("capabilities", actual)
    result["capabilities"] = {key: bool(declared.get(key)) and actual[key] for key in CAPS}
    result["source"] = str(value.get("source", "Provider-supplied details"))[:160]
    result["updated_at"] = value.get("updated_at")
    return result


def reconcile(details):
    """Derive lineup annotations from authoritative current event revisions."""
    result = copy.deepcopy(details)
    for player in result["players"].values():
        player["dismissed"] = False
        player.pop("subbed_in", None)
        player.pop("subbed_out", None)
    for event in result["events"]:
        if event.get("removed"):
            continue
        kind, player_id = event.get("kind"), event.get("player_id")
        if kind in {"red", "second_yellow"} and player_id in result["players"]:
            result["players"][player_id]["dismissed"] = True
        if kind == "substitution":
            for field, label in (("player_out", "subbed_out"), ("player_in", "subbed_in")):
                if event.get(field) in result["players"]:
                    result["players"][event[field]][label] = event.get("minute")
    return result


def demo_details(fixture_id):
    from .demo import PLAYERS
    result = empty()
    result["source"] = "Synthetic replay · fictional players and statistics"
    for side in ("home", "away"):
        starters, substitutes = [], []
        for number, name, role, x, y in PLAYERS + [(18, "D. Morgan", "Forward", .5, .2), (22, "P. Lee", "Midfielder", .5, .5)]:
            ident = f"{fixture_id}:{side}:player:{number}"
            player = {"id": ident, "name": name, "number": number, "position": role,
                      "grid": [x, y], "stats": {"Minutes": 67, "Shots": number % 4,
                      "Pass completion": f"{82 + number % 12}%", "Touches": 32 + number * 2, "Rating": None}}
            result["players"][ident] = player
            (starters if number not in (18, 22) else substitutes).append({"id": ident, "grid": [x, y]})
        result["lineups"][side] = {"formation": "4–3–3", "starters": starters, "substitutes": substitutes}
    result["capabilities"].update(lineups=True, player_stats=True, team_stats=True)
    result["team_stats"] = {"Shots": {"home": 12, "away": 8}, "Possession": {"home": "56%", "away": "44%"},
                            "Offsides (aggregate only)": {"home": 2, "away": 1}}
    return normalize(result)
