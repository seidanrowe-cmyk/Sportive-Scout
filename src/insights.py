"""Strengths, weaknesses, counters and the matchup game plan.

Each finding comes from a simple rule over a team profile (see aggregate.py),
with the count and timestamps that back it up. Findings carry `tags`, always
written from the ATTACKING team's point of view (e.g. "attack_left" means
"attacks get through down the attacker's left"). That lets an opponent
weakness be matched to one of our strengths with the same tag.
"""
from src.aggregate import events_of, share as share_of
from src.visualize import POSITION_GROUPS, position_group

STRONG, POSSIBLE, ONCE = "strong pattern", "possible pattern", "seen once"
ONE_ONLY = "It happened once, so watch it before building a plan on it."
OPPOSITE = {"left": "right", "right": "left", "center": "center"}


def evidence_label(count):
    """Strong pattern (5+), possible pattern (2-4) or seen once."""
    if count >= 5:
        return STRONG
    if count >= 2:
        return POSSIBLE
    return ONCE


# Rules about a share of the game ("sits deep 59% of the time") need this many
# moments before they say anything, and this many to be called strong.
MIN_MOMENTS, STRONG_MOMENTS = 12, 40


def enough(counter):
    """Were enough moments seen to talk about shares of this at all?"""
    return sum(counter.values()) >= MIN_MOMENTS


def share_evidence(count):
    return STRONG if count >= STRONG_MOMENTS else POSSIBLE


CLEAR_SHARE = 0.4            # of the moments in play (GUESS)


def possession_lead(p):
    """How sure it is that one team had the ball more: how far the share is from 50-50,
    in units of its own luck (the standard error). 2 = hardly luck, 1 = a hint."""
    ours, theirs = p["possession"]["analyzed_team"], p["possession"]["other_team"]
    n = ours + theirs
    if n < MIN_MOMENTS or not possession_clear(p):
        return 0
    return abs(ours / n - 0.5) / (0.5 / n ** 0.5)


def possession_clear(p):
    """Was it clear who had the ball often enough to speak for the whole game? On one film
    with 16% clear, looking at other moments moved the share from 44% to 50%."""
    ours, theirs = p["possession"]["analyzed_team"], p["possession"]["other_team"]
    return ours + theirs >= CLEAR_SHARE * (ours + theirs + p["possession"]["contested"])


def few_shots_known(p):
    """Only say "few shots" when every shot would have been seen."""
    return p.get("shots_counted", True) and p["minutes_covered"] >= 20


def finding(kind, title, detail, count, items=(), tags=(), action="",
            share=False, evidence=None):
    """One strength or weakness. `action` = how to counter it / how to exploit it.
    `share`: `count` is moments of a share of the game, not separate events."""
    stamps = [f"{e['timestamp']}" for e in items if e.get("timestamp")]
    return {"kind": kind, "title": title, "detail": detail, "count": count,
            "evidence": evidence or (share_evidence(count) if share else evidence_label(count)),
            "timestamps": stamps[:12],
            "moments": [{"time": e["timestamp"], "game": e.get("game_id")}
                        for e in items if e.get("timestamp")][:12],
            "tags": list(tags), "action": action}


MIN_CHANCES = 4              # chances with a known side needed to say where they come from
DANGER_X = 62                # free kicks beyond this (0-100) can go straight into the box
LATE_SECONDS = 15 * 60       # "late" = the last quarter of an hour of play


def chance_side(shots):
    """(side, how many, of how many): the side most marked chances came down, or None."""
    sides = [s["side"] for s in shots if s.get("side") and s.get("build_up") != "set_piece"]
    if len(sides) < MIN_CHANCES:
        return None
    side = max(("left", "right", "center"), key=sides.count)
    return (side, sides.count(side), len(sides)) if sides.count(side) >= 0.45 * len(sides) else None


def danger_free_kicks(events):
    """Free kicks close enough to go into the box, as the team that got them attacks."""
    near = [e for e in events_of(events, "set_piece", subtype="free_kick") if e.get("xy")]
    return [e for e in near if (e["xy"][0] if e["team"] == "analyzed_team"
                                else 100 - e["xy"][0]) >= DANGER_X]


