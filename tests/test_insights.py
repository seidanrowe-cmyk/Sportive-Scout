"""Strengths, weaknesses and the game plan rules.

Each test builds a small hand-made team profile, so the numbers that should
(or should not) trigger a rule are right there in the test.
"""
from collections import Counter

from src import aggregate, insights


def profile(team="Team", minutes=90, **overrides):
    """A team profile with nothing in it, plus whatever the test sets."""
    p = {
        "team": team, "games": [], "frames_logged": 0, "frames_wide": 0,
        "minutes_covered": minutes, "avg_confidence": 0.7,
        "heat_all": aggregate.empty_heat(), "heat_in": aggregate.empty_heat(),
        "heat_out": aggregate.empty_heat(),
        "possession": Counter({"analyzed_team": 50, "other_team": 50}),
        "shape_in": Counter(), "shape_out": Counter(), "block_in": Counter(),
        "block_out": Counter(), "other_shape_in": Counter(), "other_shape_out": Counter(),
        "attack_side": Counter(), "defend_side": Counter(), "players": Counter(),
        "spots_in": {}, "spots_out": {},
        "events_for": [], "events_against": [],
        # 9 shots each way per 90: neither "a lot" nor "few"
        "shots_for": [shot("analyzed_team", "goal" if i < 2 else "on_target",
                            position="CM" if i == 1 else "ST") for i in range(9)],
        "shots_against": [shot("other_team", "goal" if i < 2 else "on_target",
                            position="CM" if i == 1 else "ST") for i in range(9)],
    }
    p.update(overrides)
    aggregate._add_summary(p)
    return p


def shot(team, outcome="on_target", build_up="central", position="ST"):
    return {"type": "shot", "team": team, "outcome": outcome, "build_up": build_up,
            "position": position, "timestamp": "10:00"}


def event(kind, zone=None, team="analyzed_team", **extra):
    return {"type": kind, "team": team, "zone": zone, "timestamp": "12:00", **extra}


def titles(findings):
    return [f["title"] for f in findings]


def has(findings, text):
    return any(text in t for t in titles(findings))


# ---------- evidence labels ----------

def test_evidence_labels():
    assert insights.evidence_label(1) == insights.ONCE
    assert insights.evidence_label(2) == insights.POSSIBLE
    assert insights.evidence_label(4) == insights.POSSIBLE
    assert insights.evidence_label(5) == insights.STRONG


def test_a_plain_profile_has_no_findings():
    p = profile()
    assert insights.strengths(p) == [] and insights.weaknesses(p) == []


# ---------- strengths ----------

def test_possession_says_nothing_when_the_ball_was_mostly_unseen():
    seen = Counter(analyzed_team=200, other_team=100, contested=100)
    assert has(insights.strengths(profile(possession=seen)), "Controls possession")
    unseen = Counter(analyzed_team=200, other_team=100, contested=1500)
    assert not has(insights.strengths(profile(possession=unseen)), "Controls possession")


def test_possession_strength_from_55_percent():
    assert has(insights.strengths(profile(possession=Counter(analyzed_team=55, other_team=45))),
               "Controls possession")
    assert not has(insights.strengths(profile(possession=Counter(analyzed_team=54, other_team=46))),
                   "Controls possession")


def test_attack_side_strength_needs_share_and_count():
    strong = insights.strengths(profile(attack_side=Counter(right=10, left=6, center=4)))
    assert has(strong, "down their right")
    assert "attack_right" in strong[0]["tags"]
    # Same 50% share but only 2 frames: not enough to call it a pattern.
    assert not has(insights.strengths(profile(attack_side=Counter(right=4, left=2, center=2))),
                   "down their right")


def test_goals_by_position_group():
    goals = [shot("analyzed_team", "goal", position=p) for p in ("ST", "LW", "CM")]
    s = insights.strengths(profile(shots_for=goals + [shot("analyzed_team")] * 6))
    assert has(s, "Most goals come from forwards (2 of 3)")


def test_shot_volume_strength_and_weakness():
    many = [shot("analyzed_team")] * 12
    assert has(insights.strengths(profile(shots_for=many)), "Creates a lot of shots")
    few = [shot("analyzed_team")] * 6
    assert has(insights.weaknesses(profile(shots_for=few)), "Create few chances")


def test_shot_rate_rules_skip_short_samples():
    p = profile(minutes=10, shots_for=[], shots_against=[])
    assert not has(insights.weaknesses(p), "Create few chances")
    assert not has(insights.strengths(p), "Hard to create chances")


def test_counter_strength_from_shots_and_events():
    p = profile(shots_for=[shot("analyzed_team", build_up="counter")] + [shot("analyzed_team")] * 8,
                events_for=[event("counter")])
    assert has(insights.strengths(p), "Dangerous on the counter (2 counters)")


