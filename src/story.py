"""The story of one game: score, goals one by one, which way it flowed, every chance
and every set piece. Plain data, so the website and the PDF tell the same story.

    games(us, them) -> [story, ...]      one per film either team plays in
"""
from src import config, moments
from src.insights import danger_free_kicks, events_of

BIN = 5                      # minutes of film per bar in the flow chart
HALVES = {1: "First half", 2: "Second half"}
OURS, THEIRS = "analyzed_team", "other_team"


def games(us, them):
    """Every film of the two teams, once each, told from the coach's own team when it played."""
    seen, out = set(), []
    for profile in (us, them):
        for stats in profile.get("per_game", []):
            if stats["game_id"] not in seen and stats["frames_logged"]:
                seen.add(stats["game_id"])
                out.append(tell(stats))
    return out


def tell(stats):
    game = stats["game"]
    names = {OURS: game["analyzed_team_name"], THEIRS: game["other_team_name"]}
    shots = [s for s in stats["shots"] if s.get("video_seconds") is not None]
    goals = [s for s in shots if s.get("outcome") == "goal"]
    counted = stats["shots_counted"] or stats["close_looks"]
    final, off = moments.score(game), moments.against_score(game, goals) or (0, 0)
    story = {"game_id": stats["game_id"], "names": names, "goals": _goals(goals, names),
             "final": final or (goals and (sum(g["team"] == OURS for g in goals),
                                           sum(g["team"] == THEIRS for g in goals))) or None,
             "score_typed": bool(final),     # without it nobody can tell if a goal is missing
             "missing": off[0], "extra": off[1],
             "likely": sum(bool(g.get("likely")) for g in goals),
             "shots_counted": counted, "shots": shots, "flow": flow(stats),
             "numbers": _numbers(stats, game, shots, counted),
             "starts": _starts(shots) if counted else [],
             "set_pieces": _set_pieces(stats["events"], shots),
             "players": _players(stats["events"] + shots)}
    if story["missing"] or story["extra"]:                     # half a story would read like the whole one
        story["numbers"], story["headline"] = story["numbers"][1:], ""
    else:
        story["headline"] = _headline(story, game)
    return story


# ---------- goals ----------

def _goals(goals, names):
    out, score = [], {OURS: 0, THEIRS: 0}
    for g in goals:
        score[g["team"]] += 1
        out.append(dict(g, ours=g["team"] == OURS, name=names[g["team"]],
                        running=(score[OURS], score[THEIRS]),
                        how=moments.HOW.get(g.get("build_up"))))
    return out


def _headline(story, game):
    """Two or three plain sentences: how the score moved."""
    goals, names = story["goals"], story["names"]
    if not goals:
        return ""
    half = [g for g in goals if config.half_for(game, g["video_seconds"]) == 1]
    a, b = half[-1]["running"] if half else (0, 0)
    said = []
    if config.half_for(game, goals[-1]["video_seconds"]) == 2 or game.get("second_half_start"):
        if a == b:
            said.append(f"It was {a}\u2013{b} at halftime.")
        else:
            lead = OURS if a > b else THEIRS
            said.append(f"{names[lead]} led {max(a, b)}\u2013{min(a, b)} at halftime.")
        end = goals[-1]["running"]
        after = [(names[OURS], end[0] - a), (names[THEIRS], end[1] - b)]
        after = [f"{name} scored {n}" for name, n in after if n]
        said.append(" and ".join(after) + " after the break." if after
                    else "There were no goals after the break.")
    return " ".join(said)


# ---------- the numbers ----------

def _numbers(stats, game, shots, counted):
    """[(label, [1st half pair, 2nd half pair, whole game pair])]. Rows nobody counted
    are left out, so a report never shows a zero that only means "not watched"."""
    def split(items):
        pairs = []
        for half in (1, 2, None):
            mine = [e for e in items if half is None
                    or config.half_for(game, e["video_seconds"]) == half]
            pairs.append(tuple(sum(e["team"] == t for e in mine) for t in (OURS, THEIRS)))
        return pairs
    rows = [("Goals", split([s for s in shots if s.get("outcome") == "goal"]))]
    if counted:
        rows += [("Shots", split(shots)),
                 ("On target", split([s for s in shots if s.get("outcome") in ("goal", "on_target")]))]
    sets = events_of(stats["events"], "set_piece")
    corners = [e for e in sets if e.get("subtype") == "corner"]
    if corners:
        rows.append(("Corners", split(corners)))
    kicks = [k for t in (OURS, THEIRS) for k in
             danger_free_kicks([e for e in stats["events"] if e.get("team") == t])]
    if kicks:
        rows.append(("Free kicks near the box", split(kicks)))
    share = [_third_share(stats, half) for half in (1, 2, None)]
    if all(share):
        rows.append(("Play in the last third", [tuple(f"{v:.0f}%" for v in pair) for pair in share]))
    return rows


