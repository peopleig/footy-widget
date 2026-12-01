"""Recent W/D/L from finished authoritative results, oldest to newest."""


def recent_form(matches, teams):
    results = {team: [] for team in teams}
    for match in sorted(matches, key=lambda m: (m.get("kickoff") or "", m["id"])):
        home, away = match.get("home_score"), match.get("away_score")
        if match.get("status") != "FINISHED" or home is None or away is None:
            continue
        for side, own, other in (("home", home, away), ("away", away, home)):
            team = match[side]
            if team in results:
                results[team].append("W" if own > other else "L" if own < other else "D")
    return {key: "".join(values[-5:]) for key, values in results.items() if values}
