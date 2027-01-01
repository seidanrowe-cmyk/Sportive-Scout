"""One film, both teams: a report for the other team comes from the same log, seen
from their side. And nothing is counted twice, or claimed without being seen."""
from src import aggregate, insights
from tests.conftest import frame, make_game


def cfg(*games):
    return {"matchup": {"our_team": "Us FC", "opponent": "Them FC"}, "games": list(games)}


def test_other_team_gets_a_report_from_the_same_film(write_log):
    log = [frame(0, "analyzed_team", zone=(6, 1)),
           frame(8, "other_team", zone=(5, 4), events=[{"type": "turnover", "team": "analyzed_team"}]),
           frame(16, "other_team", zone=(1, 4))]
    logs = write_log("g1", log)
    us = aggregate.team_profile(cfg(make_game()), "Us FC", logs)
    them = aggregate.team_profile(cfg(make_game()), "Them FC", logs)
    assert round(us["possession_pct"]) == 33 and round(them["possession_pct"]) == 67
    assert them["heat_in"][0, 5] == 1           # our [1,4] corner is their [6,1]
    assert them["heat_in"][0, 1] == 1           # [5,4] -> [2,1]
    assert len(us["turnovers"]) == 1 and not them["turnovers"]
    assert us["minutes_covered"] == them["minutes_covered"]


def test_goals_score_and_strength_flip(write_log):
    game = make_game(goal_times=[{"time": "10:00", "team": "other_team", "position": "ST"}],
                     final_score="0-1", opponent_strength="weaker")
    them = aggregate.team_profile(cfg(game), "Them FC", write_log("g1", [frame(0)]))
    assert len(them["goals_for"]) == 1 and not them["goals_against"]
    assert them["games"][0]["final_score"] == "1-0"
    assert them["games"][0]["opponent_strength"] == "stronger"
    assert them["games"][0]["other_team_name"] == "Us FC"


def test_same_film_saved_from_both_sides_counts_once(write_log):
    a = make_game("a", file="game.mp4")
    b = make_game("b", team="Them FC", other="Us FC", file="game.mp4")
    write_log("a", [frame(0)])
    logs = write_log("b", [frame(0), frame(8)])
    assert aggregate.team_profile(cfg(a, b), "Them FC", logs)["frames_logged"] == 2
    assert aggregate.team_profile(cfg(a, b), "Us FC", logs)["frames_logged"] == 1


def test_same_film_added_again_uses_the_newest(write_log):
    a, b = make_game("a", file="game.mp4"), make_game("b", file="game.mp4")
    write_log("a", [frame(0)])
    logs = write_log("b", [frame(0), frame(8)])
    assert aggregate.team_profile(cfg(a, b), "Us FC", logs)["frames_logged"] == 2


def tracked(n, **kw):
    return [dict(frame(i * 8, **kw), source_detail="tracking", covers_seconds=8) for i in range(n)]


def test_free_tracking_never_claims_few_shots(write_log):
    p = aggregate.team_profile(cfg(make_game()), "Us FC", write_log("g1", tracked(300)))
    assert p["minutes_covered"] >= 20 and not p["shots_counted"]
    said = " ".join(f["title"] for f in insights.strengths(p) + insights.weaknesses(p))
    assert "chances" not in said and "shots" not in said.lower()


def test_a_few_frames_are_not_a_pattern(write_log):
    log = tracked(6, possession="other_team", block="low")
    p = aggregate.team_profile(cfg(make_game()), "Us FC", write_log("g1", log))
    assert insights.weaknesses(p) == [] and insights.strengths(p) == []
