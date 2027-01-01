"""Turns moment logs into team stats.

Every position here is relative to the analyzed team in that game:
zone x 1-6 (6 = the end they attack), zone y 1-4 (1 = their left touchline),
and xy 0-100 the same way.

A team "profile" combines every game in games.yaml where that team is the
analyzed team.
"""
from collections import Counter

import numpy as np

from src import config, moments
from src.analyzer import load_log

PASS1_INTERVAL = 4          # seconds between Pass 1 frames (see extract.py)
GOAL_MATCH_WINDOW = 30      # seconds: a logged goal this close to a games.yaml goal is the same goal
MIN_POSITION_FRAMES = 3     # a position is drawn only if it was seen in at least this many frames


def empty_heat():
    """4 rows (width, y) x 6 columns (length, x)."""
    return np.zeros((4, 6))


def zone_center(zone):
    """Middle of a 6x4 zone in 0-100 coordinates."""
    x, y = zone
    return [(x - 0.5) * 100 / 6, (y - 0.5) * 100 / 4]


def side_of(y):
    """Zone row -> "left" / "center" / "right" (from the analyzed team's view)."""
    return "left" if y == 1 else "right" if y == 4 else "center"


# ---------- observed player positions ----------

def position_keys(positions):
    """Give each player in one frame a key that stays the same across frames.

    A label used once keeps its name ("ST"). A label used more than once gets
    a number, counted from the team's left touchline (smallest y) across:
    two "CB"s become "CB#1" (left) and "CB#2" (right). Returns [(key, xy)].
    """
    by_label = {}
    for p in positions or []:
        by_label.setdefault(p["pos"], []).append(p["xy"])
    keyed = []
    for label, spots in by_label.items():
        if len(spots) == 1:
            keyed.append((label, spots[0]))
            continue
        for i, xy in enumerate(sorted(spots, key=lambda s: s[1]), start=1):
            keyed.append((f"{label}#{i}", xy))
    return keyed


def add_spots(spots, positions):
    """Add one frame's player positions to a {key: [[x, y], ...]} store."""
    for key, xy in position_keys(positions):
        spots.setdefault(key, []).append(list(xy))


def merge_spots(stores):
    """Combine several {key: [[x, y], ...]} stores (e.g. one per game)."""
    merged = {}
    for store in stores:
        for key, xys in store.items():
            merged.setdefault(key, []).extend(xys)
    return merged


def average_positions(spots, min_frames=MIN_POSITION_FRAMES):
    """{key: [[x, y], ...]} -> [(x, y, label, frames)], average spot per position.

    Positions seen in fewer than `min_frames` frames are left out, because one
    or two sightings say little about where a player usually stands.
    """
    out = []
    for key, xys in spots.items():
        if len(xys) < min_frames:
            continue
        x, y = np.mean(xys, axis=0)
        out.append((float(x), float(y), key.split("#")[0], len(xys)))
    return sorted(out, key=lambda s: (s[0], s[1]))


# ---------- one game ----------

def game_stats(game, logs_dir=config.LOGS_DIR, mirrored=False):
    """All stats for one game, from the analyzed team's point of view.
    `mirrored`: `game` came from mirror_game, so turn its log around too."""
    log = load_log(game["id"], logs_dir)
    if mirrored:
        log = [mirror_entry(e) for e in log]
    scan = [e for e in log if e["source"] == "pass1" and e["half"] in (1, 2)]
    wide = [e for e in scan if e["view"] == "wide"]
    stats = {
        "game_id": game["id"],
        "frames_logged": len(scan),
        "frames_wide": len(wide),
        # The free tracking can't see shots. Counting them (and saying there were
        # few) only makes sense when something that can see them watched it all.
        # Nor when goals are missing: then the shots are too.
        "shots_counted": bool(scan) and not _goals_missing(game, log)
                                    and (bool(game.get("all_shots_marked"))
                                         or all(e.get("source_detail") != "tracking" for e in scan)),
        "close_looks": len(_pass2_windows(log)),
        "minutes_covered": sum(covers(e) for e in scan) / 60,
        "avg_confidence": float(np.mean([e["confidence"] for e in wide])) if wide else 0.0,
        "possession": Counter(),
        "heat_all": empty_heat(),
        "heat_in": empty_heat(),
        "heat_out": empty_heat(),
        "shape_in": Counter(),
        "shape_out": Counter(),
        "block_in": Counter(),
        "block_out": Counter(),
        "other_shape_in": Counter(),
        "other_shape_out": Counter(),
        "attack_side": Counter(),       # where they have the ball in the final third
        "defend_side": Counter(),       # where opponents have the ball in their defensive third
        "events": [],
        "players": Counter(),
        "spots_in": {},                 # position key -> list of [x, y] (with the ball)
        "spots_out": {},                # position key -> list of [x, y] (without the ball)
    }
    for e in wide:
        _add_frame(stats, e)
    marked = moments.events(game)
    stats["events"] = moments.merge(_collect_events(game, log), marked,
                                    only_marked_shots=bool(game.get("all_shots_marked")))
    stats["marked"] = len(marked)
    stats["flow"] = [(e["half"], e["video_seconds"], e["ball_xy"][0], covers(e), e["possession"])
                     for e in scan if e.get("ball_xy")]
    stats["shots"] = _shots_with_yaml_goals(game, stats["events"])
    return stats