def late_goals(p, goals):
    """Goals in the last 15 minutes of a game whose end is known."""
    ends = {g["game_id"]: g["game"].get("game_end_s") for g in p.get("per_game", [])}
    return [g for g in goals if ends.get(g.get("game_id")) and g.get("video_seconds") is not None
            and ends[g["game_id"]] - g["video_seconds"] <= LATE_SECONDS]


def per90(p, n):
    return n * p["per90"]


# ---------- strengths ----------

def strengths(p):
    out = []
    poss = p["possession_pct"]
    if poss is not None and poss >= 55 and possession_lead(p) >= 1:
        out.append(finding(
            "strength", f"Controls possession ({poss:.0f}%)",
            "They keep the ball for long spells.", p["possession"]["analyzed_team"],
            tags=["possession"], share=True,
            evidence=STRONG if possession_lead(p) >= 2 else POSSIBLE,
            action="Stay compact and let them pass in harmless areas; win it in midfield "
                   "and break fast before they can reset."))

    marked_side = chance_side(p["shots_for"])
    side, pct = _main_side(p["attack_side"])
    if marked_side:                     # chances someone saw say more than where the ball was
        side, n, of = marked_side
        items = [s for s in p["shots_for"] if s.get("side") == side
                 and s.get("build_up") != "set_piece"]
        scored = sum(s.get("outcome") == "goal" for s in items)
        where = "through the middle" if side == "center" else f"down their {side}"
        out.append(finding(
            "strength", f"Most chances come {where} ({n} of {of})",
            f"{_plural(scored, 'goal')} came that way." if scored else "None of them went in.",
            n, items=items, tags=[f"attack_{side}"],
            action="Keep the center backs and midfield close together and push them wide."
            if side == "center" else
            f"Our {OPPOSITE[side]} back needs help on that side: the {OPPOSITE[side]}-sided "
            "midfielder tucks in behind, and nobody dives in near the box."))
    elif side and pct >= 45 and enough(p["attack_side"]):
        if side == "center":
            out.append(finding(
                "strength", f"Attacks mostly through the middle ({pct:.0f}% of final-third possession)",
                "Final-third possession is concentrated centrally.", p["attack_side"][side],
                tags=["attack_center"], share=True,
                action="Keep the midfield and center backs tight together and force them wide, "
                       "where crosses are easier to defend."))
        else:
            out.append(finding(
                "strength", f"Attacks mostly down their {side} ({pct:.0f}% of final-third possession)",
                f"Most of their final-third possession is on their {side} side.",
                p["attack_side"][side], tags=[f"attack_{side}"], share=True,
                action=f"Shift our block toward that side: our {OPPOSITE[side]} back and "
                       f"{OPPOSITE[side]}-sided midfielder must defend it together, with a "
                       "central midfielder ready to cover."))

    goals = p["goals_for"]
    group, n = _main_position_group(goals)
    if len(goals) >= 2 and n * 2 > len(goals):
        out.append(finding(
            "strength", f"Most goals come from {group.lower()}s ({n} of {len(goals)})",
            "Their scoring is concentrated in one area of the team.", n,
            items=[g for g in goals if _group(g.get("position")) == group],
            tags=[f"scorer_{group.lower()}"],
            action=f"Keep tight marking on their {group.lower()}s in and around the box; "
                   "don't let them turn or run in behind."))

    late = late_goals(p, goals)
    if len(late) >= 2 and len(late) >= 0.5 * len(goals):
        out.append(finding(
            "strength", f"Score late ({len(late)} of {len(goals)} goals in the last 15 minutes)",
            "They keep going when the other team tires.", len(late), items=late, tags=["late"],
            action="Save two subs for the last 20 minutes, and keep the back line's shape when "
                   "chasing or protecting a result."))

    if few_shots_known(p) and len(goals) >= 3 and len(goals) >= len(p["shots_for"]) / 3:
        out.append(finding(
            "strength", f"Take their chances ({len(goals)} goals from {len(p['shots_for'])} shots)",
            "They don't need many looks at goal.", len(goals), items=goals, tags=["finishing"],
            action="Stop the last pass, not just the shot: get a body between the ball and the "
                   "six-yard box early."))

    shots_90 = per90(p, len(p["shots_for"]))
    if p["minutes_covered"] >= 20 and shots_90 >= 12:
        out.append(finding(
            "strength", f"Creates a lot of shots ({shots_90:.0f} per 90)",
            "They get the ball into shooting areas often.", len(p["shots_for"]),
            items=p["shots_for"], tags=["shooting"],
            action="Protect the area in front of our box: a holding midfielder screens, "
                   "defenders step to block shots."))

    crosses = events_of(p["events_for"], "cross")
    if len(crosses) >= 5:
        out.append(finding(
            "strength", f"Crosses a lot ({len(crosses)} crosses)",
            "Wide delivery is a main way they create chances.", len(crosses),
            items=crosses, tags=["crosses"],
            action="Stop crosses at the source by doubling up on their wide players, and "
                   "always have the far post covered."))

    counters = _moves(p["shots_for"], p["events_for"])
    if len(counters) >= 2:
        out.append(finding(
            "strength", f"Dangerous on the counter ({len(counters)} counters)",
            "They attack quickly after winning the ball.", len(counters),
            items=counters, tags=["counter"],
            action="When we attack, keep 2 or 3 players behind the ball, and get back "
                   "fast when we lose it."))

    presses = events_of(p["events_for"], "press")
    if len(presses) >= 5 and share_of(p["block_out"], "high") >= 35:
        out.append(finding(
            "strength", f"Presses high ({len(presses)} presses)",
            "They try to win the ball back near our goal.", len(presses),
            items=presses, tags=["press"],
            action="Move the ball quickly past their first line, use the goalkeeper as an "
                   "extra passer, and go long into the space behind their press."))

    set_pieces = _dead_balls(p["shots_for"])
    scored = [s for s in set_pieces if s.get("outcome") == "goal"]
    if len(set_pieces) >= 3 or scored:
        won = _with_build_up(scored, "penalty")
        out.append(finding(
            "strength",
            (f"Set-piece threat ({len(set_pieces)} shots from set pieces"
             + (f", {_plural(len(scored), 'goal')}" if scored else "") + ")") if len(set_pieces) > 1
            else "Scored from a set piece",
            "Corners and free kicks turn into chances."
            + (f" {_plural(len(won), 'goal')} came from the penalty spot." if won else "") if len(set_pieces) > 1 else ONE_ONLY,
            len(set_pieces),
            items=set_pieces, tags=["set_piece"],
            action="Mark their tallest players tightly at corners and free kicks, and "
                   "clear the second ball quickly."))

    long_balls = events_of(p["events_for"], "long_ball")
    if len(long_balls) >= 5:
        out.append(finding(
            "strength", f"Play direct ({len(long_balls)} long balls)",
            "They often skip midfield with long passes.", len(long_balls),
            items=long_balls, tags=["long_ball"],
            action="Win the first header, have a midfielder collect the second ball, and "
                   "keep our back line from getting caught too high."))

    against_90 = per90(p, len(p["shots_against"]))
    if few_shots_known(p) and against_90 <= 6:
        out.append(finding(
            "strength", f"Hard to create chances against ({against_90:.0f} shots conceded per 90)",
            "Opponents rarely get shots off.", int(p["minutes_covered"]), share=True,
            items=p["shots_against"], tags=["solid_defense"],
            action="Be patient; quick switches of play and shots from the edge of the box "
                   "may be the best chances."))
    return out


