"""Moments marked on the film: goals, shots, corners and the other things worth a look.

Two ways in:
  1. Someone watches the film and marks them (the "Mark moments" page, or `moments:`
     in games.yaml; goals live in `goal_times:` and take the same extra details). These
     are trusted over everything the tracking guesses.
  2. `near_goal` lists every stretch with players in a penalty area, for the coach (or
     Claude) to look at. It says where to look, never what happened.
  3. Goals the app finds by itself (`find_goals`): after every goal both teams walk
     back to their own halves for a kickoff. The tracking sees that, and the end the
     game was at just before says who scored. No ball or net needed.

One marked moment, as saved in games.yaml:
    {time: "46:51", team: analyzed_team, type: shot, outcome: on_target, how: counter,
     side: right, position: ST, shirt: "9", spot: [92, 58], note: "The keeper smothers it."}
`team` did it (for a giveaway: lost the ball). `spot` is where, as that team attacks:
0-100 toward the goal, 0-100 from their left touchline. Only time, team, type are needed.
"""
import numpy as np

from src import config

TYPES = {"goal": "Goal", "shot": "Shot", "corner": "Corner", "free_kick": "Free kick",
         "penalty": "Penalty won", "giveaway": "Gave the ball away", "counter": "Counter",
         "cross": "Cross", "long_ball": "Long ball"}
OUTCOMES = {"on_target": "Saved", "off_target": "Missed", "blocked": "Blocked"}
HOW = {"wide": "From wide", "central": "Through the middle", "counter": "Counter",
       "set_piece": "Corner or free kick", "penalty": "Penalty", "long_ball": "Long ball",
       "press": "Won it high"}
SIDES = {"left": "Their left", "center": "Middle", "right": "Their right"}
TEAMS = ("analyzed_team", "other_team")
DETAILS = ("side", "shirt", "spot", "note")
SAME_GOAL, SAME_SHOT, SAME_LOSS = 30, 8, 6     # seconds: a tracked event this close to a marked one is the same


def clean(raw):
    """One moment with only what the app knows how to use, or None when it's unusable."""
    try:
        seconds = config.parse_time(raw.get("time"))
    except (ValueError, TypeError):
        return None
    if seconds is None or seconds < 0 or raw.get("type") not in TYPES or raw.get("team") not in TEAMS:
        return None
    out = {"time": config.format_time(seconds), "team": raw["team"], "type": raw["type"]}
    for key, known in (("how", HOW), ("side", SIDES), ("outcome", OUTCOMES)):
        if raw.get(key) in known:
            out[key] = raw[key]
    for key in ("position", "shirt", "note"):
        if str(raw.get(key) or "").strip():
            out[key] = str(raw[key]).strip()[:300]
    spot = raw.get("spot")
    if isinstance(spot, (list, tuple)) and len(spot) == 2 and \
            all(isinstance(v, (int, float)) and 0 <= v <= 100 for v in spot):
        out["spot"] = list(spot)
    return out


def marked(game):
    """A game's marked moments, goals included, in film order."""
    raw = [dict(r) for r in game.get("moments") or [] if isinstance(r, dict) and r.get("type") != "goal"]
    raw += [dict(g, type="goal", team=g.get("team", TEAMS[0])) for g in game.get("goal_times") or []]
    found = [m for m in map(clean, raw) if m]
    return sorted(found, key=lambda m: config.parse_time(m["time"]))


def events(game):
    """Marked moments as log events, seen from the analyzed team like everything else.
    A goal with only a time stays out: aggregate.py looks for it in the log first."""
    out = []
    for m in marked(game):
        if m["type"] == "goal" and not any(k in m for k in DETAILS):
            continue
        seconds = config.parse_time(m["time"])
        if config.half_for(game, seconds) == 0:
            continue
        kind = m["type"]
        ev = {"type": {"goal": "shot", "giveaway": "turnover", "corner": "set_piece",
                       "free_kick": "set_piece", "penalty": "set_piece"}.get(kind, kind),
              "team": m["team"], "marked": True, "game_id": game["id"], "timestamp": m["time"],
              "video_seconds": seconds, "game_minute": config.game_minute(game, seconds),
              "zone": None, "xy": None}
        if ev["type"] == "set_piece":
            ev["subtype"] = kind
        if ev["type"] == "shot":
            ev["outcome"] = "goal" if kind == "goal" else m.get("outcome", "unknown")
            ev["build_up"] = m.get("how", "unknown")
            ev["position"] = m.get("position", "unknown")
        ev.update({k: m[k] for k in ("side", "shirt", "note") if k in m})
        if m.get("spot"):
            x, y = m["spot"]
            ev["xy"] = [x, y] if m["team"] == "analyzed_team" else [100 - x, 100 - y]
            ev["zone"] = [min(6, int(ev["xy"][0] * 6 / 100) + 1), min(4, int(ev["xy"][1] / 25) + 1)]
        out.append(ev)
    return out