def test_press_strength_needs_high_block():
    presses = [event("press")] * 5
    assert has(insights.strengths(profile(events_for=presses, block_out=Counter(high=8, mid=12))),
               "Presses high")
    assert not has(insights.strengths(profile(events_for=presses, block_out=Counter(high=2, low=18))),
                   "Presses high")


def test_one_set_piece_goal_is_a_strength():
    p = profile(shots_for=[shot("analyzed_team", "goal", "set_piece")] + [shot("analyzed_team")] * 8)
    assert has(insights.strengths(p), "Scored from a set piece")


# ---------- weaknesses ----------

def test_own_half_turnovers_point_the_press_at_the_right_side():
    # Lost on THEIR left (row 1) -> that is OUR right when we face them.
    turnovers = [event("turnover", zone=[2, 1])] * 3 + [event("turnover", zone=[5, 1])]
    w = insights.weaknesses(profile(events_for=turnovers))
    found = next(f for f in w if "Lose the ball in their own half" in f["title"])
    assert "(3 times)" in found["title"] and "their left" in found["title"]
    assert "press_right" in found["tags"]


def test_one_own_half_turnover_is_not_a_weakness():
    w = insights.weaknesses(profile(events_for=[event("turnover", zone=[1, 2])]))
    assert not has(w, "Lose the ball")


def test_defend_side_weakness_tags_the_attackers_side():
    w = insights.weaknesses(profile(defend_side=Counter(left=12, center=4, right=4)))
    found = next(f for f in w if "down their left" in f["title"])
    assert found["tags"] == ["attack_right"]


def test_block_weaknesses():
    assert has(insights.weaknesses(profile(block_out=Counter(high=8, mid=12))), "High defensive line")
    assert has(insights.weaknesses(profile(block_out=Counter(low=10, mid=10))), "Sit deep")


def test_low_possession_weakness():
    assert has(insights.weaknesses(profile(possession=Counter(analyzed_team=42, other_team=58))),
               "Struggle to keep the ball")


def test_set_piece_and_counter_shots_against():
    against = [shot("other_team", "goal", "set_piece"), shot("other_team", build_up="counter")]
    w = insights.weaknesses(profile(shots_against=against + [shot("other_team")] * 7))
    assert has(w, "Gave up a goal from a set piece")
    assert has(w, "Caught on the counter (1 shot conceded)")


# ---------- the game plan ----------

def test_game_plan_matches_their_weakness_to_our_strength():
    us = profile("Us", attack_side=Counter(right=12, left=4, center=4))
    them = profile("Them", defend_side=Counter(left=12, center=4, right=4))
    plan = insights.game_plan(us, them)
    top = plan["exploit"][0]
    assert "down their left" in top["item"]["title"]
    assert any("down their right" in m for m in top["matches"])


def test_game_plan_flags_our_weakness_against_their_strength():
    us = profile("Us", block_out=Counter(high=10, mid=10))                 # space behind us
    them = profile("Them", shots_for=[shot("analyzed_team", build_up="counter")] * 2
                   + [shot("analyzed_team")] * 7)                        # they counter
    plan = insights.game_plan(us, them)
    assert any("High defensive line" in w["title"] for w in plan["fix"])
    counter = next(c for c in plan["counter"] if "counter" in c["item"]["title"])
    assert any("High defensive line" in m for m in counter["matches"])


def test_first_15_checks_use_their_formation():
    them = profile("Them", shape_out=Counter({"4-5-1": 3}), block_out=Counter(low=6),
                   shape_in=Counter({"4-2-3-1": 3}))
    checks = insights.game_plan(profile("Us"), them)["first_15"]
    assert checks[0] == "Are they defending in a 4-5-1 low block?"
    assert checks[1] == "Do they build up in a 4-2-3-1?"


def test_context_notes_warn_about_small_samples_and_opponents():
    p = profile(minutes=30, games=[{"other_team_name": "X", "opponent_strength": "weaker",
                                    "playoff": True, "final_score": "3-0"}])
    notes = insights.context_notes(p)
    assert any("opponent was weaker" in n for n in notes)
    assert any("playoff" in n for n in notes)
    assert any("Only 30 minutes" in n for n in notes)


def test_possession_edge_needs_more_than_luck():
    title = "Controls possession"
    assert not has(insights.strengths(profile(possession=Counter(analyzed_team=9, other_team=7))), title)
    hint = [f for f in insights.strengths(profile(possession=Counter(analyzed_team=73, other_team=58)))
            if f["title"].startswith(title)]
    assert hint and hint[0]["evidence"] == insights.POSSIBLE
    sure = [f for f in insights.strengths(profile(possession=Counter(analyzed_team=300, other_team=200)))
            if f["title"].startswith(title)]
    assert sure[0]["evidence"] == insights.STRONG


def test_free_analysis_never_says_zero_corners():
    us = profile(shots_for=[shot("analyzed_team", "goal", "set_piece")], shots_counted=False)
    notes = insights._set_piece_notes(us, profile(shots_counted=False))
    assert notes == [f"{us['team']} scored 1 goal from a set piece."]