# ---------- weaknesses ----------

def weaknesses(p):
    out = []
    marked_side = chance_side(p["shots_against"])
    own_half = [t for t in p["turnovers"] if t.get("zone") and t["zone"][0] <= 3]
    if len(own_half) >= 2:
        side = _most_common_side(own_half)
        if side == "center":
            where, focus = ", mostly centrally", "through the middle"
        else:
            where, focus = f", mostly on their {side} side", f"on their {side} (our {OPPOSITE[side]})"
        out.append(finding(
            "weakness", f"Lose the ball in their own half ({len(own_half)} times){where}",
            "Turnovers close to their own goal.", len(own_half),
            items=own_half, tags=["press", f"press_{OPPOSITE[side]}"],
            action=f"Press their build-up hard, especially {focus}. "
                   "A turnover there is close to their goal."))

    side, pct = _main_side(p["defend_side"])
    if marked_side and marked_side[0] != "center":
        attacker_side, n, of = marked_side
        side = OPPOSITE[attacker_side]
        items = [s for s in p["shots_against"] if s.get("side") == attacker_side
                 and s.get("build_up") != "set_piece"]
        scored = sum(s.get("outcome") == "goal" for s in items)
        out.append(finding(
            "weakness", f"Most chances against them come down their {side} ({n} of {of})",
            f"{_plural(scored, 'goal')} conceded that way." if scored else
            "None of them went in, but the space was there.",
            n, items=items, tags=[f"attack_{attacker_side}"],
            action=f"Attack down our {attacker_side}: get a runner past their {side} back early, "
                   "and keep a second player close for the ball inside."))
    elif side and side != "center" and pct >= 45 and enough(p["defend_side"]):
        attacker_side = OPPOSITE[side]
        out.append(finding(
            "weakness", f"Opponents get into their box down their {side} ({pct:.0f}%)",
            f"When defending deep, most of the danger comes down their {side} side.",
            p["defend_side"][side], tags=[f"attack_{attacker_side}"], share=True,
            action=f"Attack down our {attacker_side}: that is their {side} side, where "
                   "opponents already find space."))

    against_90 = per90(p, len(p["shots_against"]))
    if p["minutes_covered"] >= 20 and against_90 >= 12:
        out.append(finding(
            "weakness", f"Concede a lot of shots ({against_90:.0f} per 90)",
            "Opponents get into shooting positions often.", len(p["shots_against"]),
            items=p["shots_against"], tags=["shooting"],
            action="Shoot early and often; get bodies into the box for rebounds."))

    kicks = danger_free_kicks(p["events_against"])
    if len(kicks) >= 3:
        out.append(finding(
            "weakness", f"Give away free kicks near their box ({len(kicks)})",
            "Each one is a free ball into the box.", len(kicks), items=kicks, tags=["fouls"],
            action="Run at them in the last third and keep the ball moving: they foul there. Have "
                   "the delivery and the runs ready before the whistle."))

    late = late_goals(p, p["goals_against"])
    if len(late) >= 2 and len(late) >= 0.5 * len(p["goals_against"]):
        out.append(finding(
            "weakness", f"Fade late ({len(late)} of {len(p['goals_against'])} goals conceded in the "
            "last 15 minutes)", "The gaps open up as they tire or chase the game.", len(late),
            items=late, tags=["late"],
            action="Bring on fresh, fast forwards for the last 20 minutes and keep attacking."))

    sp_against = _dead_balls(p["shots_against"])
    goals = sum(s.get("outcome") == "goal" for s in sp_against)
    if goals or len(sp_against) >= 3:            # every team gives up a header or two
        out.append(finding(
            "weakness",
            f"Vulnerable at set pieces ({len(sp_against)} shots, {_plural(goals, 'goal')} conceded)"
            if len(sp_against) > 1 else f"Gave up a {'goal' if goals else 'shot'} from a set piece",
            "Corners and free kicks against them lead to chances." if len(sp_against) > 1 else ONE_ONLY,
            len(sp_against),
            items=sp_against, tags=["set_piece"],
            action="Win corners and free kicks near their box, and practice our best "
                   "set-piece routines this week."))

    counter_against = _with_build_up(p["shots_against"], "counter")
    broke = sum(s.get("outcome") == "goal" for s in counter_against)
    if counter_against:
        out.append(finding(
            "weakness", f"Caught on the counter ({_plural(len(counter_against), 'shot')}"
            + (f", {_plural(broke, 'goal')}" if broke else "") + " conceded)",
            "Chances against them come after they lose the ball going forward.",
            len(counter_against), items=counter_against, tags=["counter"],
            action="Stay compact, let them commit players forward, then break fast."))

    high = share_of(p["block_out"], "high")
    if high >= 40 and enough(p["block_out"]):
        out.append(finding(
            "weakness", f"High defensive line leaves space behind ({high:.0f}% of the time they defend)",
            "They defend far up the field.", p["block_out"]["high"],
            tags=["long_ball", "counter"], share=True,
            action="Play balls in behind their defense for our fastest forwards; "
                   "beat the first press and the space is there."))

    low = share_of(p["block_out"], "low")
    if low >= 50 and enough(p["block_out"]):
        out.append(finding(
            "weakness", f"Sit deep without the ball ({low:.0f}% of the time they defend)",
            "They give up space in front of their defense.", p["block_out"]["low"],
            tags=["possession", "shooting"], share=True,
            action="Be patient with the ball, switch play to stretch them, and shoot "
                   "from the edge of the box."))

    poss = p["possession_pct"]
    if poss is not None and poss <= 42 and possession_lead(p) >= 1:
        out.append(finding(
            "weakness", f"Struggle to keep the ball ({poss:.0f}% possession)",
            "They spend long spells without the ball.", p["possession"]["other_team"],
            tags=["press", "possession"], share=True,
            evidence=STRONG if possession_lead(p) >= 2 else POSSIBLE,
            action="Press them early; they are not comfortable keeping the ball."))

    shots_90 = per90(p, len(p["shots_for"]))
    if few_shots_known(p) and len(p["shots_for"]) >= 6 and \
            len(p["goals_for"]) <= len(p["shots_for"]) / 6:
        out.append(finding(
            "weakness", f"Don't take their chances ({_plural(len(p['goals_for']), 'goal')} from "
            f"{len(p['shots_for'])} shots)", "They get looks at goal but rarely finish.",
            len(p["shots_for"]), items=p["shots_for"], tags=["wasteful"],
            action="Stay calm after a shot against: clear the rebound and play. Don't gamble on "
                   "tackles in the box."))

    if few_shots_known(p) and shots_90 <= 6:
        out.append(finding(
            "weakness", f"Create few chances ({shots_90:.0f} shots per 90)",
            "They struggle to get shots off.", int(p["minutes_covered"]), share=True,
            items=p["shots_for"], tags=["few_chances"],
            action="Stay organized and don't over-commit; they rely on mistakes to score."))
    return out


