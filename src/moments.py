"""Moments marked on the film: goals, shots, corners and the other things worth a look.

Two ways in:
  1. Someone watches the film and marks them (the "Mark moments" page, or `moments:`
     in games.yaml; goals live in `goal_times:` and take the same extra details). These
     are trusted over everything the tracking guesses.
  2. Goals the app finds by itself (`find_goals`): after every goal both teams walk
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
PEAK_SHARE = 0.66            # "still at that end" = this share of the farthest it got


def _lined_up(entry):
    """Are both teams in their own halves, as for a kickoff?"""
    teams = [[p["xy"][0] for p in entry.get(f"{t}_positions") or []] for t in TEAMS]
    if entry["view"] != "wide" or min(map(len, teams)) < MIN_IN_VIEW:
        return False
    return sum(x > OWN_HALF for t in teams for x in t) <= MAX_OVER


def find_goals(game, entries):
    """[{"team", "seconds", "kickoff"}]: goals worked out from the restarts they cause."""
    starts = [s for s in (game["kickoff_s"], game.get("second_half_start_s")) if s is not None]
    entries = [e for e in entries if e.get("half") in (1, 2)]
    kickoffs = []
    for e in entries:
        t = e["video_seconds"]
        if any(0 <= t - s < NEAR_START and not _played_since(entries, s, t) for s in starts) \
                or not _lined_up(e):
            continue
        if kickoffs and t - kickoffs[-1][-1] <= SAME_KICKOFF:
            kickoffs[-1].append(t)
        else:
            kickoffs.append([t])
    found = []
    # A real kickoff lasts a while. One odd moment of a film watched closely isn't one.
    gaps = np.diff([e["video_seconds"] for e in entries])
    needed = 2 if len(gaps) and np.median(gaps) <= 2.5 else 1
    for group in kickoffs:
        if len(group) < needed:
            continue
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
    """Write the goals found into the log, on the moment nearest to each one."""
    for goal in find_goals(game, entries):
        entry = min(entries, key=lambda e: abs(e["video_seconds"] - goal["seconds"]))
        entry["events"].append({"type": "likely_goal", "team": goal["team"],
                                "at": config.format_time(goal["seconds"]),
                                "kickoff": config.format_time(goal["kickoff"])})
    return entries


def score(game):
    """The typed final score as (analyzed team, other team), or None."""
    try:
        ours, theirs = (int(n) for n in str(game.get("final_score") or "").replace("\u2013", "-").split("-"))
        return ours, theirs
    except ValueError:
        return None


def open_goals(game, events_):
    """Likely goals nobody has confirmed or turned down yet. None are left once as many
    goals are known as the final score says."""
    known = [g["seconds"] for g in game["goal_times"] if g.get("seconds") is not None]
    total = score(game)
    if total and len(game["goal_times"]) >= sum(total):
        return []
    refused = [config.parse_time(t) for t in game.get("not_goals") or []]
    out = []
    for e in events_:
        if e["type"] != "likely_goal":
            continue
        kickoff, t = config.parse_time(e["kickoff"]), config.parse_time(e["at"])
        if any(t - 45 <= k <= kickoff + 5 for k in known) or any(abs(t - r) < 5 for r in refused):
            continue
        out.append(e)
    return out