def weight(e):
    """How many 4s frames of play this entry stands for (2 in thinned quiet play)."""
    return e.get("weight", 1)


def covers(e):
    """Seconds of video this entry covers, including skipped close-ups after it."""
    return e.get("covers_seconds") or PASS1_INTERVAL


def _add_frame(stats, e):
    """Add one wide-view frame to heat maps, shapes and sides, by its weight."""
    w = weight(e)
    stats["players"].update(e.get("players", []))
    pos = e["possession"]
    stats["possession"][pos] += w
    if pos == "analyzed_team":
        add_spots(stats["spots_in"], e.get("analyzed_team_positions"))
        stats["shape_in"][e["analyzed_team_shape"]] += w
        stats["block_in"][e["analyzed_team_block"]] += w
        stats["other_shape_out"][e["other_team_shape"]] += w
    elif pos == "other_team":
        add_spots(stats["spots_out"], e.get("analyzed_team_positions"))
        stats["shape_out"][e["analyzed_team_shape"]] += w
        stats["block_out"][e["analyzed_team_block"]] += w
        stats["other_shape_in"][e["other_team_shape"]] += w
    if not e.get("ball_zone"):
        return
    x, y = e["ball_zone"]
    stats["heat_all"][y - 1, x - 1] += w
    if pos == "analyzed_team":
        stats["heat_in"][y - 1, x - 1] += w
        if x >= 5:
            stats["attack_side"][side_of(y)] += w
    elif pos == "other_team":
        stats["heat_out"][y - 1, x - 1] += w
        if x <= 2:
            stats["defend_side"][side_of(y)] += w


# The free tracking logs these as places to look closer, not as facts. Checked on a full
# game: about half of its turnovers and 1 in 6 of its presses were real (loose balls,
# free kicks and throw-ins look the same), so they never reach the report.
HINTS = ("turnover", "press")


def _goals_missing(game, log):
    """Is the typed final score higher than the goals known so far?"""
    off = moments.against_score(game, game["goal_times"] + moments.unchecked_goals(game, log))
    return bool(off and off[0])


def _collect_events(game, log):
    """Every event with its time and place. Pass 2 replaces Pass 1 inside its windows."""
    windows = _pass2_windows(log)
    events = []
    seen_goals = []
    refused = [config.parse_time(t) for t in game.get("not_goals") or []]
    for e in log:
        if e["half"] not in (1, 2):
            continue
        in_window = any(lo <= e["video_seconds"] <= hi for lo, hi in windows)
        for ev in e.get("events", []):
            ev = dict(ev)
            if ev["type"] in HINTS and e.get("source_detail") == "tracking":
                continue
            is_shot = ev["type"] in ("shot", "goal")
            # Shots inside a Pass 2 window are taken from Pass 2 only (more accurate).
            if is_shot and e["source"] == "pass1" and in_window:
                continue
            if ev["type"] == "goal":
                ev["type"], ev["outcome"] = "shot", "goal"
            if ev["type"] == "shot" and ev.get("outcome") == "goal":
                t = e["video_seconds"]
                if (any(team == ev.get("team") and abs(t - s) <= moments.SAME_GOAL for team, s in seen_goals)
                        or any(abs(t - r) < 5 for r in refused)):
                    continue
                seen_goals.append((ev.get("team"), t))
            ev.update({
                "game_id": game["id"],
                "timestamp": e["timestamp"],
                "video_seconds": e["video_seconds"],
                "game_minute": e["game_minute"],
                "zone": e.get("ball_zone"),
            })
            if is_shot and not ev.get("xy"):
                ev["xy"] = e.get("ball_xy") or (zone_center(e["ball_zone"]) if e.get("ball_zone") else None)
            events.append(ev)
    return events