# ---------- context ----------

def context_notes(p):
    """Warnings about game context that change how much the numbers mean."""
    notes = []
    for g in p["games"]:
        vs = g.get("other_team_name") or "opponent"
        strength = g.get("opponent_strength")
        if strength == "weaker":
            notes.append(f"vs {vs}: opponent was weaker, so attacking numbers may look better than usual.")
        elif strength == "stronger":
            notes.append(f"vs {vs}: opponent was stronger, so defensive numbers may look worse than usual.")
        if g.get("playoff"):
            notes.append(f"vs {vs}: playoff game, so expect a similar high-stakes approach.")
        if g.get("final_score"):
            notes.append(f"vs {vs}: finished {g['final_score']}.")
    if p["minutes_covered"] < 45:
        notes.append(f"Only {p['minutes_covered']:.0f} minutes analyzed so far; treat patterns as early reads.")
    if p["avg_confidence"] and p["avg_confidence"] < 0.5:
        notes.append("The film was hard to read in places, so double-check the main points on film.")
    return notes


# ---------- the matchup ----------

def game_plan(us, them):
    """Match their strengths/weaknesses against ours."""
    our_s, our_w = strengths(us), weaknesses(us)
    their_s, their_w = strengths(them), weaknesses(them)
    plan = {
        "exploit": [_match(w, our_s) for w in their_w],     # their weakness + our strength
        "counter": [_match(s, our_w) for s in their_s],     # their strength + our weakness
        # what they are good at using first, then anything of ours seen again and again
        "fix": sorted([w for w in our_w if _hits(w, their_s) or w["evidence"] == STRONG],
                      key=lambda w: not _hits(w, their_s)),
        "set_pieces": _set_piece_notes(us, them),
        "first_15": _first_15(them, their_s, their_w),
        "context": context_notes(them),
    }
    plan["exploit"].sort(key=lambda m: -len(m["matches"]))
    plan["counter"].sort(key=lambda m: -len(m["matches"]))
    return plan


