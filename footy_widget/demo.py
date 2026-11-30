"""Synthetic examples. These are deliberately NOT current football results."""

TEAMS = {
    "ars": {"name": "Arsenal", "short": "ARS", "colour": "coral", "league": "pl", "position": 2},
    "che": {"name": "Chelsea", "short": "CHE", "colour": "blue", "league": "pl", "position": 6},
    "bar": {"name": "Barcelona", "short": "BAR", "colour": "purple", "league": "laliga", "position": 1},
    "atm": {"name": "Atlético", "short": "ATM", "colour": "coral", "league": "laliga", "position": 3},
    "liv": {"name": "Liverpool", "short": "LIV", "colour": "coral", "league": "pl", "position": 1},
    "bha": {"name": "Brighton", "short": "BHA", "colour": "blue", "league": "pl", "position": 8},
}

LEAGUES = {"pl": "Premier League", "laliga": "La Liga"}
RULES = {**{f"club:{key}": value["name"] for key, value in TEAMS.items()},
         **{f"league:{key}": value for key, value in LEAGUES.items()}}
DEFAULT_PRIORITIES = ["club:ars", "club:bar", "club:liv"]


def fixtures():
    return [
        {"id": "demo:ars-che", "home": "ars", "away": "che", "league": "pl",
         "home_score": 2, "away_score": 1, "minute": 67, "status": "LIVE",
         "kickoff": "2026-12-05T15:00:00Z"},
        {"id": "demo:bar-atm", "home": "bar", "away": "atm", "league": "laliga",
         "home_score": 1, "away_score": 1, "minute": 56, "status": "LIVE",
         "kickoff": "2026-12-05T15:15:00Z"},
        {"id": "demo:liv-bha", "home": "liv", "away": "bha", "league": "pl",
         "home_score": None, "away_score": None, "minute": None, "status": "UPCOMING",
         "kickoff": "2026-12-06T16:30:00Z"},
    ]


TABLES = {
    "pl": [
        {"team": "Liverpool", "id": "liv", "p": 14, "w": 10, "d": 3, "l": 1, "gf": 29, "ga": 12, "pts": 33, "form": "WWDWW"},
        {"team": "Arsenal", "id": "ars", "p": 14, "w": 10, "d": 2, "l": 2, "gf": 28, "ga": 11, "pts": 32, "form": "WDWWW"},
        {"team": "Manchester City", "id": "mci", "p": 14, "w": 9, "d": 3, "l": 2, "gf": 31, "ga": 16, "pts": 30, "form": "WWLDW"},
        {"team": "Newcastle", "id": "new", "p": 14, "w": 8, "d": 3, "l": 3, "gf": 25, "ga": 15, "pts": 27, "form": "DWWLW"},
        {"team": "Aston Villa", "id": "avl", "p": 14, "w": 7, "d": 4, "l": 3, "gf": 23, "ga": 17, "pts": 25, "form": "WDDWW"},
        {"team": "Chelsea", "id": "che", "p": 14, "w": 7, "d": 3, "l": 4, "gf": 26, "ga": 20, "pts": 24, "form": "LWWDL"},
    ],
    "laliga": [
        {"team": "Barcelona", "id": "bar", "p": 15, "w": 11, "d": 2, "l": 2, "gf": 38, "ga": 14, "pts": 35, "form": "WWDWW"},
        {"team": "Real Madrid", "id": "rma", "p": 15, "w": 10, "d": 3, "l": 2, "gf": 33, "ga": 14, "pts": 33, "form": "DWWWW"},
        {"team": "Atlético", "id": "atm", "p": 15, "w": 9, "d": 4, "l": 2, "gf": 26, "ga": 12, "pts": 31, "form": "WWDDW"},
        {"team": "Athletic Club", "id": "ath", "p": 15, "w": 8, "d": 3, "l": 4, "gf": 24, "ga": 18, "pts": 27, "form": "WLWDW"},
    ],
}

# Fictional players avoid suggesting this is a current real-world squad.
PLAYERS = [
    (1, "A. Reed", "Goalkeeper", .50, .87),
    (2, "J. Cole", "Right back", .16, .66),
    (4, "M. Silva", "Centre back", .39, .69),
    (5, "L. Hart", "Centre back", .63, .69),
    (3, "T. Evans", "Left back", .85, .66),
    (8, "R. Vega", "Midfielder", .25, .45),
    (6, "S. Park", "Midfielder", .50, .49),
    (10, "N. Costa", "Midfielder", .75, .45),
    (7, "E. Khan", "Right wing", .19, .23),
    (9, "O. Martin", "Striker", .50, .19),
    (11, "C. Rossi", "Left wing", .81, .23),
]