def merge(tracked, marked_events, only_marked_shots=False):
    """Put marked and tracked events together. A tracked event that is the same thing as a
    marked one is dropped; `only_marked_shots`: every shot was marked, so drop all others."""
    def known(ev):
        if ev["type"] == "shot" and only_marked_shots:
            return True
        reach = {"shot": SAME_GOAL if ev.get("outcome") == "goal" else SAME_SHOT,
                 "turnover": SAME_LOSS}.get(ev["type"])
        return reach and any(m["type"] == ev["type"] and m["team"] == ev.get("team")
                             and (ev.get("outcome") == "goal") == (m.get("outcome") == "goal")
                             and abs(m["video_seconds"] - ev["video_seconds"]) <= reach
                             for m in marked_events)
    return sorted([e for e in tracked if not known(e)] + marked_events,
                  key=lambda e: e["video_seconds"])


# ---------- goals the app finds by itself ----------

MIN_IN_VIEW = 7              # players of each team needed to call it a kickoff
OWN_HALF = 53                # a little over halfway: the picture isn't measured perfectly
MAX_OVER = 2                 # the kicker, and one misplaced player
NEAR_START = 90              # seconds after a half starts that still belong to its own kickoff
SAME_KICKOFF = 75            # seconds: lineups closer than this are one kickoff
LOOK_BACK = 130              # a goal is at most this long before the restart
AFTER_GOAL = 6               # players celebrate there first: the goal was about this much earlier (GUESS)
FAR_ENOUGH = 12              # the play has to have been this far (0-100) toward one goal
LAST_ATTACK = 90             # seconds: how long the last stay at that end is looked at
NEAR_MIDDLE = 15             # the play is around the center spot (0-100)
OVER_SHARE = 0.25            # people seen on the wrong side: subs on the line, a shirt misread
RUN = (5, 14)                # this many gathered looks in this many seconds: a kickoff
SHORT_RUN = (3, 12)          # enough to ask the coach, when the score says goals are missing
QUICK_GOAL = 30              # seconds: after this, play near a goal between two lineups = two kickoffs
PEAK_SHARE = 0.66            # "still at that end" = this share of the farthest it got


def _lined_up(entry):
    """Are both teams in their own halves, as for a kickoff?"""
    teams = [[p["xy"][0] for p in entry.get(f"{t}_positions") or []] for t in TEAMS]
    if entry["view"] != "wide" or min(map(len, teams)) < MIN_IN_VIEW:
        return False
    return sum(x > OWN_HALF for t in teams for x in t) <= MAX_OVER


def _gathered(entry):
    """The same question asked of everybody seen, not only of teams seen nearly complete.
    Subs and officials on the far line get in, so a share of each team may be over. Players
    also line up like this for a moment in open play: only a run of such looks counts."""
    stood = entry.get("stood") or {}
    teams = [[x for x, _ in stood.get(t) or []] for t in TEAMS]
    if entry["view"] != "wide" or min(map(len, teams)) < MIN_IN_VIEW or not entry.get("ball_xy"):
        return False
    return (abs(entry["ball_xy"][0] - 50) <= NEAR_MIDDLE
            and all(sum(x > OWN_HALF for x in xs) <= OVER_SHARE * len(xs) for xs in teams))


def _runs(times, needed, within):
    """The times that start a run: at least `needed` of them inside `within` seconds."""
    return [t for i, t in enumerate(times)
            if i + needed <= len(times) and times[i + needed - 1] - t < within]


def _kickoffs(game, entries, run):
    """[[seconds of each look at it]], one list per kickoff that wasn't the start of a half."""
    starts = [s for s in (game["kickoff_s"], game.get("second_half_start_s")) if s is not None]
    # A real kickoff lasts a while. One odd moment of a film watched closely isn't one.
    gaps = np.diff([e["video_seconds"] for e in entries])
    closely = len(gaps) and np.median(gaps) <= 2.5
    complete = {e["video_seconds"] for e in entries if _lined_up(e)}
    runs = set(_runs([e["video_seconds"] for e in entries if _gathered(e)], *run)) if closely else set()
    groups = []
    for t in sorted(complete | runs):
        if any(0 <= t - s < NEAR_START and not _played_since(entries, s, t) for s in starts):
            continue
        apart = t - groups[-1][-1] if groups else SAME_KICKOFF + 1
        if apart > SAME_KICKOFF or (apart > QUICK_GOAL and _played_since(entries, groups[-1][-1], t)):
            groups.append([])
        groups[-1].append(t)
    return [g for g in groups if runs & set(g) or len(g) >= (2 if closely else 1)]