def _hits(item, candidates):
    return any(set(item["tags"]) & set(c["tags"]) for c in candidates)


def _match(item, candidates):
    """Pair a finding with any of the other team's findings that share a tag."""
    matches = [c["title"] for c in candidates if set(c["tags"]) & set(item["tags"])]
    return {"item": item, "matches": matches}


def _set_piece_notes(us, them):
    """What was seen at set pieces. The free tracking can't see them, so a team
    nobody looked at closely gets no "0 corners" line."""
    notes = []
    for p, label in ((them, "They"), (us, "We")):
        sp_for = _dead_balls(p["shots_for"])
        sp_against = _dead_balls(p["shots_against"])
        corners = events_of(p["events_for"], "set_piece", subtype="corner")
        looked = p.get("shots_counted", True) or p.get("close_looks")
        if not looked:                      # only the goals typed in are known: no "0 corners"
            goals = [("scored", sp_for), ("gave up", sp_against)]
            notes += [f"{p['team']} {did} {_plural(len(shots), 'goal')} from a set piece."
                      for did, shots in goals if shots]
            continue
        notes.append(f"{label} ({p['team']}): {_plural(len(corners), 'corner')} seen, "
                     f"{_plural(len(sp_for), 'shot')} from set pieces, "
                     f"{_plural(len(sp_against), 'set-piece shot')} conceded.")
    return notes or ["Set pieces weren't watched. Type in the goals, or turn on Claude's close "
                     "look, to get them here."]