def _third_share(stats, half):
    """How much of the game was played in each team's attacking third (%)."""
    rows = [(x, w) for h, _, x, w, _ in stats["flow"] if half in (None, h)]
    total = sum(w for _, w in rows)
    if not total:
        return None
    return tuple(100 * sum(w for x, w in rows if test(x)) / total
                 for test in (lambda x: x > 200 / 3, lambda x: x < 100 / 3))


def flow(stats):
    """Which end the game was played at, in bars of BIN minutes:
    [{"half", "from", "to" (film seconds), "value" -1..1}], + = toward the other goal."""
    game, bars = stats["game"], {}
    for half, t, x, w, _ in stats["flow"]:
        start = game["kickoff_s"] if half == 1 else game["second_half_start_s"]
        bars.setdefault((half, int((t - start) // (BIN * 60))), []).append((x - 50, w))
    out = []
    for (half, i), rows in sorted(bars.items()):
        weight = sum(w for _, w in rows)
        if weight < 60:                                  # under a minute of play says nothing
            continue
        start = (game["kickoff_s"] if half == 1 else game["second_half_start_s"]) + i * BIN * 60
        out.append({"half": half, "from": start, "to": start + BIN * 60,
                    "value": sum(x * w for x, w in rows) / weight / 50})
    return out


# ---------- chances and set pieces ----------

def _starts(shots):
    """How each team's chances began: [(label, (ours, theirs), (our goals, their goals))]."""
    rows = []
    for key, label in moments.HOW.items():
        mine = [s for s in shots if s.get("build_up") == key]
        if mine:
            rows.append((label, tuple(sum(s["team"] == t for s in mine) for t in (OURS, THEIRS)),
                         tuple(sum(s["team"] == t and s.get("outcome") == "goal" for s in mine)
                               for t in (OURS, THEIRS))))
    return sorted(rows, key=lambda r: -sum(r[1]))


LEADS_TO = 25                # seconds: a shot this soon after a set piece came from it (GUESS)


def _set_pieces(events, shots):
    """Corners, free kicks near the box and penalties, each with what came of it."""
    taken = [e for e in events_of(events, "set_piece")
             if e.get("subtype") in ("corner", "free_kick", "penalty")]
    came_from = {}                                       # set piece -> the shots it led to
    for s in shots:
        reach = 90 if s.get("build_up") == "penalty" else LEADS_TO
        before = [i for i, e in enumerate(taken) if e["team"] == s["team"]
                  and 0 <= s["video_seconds"] - e["video_seconds"] <= reach]
        if before and s.get("build_up") in ("set_piece", "penalty"):
            came_from.setdefault(before[-1], []).append(s)
    out = []
    for i, e in enumerate(taken):
        after = came_from.get(i, [])
        result = "goal" if any(s.get("outcome") == "goal" for s in after) else \
            "shot" if after else None
        out.append(dict(e, label=moments.TYPES[e["subtype"]], result=result))
    return out


def _players(events):
    """[(team, shirt, [moments])] for shirt numbers someone read on film."""
    found = {}
    for e in sorted(events, key=lambda e: e["video_seconds"]):
        if e.get("shirt"):
            found.setdefault((e["team"], e["shirt"]), []).append(e)
    return [(team, shirt, items) for (team, shirt), items in
            sorted(found.items(), key=lambda kv: -len(kv[1]))]


def outcome_words(shot):
    """"Goal", "Saved"... for a list of chances."""
    return "Goal" if shot.get("outcome") == "goal" else \
        moments.OUTCOMES.get(shot.get("outcome"), "Shot")