def find_goals(game, entries, run=RUN):
    """[{"team", "seconds", "kickoff"}]: goals worked out from the restarts they cause."""
    entries = [e for e in entries if e.get("half") in (1, 2)]
    found = []
    for group in _kickoffs(game, entries, run):
        before = [(e["video_seconds"], e["ball_xy"][0] - 50) for e in entries
                  if group[0] - LOOK_BACK <= e["video_seconds"] < group[0] and e.get("ball_xy")]
        ends = [(t, x) for t, x in before if abs(x) >= FAR_ENOUGH]
        if not ends:
            continue
        side = 1 if ends[-1][1] > 0 else -1              # the end everybody walked back from
        stay = [(t, side * x) for t, x in before if t >= ends[-1][0] - LAST_ATTACK]
        peak = max(x for _, x in stay)
        last = max(t for t, x in stay if x >= PEAK_SHARE * peak)
        found.append({"team": TEAMS[0] if side > 0 else TEAMS[1],
                      "seconds": last - AFTER_GOAL, "kickoff": group[0]})
    return found


def _played_since(entries, start, now):
    """Did the ball get near a goal since this half's kickoff? Then a new lineup is a new
    kickoff, even in the first minute and a half."""
    return any(start < e["video_seconds"] < now and e.get("ball_xy")
               and abs(e["ball_xy"][0] - 50) > 20 for e in entries)


def add_found_goals(game, entries):
    """Write the goals found into the log, on the moment nearest to each one. Weaker finds are
    "maybe_goal": never in the report, only asked about when the score says goals are missing."""
    sure = find_goals(game, entries)
    maybe = [g for g in find_goals(game, entries, SHORT_RUN)
             if all(abs(g["kickoff"] - s["kickoff"]) > SAME_GOAL for s in sure)]
    for goal in sure + maybe:
        entry = min(entries, key=lambda e: abs(e["video_seconds"] - goal["seconds"]))
        entry["events"].append({"type": "maybe_goal" if goal in maybe else "likely_goal", "team": goal["team"],
                                "at": config.format_time(goal["seconds"]),
                                "kickoff": config.format_time(goal["kickoff"])})
    return entries


# ---------- every stretch worth a look ----------

BOX_DEEP, BOX_SIDE = 82, 18  # the penalty area and a step around it, on the 0-100 pitch
IN_THE_BOX = 5               # players of both teams in there, at least one attacking: worth a look
CROWD, CROWD_ATTACKERS = 8, 2        # this many, for two looks in a row: a corner or a free kick
SAME_STRETCH = 6             # seconds: looks this close together are one stretch
LEAD_IN, LEAD_OUT = 6, 4     # seconds of film shown before and after


def near_goal(entries):
    """Every stretch with players in a penalty area, so nobody has to watch the whole film
    to find what the app can't name by itself: shots, corners, free kicks, scrambles.
    [{"start", "end", "team" attacking, "set_piece": does it look like one}], in film order.
    On the two films it was checked on that is about half the game (see CLAUDE.md)."""
    found = []
    for team in TEAMS:
        other = TEAMS[1 - TEAMS.index(team)]
        mine, full = [], 0
        for e in entries:
            if e.get("half") not in (1, 2) or e["view"] != "wide":
                continue
            attackers = _in_box(e, team, attacking=True)
            total, t = attackers + _in_box(e, other, attacking=False), e["video_seconds"]
            if attackers < 1 or total < IN_THE_BOX:
                full = 0
                continue
            if not mine or t - mine[-1]["end"] > SAME_STRETCH:
                mine.append({"start": t, "end": t, "team": team, "set_piece": False})
                full = 0
            mine[-1]["end"] = t
            full = full + 1 if total >= CROWD and attackers >= CROWD_ATTACKERS else 0
            mine[-1]["set_piece"] |= full >= 2
        found += mine
    for stretch in found:
        stretch["start"] = max(0, stretch["start"] - LEAD_IN)
        stretch["end"] += LEAD_OUT
    return sorted(found, key=lambda s: s["start"])