def _first_15(them, their_s, their_w):
    """What to check early in the game to confirm or update the plan."""
    checks = []
    if them["formation_out"]:
        block = them["block_out_main"]
        checks.append(f"Are they defending in a {them['formation_out']}"
                      + (f" {block} block" if block else "") + "?")
    if them["formation_in"]:
        checks.append(f"Do they build up in a {them['formation_in']}?")
    for s in their_s[:3]:
        checks.append(f"Is this still true: {s['title'].split(' (')[0].lower()}?")
    for w in their_w[:2]:
        checks.append(f"Test early: {w['action'].split('.')[0].lower()}.")
    return checks


# ---------- small helpers ----------

def _plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def _main_side(counter):
    total = sum(counter.values())
    if not total:
        return None, 0
    side, n = counter.most_common(1)[0]
    return side, 100 * n / total


def _most_common_side(events):
    sides = {"left": 0, "center": 0, "right": 0}
    for e in events:
        y = e["zone"][1]
        sides["left" if y == 1 else "right" if y == 4 else "center"] += 1
    return max(sides, key=sides.get)


def _with_build_up(shots, build_up):
    return [s for s in shots if s.get("build_up") == build_up]


def _dead_balls(shots):
    """Shots from corners, free kicks and penalties."""
    return [s for s in shots if s.get("build_up") in ("set_piece", "penalty")]


SAME_MOVE = 20               # seconds: a break and the shot it ends in are one counter


def _moves(shots, events):
    """Counters, each counted once even when both the break and its shot were marked."""
    found = list(events_of(events, "counter"))
    for s in _with_build_up(shots, "counter"):
        if not any(e.get("game_id") == s.get("game_id") and e.get("video_seconds") is not None
                   and s.get("video_seconds") is not None
                   and 0 <= s["video_seconds"] - e["video_seconds"] <= SAME_MOVE for e in found):
            found.append(s)
    return sorted(found, key=lambda e: e.get("video_seconds") or 0)


def _group(position):
    g = position_group(position)
    return POSITION_GROUPS[g][0] if g else None


def _main_position_group(goals):
    counts = {}
    for g in goals:
        group = _group(g.get("position"))
        if group:
            counts[group] = counts.get(group, 0) + 1
    if not counts:
        return None, 0
    best = max(counts, key=counts.get)
    return best, counts[best]