def _pass2_windows(log):
    """(start, end) video seconds covered by each Pass 2 batch."""
    by_batch = {}
    for e in log:
        if e["source"] == "pass2":
            by_batch.setdefault(e["batch"], []).append(e["video_seconds"])
    return [(min(v), max(v)) for v in by_batch.values()]


def _shots_with_yaml_goals(game, events):
    """All shots, plus any goal from games.yaml that was never logged.

    games.yaml goals can say `team`, `position` and `how` so a goal is never lost.
    """
    shots = [e for e in events if e["type"] == "shot"]
    seen = [{"seconds": s["video_seconds"]} for s in shots if s.get("outcome") == "goal"]
    for likely in moments.open_goals(game, events):
        if moments.matches_seen(likely, seen):
            continue
        t = config.parse_time(likely["at"])
        shots.append({"type": "shot", "team": likely["team"], "outcome": "goal", "likely": True,
                      "position": "unknown", "build_up": "unknown", "game_id": game["id"],
                      "timestamp": likely["at"], "video_seconds": t,
                      "game_minute": config.game_minute(game, t), "zone": None, "xy": None})
    for goal in game["goal_times"]:
        team = goal.get("team", "analyzed_team")
        t = goal.get("seconds")
        logged = any(s.get("outcome") == "goal" and s.get("team") == team
                     and t is not None and abs(s["video_seconds"] - t) <= GOAL_MATCH_WINDOW
                     for s in shots)
        if logged:
            continue
        shots.append({
            "type": "shot", "team": team, "outcome": "goal",
            "position": goal.get("position", "unknown"),
            "build_up": goal.get("how", "unknown"),
            "game_id": game["id"],
            "timestamp": goal.get("time"),
            "video_seconds": t,
            "game_minute": config.game_minute(game, t) if t is not None else None,
            "zone": None, "xy": None, "from_yaml": True,
        })
    return sorted(shots, key=lambda s: s["video_seconds"] or 0)


# ---------- whole-team profile ----------

OTHER = {"analyzed_team": "other_team", "other_team": "analyzed_team"}
FLIP_STRENGTH = {"weaker": "stronger", "stronger": "weaker"}


def same_team(a, b):
    """Team names match however they were typed ("U-High" = " u-high ")."""
    return bool(a) and bool(b) and a.strip().lower() == b.strip().lower()


def mirror_game(game):
    """The same game described from the other team's side."""
    out = dict(game, analyzed_team_name=game.get("other_team_name"),
               other_team_name=game.get("analyzed_team_name"))
    out["goal_times"] = [dict(g, team=OTHER.get(g.get("team", "analyzed_team")))
                         for g in game["goal_times"]]
    out["opponent_strength"] = FLIP_STRENGTH.get(game.get("opponent_strength"),
                                                 game.get("opponent_strength"))
    out["moments"] = [dict(m, team=OTHER.get(m.get("team"), m.get("team")))
                      for m in game.get("moments") or [] if isinstance(m, dict)]
    score = str(game.get("final_score") or "").split("-")
    if len(score) == 2:
        out["final_score"] = f"{score[1].strip()}-{score[0].strip()}"
    return out


def mirror_entry(e):
    """One log entry from the other team's side: teams swap, the pitch turns around.
    (Player positions are already stored from each team's own view.)"""
    out = dict(e, possession=OTHER.get(e["possession"], e["possession"]))
    if e.get("ball_zone"):
        out["ball_zone"] = [7 - e["ball_zone"][0], 5 - e["ball_zone"][1]]
    if e.get("ball_xy"):
        out["ball_xy"] = [100 - e["ball_xy"][0], 100 - e["ball_xy"][1]]
    for key in ("shape", "block", "positions"):
        out[f"analyzed_team_{key}"] = e.get(f"other_team_{key}")
        out[f"other_team_{key}"] = e.get(f"analyzed_team_{key}")
    out["events"] = []
    for ev in e.get("events", []):
        ev = dict(ev, team=OTHER.get(ev.get("team"), ev.get("team")))
        if ev.get("xy"):
            ev["xy"] = [100 - ev["xy"][0], 100 - ev["xy"][1]]
        out["events"].append(ev)
    out["players"] = []                     # shirt numbers were read for one team only
    return out


def games_of(cfg, team_name):
    """[(game, mirrored)] for a team: films where it is the analyzed team, plus films
    where it is the other team. Each film counts once: the same file saved twice
    (to fix a color, or once per team) uses the newest one that is about this team."""
    picked = {}
    for mirrored, key in ((True, "other_team_name"), (False, "analyzed_team_name")):
        for g in cfg["games"]:
            if same_team(g.get(key), team_name):
                picked[g.get("file") or g["id"]] = (g, mirrored)
    return list(picked.values())


