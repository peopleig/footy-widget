"""Named deterministic scenarios. All scores/players/events are synthetic."""
SCENARIOS = ("normal-goal", "conceded-goal", "delayed-goal", "unknown-timing", "var-reversal", "duplicate-feed",
             "event-burst", "two-followed-teams", "yellow-card", "red-card", "own-goal", "shootout",
             "substitution", "missing-grid", "full-time", "gui-closed", "screen-lock", "fullscreen",
             "reduced-motion", "monitor-removal", "extension-disable")


def run(engine, name):
    if name not in SCENARIOS:
        raise ValueError("Choose a named replay scenario")
    match = next((m for m in engine.matches if m["id"] == engine.selected), engine.matches[0])
    if name in {"screen-lock", "fullscreen"}:
        engine.hub.configure(**{"locked" if name == "screen-lock" else "fullscreen": True})
        engine.emit_event(match, "goal", "Synthetic goal suppressed by desktop policy")
        return
    if name == "reduced-motion":
        engine.settings["motion"] = "reduced"
        engine.hub.configure(engine.settings)
    if name in {"gui-closed", "monitor-removal", "extension-disable"}:
        # Lifecycle scenarios are driven by the external Shell acceptance harness.
        engine.emit_event(match, "score_update", f"Synthetic {name.replace('-', ' ')} test", scenario=name)
        return
    if name == "missing-grid":
        detail = engine.details[match["id"]]
        for lineup in detail["lineups"].values():
            for player in lineup["starters"]:
                player.pop("grid", None)
        return
    if name == "substitution":
        from .details import reconcile
        detail = engine.details[match["id"]]
        out = detail["lineups"]["home"]["starters"][-1]["id"]
        incoming = detail["lineups"]["home"]["substitutes"][0]["id"]
        detail["events"].append({"id": "demo:substitution:1", "kind": "substitution", "minute": 68, "player_out": out, "player_in": incoming})
        detail["capabilities"]["events"] = True
        engine.details[match["id"]] = reconcile(detail)
        return
    if name == "shootout":
        match["status"] = "PENALTIES"
        match["shootout"] = {"home": 3, "away": 2}
        engine.emit_event(match, "shootout", "Shootout 3–2 · separate from match score")
        return
    if name == "full-time":
        match["status"] = "FINISHED"
        engine.emit_event(match, "full_time", "Full time · synthetic result")
        return
    if name in {"yellow-card", "red-card"}:
        kind = "yellow" if name == "yellow-card" else "red"
        detail = engine.details[match["id"]]
        player_id = detail["lineups"]["away"]["starters"][3]["id"]
        player = detail["players"][player_id]["name"]
        engine.emit_event(match, kind, f"{kind.capitalize()} card · {player}", player=player, player_id=player_id, team=match["away"])
        return
    if name == "var-reversal":
        if match["home_score"]:
            match["home_score"] -= 1
        engine.emit_event(match, "correction", "Goal disallowed · synthetic VAR reversal", detail="VAR confirmed")
        return
    if name == "event-burst":
        for kind in ("goal", "yellow", "goal", "red"):
            if kind == "goal":
                match["home_score"] += 1
            engine.emit_event(match, kind, f"Synthetic {kind}", team=match["home"])
        return
    if name == "two-followed-teams":
        for other in engine.matches[:2]:
            other["home_score"] += 1
            engine.emit_event(other, "goal", "Synthetic goal · original fixture identity", team=other["home"])
        return
    side = "away" if name == "conceded-goal" else "home"
    match[f"{side}_score"] += 1
    if name in {"delayed-goal", "unknown-timing"}:
        engine.hub.record(match["id"], "goal", "Synthetic goal · timing qualified", selected=engine.selected,
            score={"home": match["home_score"], "away": match["away_score"]}, minute=match["minute"], genuine=True,
            occurred_at=engine.clock() - 600 if name == "delayed-goal" else None)
        engine.events = engine.hub.history[-20:]
    elif name == "duplicate-feed":
        identity = "demo:provider:stable-goal"
        engine.emit_event(match, "goal", "Synthetic repeated feed event", identity=identity, team=match["home"])
        engine.emit_event(match, "goal", "Synthetic repeated feed event", identity=identity, team=match["home"])
    else:
        engine.emit_event(match, "goal", "Own goal · synthetic" if name == "own-goal" else "Synthetic goal", team=match[side], detail="OWN" if name == "own-goal" else "REGULAR")
