"""Match-aware refresh deadlines, independent of GLib and wall-clock timers."""
from datetime import datetime

ACTIVE = {"LIVE", "HALFTIME", "EXTRA_TIME", "PENALTIES"}


def followed(engine, match):
    rules = {f"club:{match['home']}", f"club:{match['away']}"}
    return bool(rules.intersection(engine.priorities)) or any(w["team"] in (match["home"], match["away"]) for w in engine.widgets)


def watch_window(engine, now):
    playing, upcoming = False, []
    for match in engine.matches:
        if not followed(engine, match):
            continue
        raw = match.get("kickoff")
        try:
            kickoff = datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp() if raw else None
        except (ValueError, TypeError):
            kickoff = None
        status = match["status"]
        if status in ACTIVE:
            # A stale provider LIVE flag must not poll forever after a missed final.
            playing |= kickoff is None or -60 <= now - kickoff <= 6 * 3600
        if status == "UPCOMING" and kickoff is not None:
            if -60 <= now - kickoff <= 4 * 3600:
                playing = True
            if kickoff - 60 > now:
                upcoming.append(kickoff - 60)
    return playing, min(upcoming) if upcoming else None


def fixture_deadline(engine, fetched, now, slow=False, final_until=0):
    if fetched is None:
        return now
    active, kickoff = watch_window(engine, now)
    if active or now < final_until:
        return fetched + (480 if slow else 120)
    # One daily schedule sync, or wake just before the next followed kickoff.
    return min(fetched + 86400, kickoff) if kickoff is not None else fetched + 86400