def _in_box(entry, team, attacking):
    """How many of a team are in the area they attack (or defend). Spots are saved the way
    each team plays, so its own goal is always at 0."""
    spots = (entry.get("stood") or {}).get(team) or [p["xy"] for p in entry.get(f"{team}_positions") or []]
    return sum((x >= BOX_DEEP if attacking else x <= 100 - BOX_DEEP)
               and BOX_SIDE <= y <= 100 - BOX_SIDE for x, y in spots)


def minutes_of(stretches):
    """Minutes of film in these stretches, counting film they share once."""
    total = reached = 0
    for s in stretches:
        total += max(0, s["end"] - max(s["start"], reached))
        reached = max(reached, s["end"])
    return total / 60


def score(game):
    """The typed final score as (analyzed team, other team), or None."""
    try:
        ours, theirs = (int(n) for n in str(game.get("final_score") or "").replace("\u2013", "-").split("-"))
        return ours, theirs
    except ValueError:
        return None


def against_score(game, goals):
    """(missing, extra): how many goals the typed score has that `goals` don't, and the other
    way round. Team by team, so 5-1 found in a 6-0 game is one of each. None without a score."""
    final = score(game)
    if not final:
        return None
    off = [typed - sum(g.get("team", TEAMS[0]) == t for g in goals) for t, typed in zip(TEAMS, final)]
    return sum(max(0, n) for n in off), sum(max(0, -n) for n in off)


def open_goals(game, events_, kind="likely_goal"):
    """Likely goals nobody has confirmed or turned down yet. None are left once as many
    goals are known as the final score says."""
    known = [g["seconds"] for g in game["goal_times"] if g.get("seconds") is not None]
    total = score(game)
    if total and len(game["goal_times"]) >= sum(total):
        return []
    refused = [config.parse_time(t) for t in game.get("not_goals") or []]
    out = []
    for e in events_:
        if e["type"] != kind:
            continue
        kickoff, t = config.parse_time(e["kickoff"]), config.parse_time(e["at"])
        if any(t - 45 <= k <= kickoff + 5 for k in known) or any(abs(t - r) < 5 for r in refused):
            continue
        out.append(e)
    return out


SAME_GOAL = 45      # seconds: two sightings of a goal this close are one goal (no kickoff fits between)


def seen_goals(log):
    """Goals Claude saw in the film's log, each once: [{"at", "seconds", "team"}]."""
    out = []
    for entry in sorted(log, key=lambda e: e["video_seconds"]):
        for e in entry.get("events", []):
            if e["type"] != "goal" and (e["type"], e.get("outcome")) != ("shot", "goal"):
                continue
            t = entry["video_seconds"]
            if not any(g["team"] == e.get("team") and t - g["seconds"] <= SAME_GOAL for g in out):
                out.append({"at": config.format_time(t), "seconds": t, "team": e.get("team")})
    return out


def unchecked_goals(game, log):
    """Every goal found on film, by kickoff or by Claude, that the coach hasn't ruled on."""
    known = [g["seconds"] for g in game["goal_times"] if g.get("seconds") is not None]
    refused = [config.parse_time(t) for t in game.get("not_goals") or []]
    seen = seen_goals(log)
    kickoffs = [e for e in open_goals(game, [ev for entry in log for ev in entry.get("events", [])])
                if not matches_seen(e, seen)]
    full = score(game) and len(game["goal_times"]) >= sum(score(game))
    seen = [] if full else [g for g in seen if all(abs(g["seconds"] - k) > SAME_GOAL for k in known)
                            and all(abs(g["seconds"] - r) >= 5 for r in refused)]
    return sorted(seen + kickoffs, key=lambda g: config.parse_time(g["at"]))


def maybe_goals(game, log):
    """Weaker finds worth asking about: only when the typed score says
    goals are missing, and only for a team that is short of goals."""
    total, known = score(game), game["goal_times"] + unchecked_goals(game, log)
    if not total:
        return []
    short = [t for t, typed in zip(TEAMS, total) if sum(g.get("team", TEAMS[0]) == t for g in known) < typed]
    events_ = [ev for entry in log for ev in entry.get("events", [])]
    return [g for g in open_goals(game, events_, "maybe_goal") if g["team"] in short]


def matches_seen(likely, seen):
    """Is this goal, found from its kickoff, one of the goals seen on film?"""
    at, kickoff = config.parse_time(likely["at"]), config.parse_time(likely["kickoff"])
    return any(at - SAME_GOAL <= g["seconds"] <= kickoff + 5 for g in seen)
