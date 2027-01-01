"""What each report page shows: the findings in coach words plus their pitch diagrams."""
from src import coach_summary, story
from src.insights import context_notes, enough, game_plan, possession_clear, strengths, weaknesses
from src.visualize import share
from src.web import pitch_svg as pitch


MIN_LOST = 4          # fewer lost balls than this says more about the film than the team


def enough_film(us, them):
    return bool(us["frames_wide"] or them["frames_wide"])


def summary(us, them):
    data = coach_summary.build(us, them)
    for t in data["takeaways"]:
        ours = t["kind"] == "fix"
        t["area"] = pitch.finding_area(t["tags"], "them" if ours else "us")
        t["seen"] = coach_summary.times_seen(t)
    return {"takeaways": data["takeaways"], "drill": data["drill"], "stories": story.games(us, them),
            "missing": [p["team"] for p in (us, them) if not p["frames_wide"]]}


def _team(p, who):
    poss = p["possession_pct"]
    clear = p["possession"]["analyzed_team"] + p["possession"]["other_team"]
    lost = p["turnovers"] if len(p["turnovers"]) >= MIN_LOST else []
    numbers = [("With the ball", f"{poss:.0f}%" if poss is not None else None,
                f"of the {clear} moments someone clearly had it"
                + ("" if possession_clear(p) else ". A rough guide: most of the time the ball "
                   "was too small to tell")),
               ("Lost the ball", len(lost) or None, "times we saw it change hands"),
               ("Pressed high", sum(e["type"] == "press" for e in p["events_for"]) or None,
                "times, 3 or more players on the ball"),
               ("Goals", f"{len(p['goals_for'])}–{len(p['goals_against'])}"
                if p["goals_for"] or p["goals_against"] else None, "for and against")]
    sides = [(side, share(p["attack_side"], side)) for side in ("left", "center", "right")]
    shots_for = pitch.shots(p["shots_for"], "Shots taken", who)
    shots_against = pitch.shots(p["shots_against"], "Shots conceded", "other")
    return {
        "p": p, "who": who, "numbers": [n for n in numbers if n[1] is not None],
        "minutes": round(p["minutes_covered"]), "notes": context_notes(p),
        "formation_in": pitch.formation(p["formation_in"], None, p["positions_in"],
                                        "With the ball", who),
        "formation_out": pitch.formation(p["formation_out"], p["block_out_main"],
                                         p["positions_out"], "Without the ball", who),
        "heat_all": pitch.heat(p["heat_all"], "Where the ball is", who),
        "heat_in": pitch.heat(p["heat_in"], "Where the ball is when they have it", who),
        "heat_out": pitch.heat(p["heat_out"], "Where the ball is when the other team has it", who),
        "turnovers": pitch.dots(lost, "Where they lose the ball", "turnovers", who) if lost else None,
        "sides": sides if enough(p["attack_side"]) and possession_clear(p) else None,
        "shots_for": shots_for, "shots_against": shots_against,
        "shots_counted": p["shots_counted"] or p["close_looks"],
        "goals": sorted([dict(g, ours=True) for g in p["goals_for"]]
                        + [dict(g, ours=False) for g in p["goals_against"]],
                        key=lambda g: g.get("game_minute") or 0),
        "strengths": strengths(p), "weaknesses": weaknesses(p),
    }


def plan(us, them):
    return {"plan": game_plan(us, them)}


def game(us, them):
    """The story of every film these teams play in."""
    stories = story.games(us, them)
    for s in stories:
        ours = dict(names=(s["names"]["analyzed_team"], s["names"]["other_team"]))
        for g in s["goals"]:
            g["spot"] = pitch.spot(g, "us" if g["ours"] else "them") if g.get("xy") else None
        s.update(ours, flow_chart=pitch.flow(s["flow"], s["goals"], s["names"]),
                 maps=[pitch.shots(_as_attacking([x for x in s["shots"] if x["team"] == team], team),
                                   f"Shots by {s['names'][team]}", who)
                       for team, who in (("analyzed_team", "us"), ("other_team", "them"))])
        for shot in s["shots"]:
            shot["result"] = story.outcome_words(shot)
            shot["how"] = story.moments.HOW.get(shot.get("build_up"))
    return {"stories": stories}


def _as_attacking(shots, team):
    """Every shot map shows the team that shot going left to right."""
    if team == "analyzed_team":
        return shots
    return [dict(s, xy=[100 - s["xy"][0], 100 - s["xy"][1]]) if s.get("xy") else s for s in shots]


PAGES = {"summary": summary, "game": game, "plan": plan,
         "us": lambda us, them: _team(us, "us"), "them": lambda us, them: _team(them, "them")}


def home(us, them):
    """The home page uses the sample report's own numbers and drawings."""
    def spots(p, key, flip):
        return [{"x": 100 - x if flip else x, "y": 100 - y if flip else y, "pos": pos}
                for x, y, pos, _ in p[key]]
    top = summary(us, them)
    return {"us": us, "them": them, "takeaways": top["takeaways"], "drill": top["drill"],
            "ours": spots(us, "positions_in", False), "theirs": spots(them, "positions_out", True),
            "heat": us["heat_in"], "heat_svg": pitch.heat(them["heat_in"], "Where the ball is", "them"),
            "turnovers_svg": pitch.dots(them["turnovers"], "Where they lose the ball",
                                        "turnovers", "them"),
            "shape_svg": pitch.formation(them["formation_out"], them["block_out_main"],
                                         them["positions_out"], "Without the ball", "them")}