def has_report(cfg, team_name, logs_dir=None):
    """True when at least one film of this team has been analyzed."""
    return any(load_log(g["id"], logs_dir) for g, _ in games_of(cfg, team_name))


def team_profile(cfg, team_name, logs_dir=config.LOGS_DIR):
    """Combine every game `team_name` plays in, each film counted once."""
    sides = games_of(cfg, team_name)
    games = [mirror_game(g) if flip else g for g, flip in sides]
    per_game = [game_stats(g, logs_dir, mirrored=flip) for g, (_, flip) in zip(games, sides)]
    profile = {
        "team": team_name,
        "games": [_context(g) for g in games],
        "frames_logged": sum(s["frames_logged"] for s in per_game),
        "frames_wide": sum(s["frames_wide"] for s in per_game),
        "minutes_covered": sum(s["minutes_covered"] for s in per_game),
        "shots_counted": bool(per_game) and all(s["shots_counted"] for s in per_game),
        "close_looks": sum(s["close_looks"] for s in per_game),
        "marked": sum(s["marked"] for s in per_game),
        "per_game": [dict(s, game=g) for g, s in zip(games, per_game)],
    }
    profile["avg_confidence"] = (
        sum(s["avg_confidence"] * s["frames_wide"] for s in per_game) / profile["frames_wide"]
        if profile["frames_wide"] else 0.0)
    for key in ("heat_all", "heat_in", "heat_out"):
        profile[key] = sum((s[key] for s in per_game), empty_heat())
    for key in ("possession", "shape_in", "shape_out", "block_in", "block_out",
                "other_shape_in", "other_shape_out", "attack_side", "defend_side", "players"):
        profile[key] = sum((s[key] for s in per_game), Counter())
    for key in ("spots_in", "spots_out"):
        profile[key] = merge_spots(s[key] for s in per_game)
        if len(average_positions(profile[key])) > 11:     # films with different formations:
            profile[key] = max((s[key] for s in per_game),          # draw the one seen most
                               key=lambda spots: sum(map(len, spots.values())))
    events = [e for s in per_game for e in s["events"] if e["type"] not in ("shot", "likely_goal", "maybe_goal")]
    shots = [e for s in per_game for e in s["shots"]]
    profile["events_for"] = [e for e in events if e.get("team") == "analyzed_team"]
    profile["events_against"] = [e for e in events if e.get("team") == "other_team"]
    profile["shots_for"] = [s for s in shots if s.get("team") == "analyzed_team"]
    profile["shots_against"] = [s for s in shots if s.get("team") == "other_team"]
    _add_summary(profile)
    return profile


def _context(game):
    return {k: game.get(k) for k in ("id", "analyzed_team_name", "other_team_name",
                                      "final_score", "playoff", "opponent_strength", "notes")}


def _add_summary(p):
    """Simple numbers the interface and insights use directly."""
    poss = p["possession"]
    total = poss["analyzed_team"] + poss["other_team"]
    p["possession_pct"] = 100 * poss["analyzed_team"] / total if total else None
    p["per90"] = 90 / p["minutes_covered"] if p["minutes_covered"] else 0
    p["formation_in"] = _top(p["shape_in"])
    p["formation_out"] = _top(p["shape_out"])
    p["block_out_main"] = _top(p["block_out"])
    p["positions_in"] = average_positions(p["spots_in"])
    p["positions_out"] = average_positions(p["spots_out"])
    p["goals_for"] = [s for s in p["shots_for"] if s.get("outcome") == "goal"]
    p["goals_against"] = [s for s in p["shots_against"] if s.get("outcome") == "goal"]
    p["goals_by_position"] = Counter(s.get("position") or "unknown" for s in p["goals_for"])
    p["shots_by_position"] = Counter(s.get("position") or "unknown" for s in p["shots_for"])
    p["turnovers"] = events_of(p["events_for"], "turnover")


def _top(counter):
    """Most common real value in a Counter (ignores None)."""
    for value, _ in counter.most_common():
        if value:
            return value
    return None


def events_of(events, kind, **match):
    """Filter events by type and any extra fields, e.g. events_of(ev, "set_piece", subtype="corner")."""
    return [e for e in events if e["type"] == kind
            and all(e.get(k) == v for k, v in match.items())]


def share(counter, key):
    """Percent of a Counter's total that is `key`."""
    total = sum(v for k, v in counter.items() if k)
    return 100 * counter[key] / total if total else 0.0
