"""Logs -> team stats: possession, heat maps, sides, shots, goals, positions."""
from src import aggregate, config
from tests.conftest import frame, make_game


def stats_for(write_log, entries, **game_kw):
    game = make_game(**game_kw)
    return aggregate.game_stats(game, write_log(game["id"], entries))


# ---------- possession and heat maps ----------

def test_possession_counts_only_wide_frames(write_log):
    s = stats_for(write_log, [
        frame(0, "analyzed_team"), frame(4, "analyzed_team"),
        frame(8, "other_team"), frame(12, "other_team", view="close"),
    ])
    assert s["possession"]["analyzed_team"] == 2
    assert s["possession"]["other_team"] == 1
    assert s["frames_logged"] == 4 and s["frames_wide"] == 3


def test_heat_maps_split_by_possession(write_log):
    s = stats_for(write_log, [frame(0, "analyzed_team", zone=(5, 1)),
                              frame(4, "other_team", zone=(2, 3))])
    # heat grids are [row y - 1, column x - 1]
    assert s["heat_in"][0, 4] == 1 and s["heat_in"].sum() == 1
    assert s["heat_out"][2, 1] == 1 and s["heat_out"].sum() == 1
    assert s["heat_all"].sum() == 2


def test_attack_and_defend_sides(write_log):
    s = stats_for(write_log, [
        frame(0, "analyzed_team", zone=(5, 1)),   # final third, their left
        frame(4, "analyzed_team", zone=(6, 4)),   # final third, their right
        frame(8, "analyzed_team", zone=(3, 1)),   # midfield: not counted
        frame(12, "other_team", zone=(1, 2)),     # their defensive third, center
    ])
    assert s["attack_side"] == {"left": 1, "right": 1}
    assert s["defend_side"] == {"center": 1}


def test_shapes_split_by_possession(write_log):
    s = stats_for(write_log, [frame(0, "analyzed_team", shape_in="4-3-3"),
                              frame(4, "other_team", shape_out="4-5-1", block="low")])
    assert s["shape_in"] == {"4-3-3": 1}
    assert s["shape_out"] == {"4-5-1": 1}
    assert s["block_out"] == {"low": 1}


# ---------- shots and goals ----------

SHOT = {"type": "shot", "team": "analyzed_team", "outcome": "on_target", "position": "ST"}


def test_pass2_replaces_pass1_shots_in_its_window(write_log):
    s = stats_for(write_log, [
        frame(100, events=[SHOT]),                                   # pass 1, inside window
        frame(98, source="pass2", batch=1),
        frame(101, source="pass2", batch=1, events=[dict(SHOT, outcome="off_target")]),
        frame(104, source="pass2", batch=1),
        frame(400, events=[SHOT]),                                   # pass 1, outside window
    ])
    outcomes = sorted(sh["outcome"] for sh in s["shots"])
    assert outcomes == ["off_target", "on_target"]


def test_shot_without_spot_gets_zone_center(write_log):
    s = stats_for(write_log, [frame(0, zone=(6, 2), events=[SHOT])])
    assert s["shots"][0]["xy"] == aggregate.zone_center([6, 2])


def test_yaml_goal_added_when_not_logged(write_log):
    goals = [{"time": "10:00", "team": "analyzed_team", "position": "RW", "how": "wide"}]
    s = stats_for(write_log, [frame(0)], goal_times=goals)
    assert len(s["shots"]) == 1
    assert s["shots"][0]["from_yaml"] and s["shots"][0]["position"] == "RW"


def test_yaml_goal_not_doubled_when_logged_nearby(write_log):
    goals = [{"time": "10:00", "team": "analyzed_team", "position": "RW"}]
    logged = dict(SHOT, outcome="goal")
    s = stats_for(write_log, [frame(612, events=[logged])], goal_times=goals)   # 12s off
    assert len(s["shots"]) == 1 and not s["shots"][0].get("from_yaml")


def test_goal_event_counts_as_scored_shot(write_log):
    s = stats_for(write_log, [frame(0, events=[{"type": "goal", "team": "other_team"}])])
    assert s["shots"][0]["type"] == "shot" and s["shots"][0]["outcome"] == "goal"


# ---------- observed positions ----------

def test_position_keys_number_repeated_labels_left_to_right():
    keys = aggregate.position_keys([
        {"pos": "CB", "xy": [20, 60]}, {"pos": "CB", "xy": [20, 40]}, {"pos": "ST", "xy": [80, 50]}])
    assert sorted(keys) == [("CB#1", [20, 40]), ("CB#2", [20, 60]), ("ST", [80, 50])]


def test_average_positions_needs_enough_frames():
    spots = {"ST": [[80, 50], [90, 50], [70, 50]], "LB": [[30, 10], [30, 20]]}
    avg = aggregate.average_positions(spots, min_frames=3)
    assert avg == [(80.0, 50.0, "ST", 3)]


def test_positions_split_by_possession(write_log):
    pos = [{"pos": "LB", "xy": [40, 10]}]
    s = stats_for(write_log, [frame(0, "analyzed_team", positions=pos),
                              frame(4, "other_team", positions=[{"pos": "LB", "xy": [20, 15]}]),
                              frame(8, "contested", positions=pos)])
    assert s["spots_in"] == {"LB": [[40, 10]]}
    assert s["spots_out"] == {"LB": [[20, 15]]}


# ---------- the team profile ----------

def test_profile_combines_games_of_the_same_team(write_log):
    g1, g2 = make_game("g1"), make_game("g2")
    g3 = make_game("g3", team="Someone Else")
    logs = write_log("g1", [frame(0, "analyzed_team"), frame(4, "other_team")])
    write_log("g2", [frame(0, "analyzed_team")])
    write_log("g3", [frame(0, "other_team")])
    cfg = {"matchup": {}, "games": [g1, g2, g3]}
    p = aggregate.team_profile(cfg, "Us FC", logs)
    assert len(p["games"]) == 2
    assert p["possession"]["analyzed_team"] == 2 and p["possession"]["other_team"] == 1
    assert round(p["possession_pct"]) == 67


def test_profile_averages_positions_across_games(write_log):
    pos = [{"pos": "ST", "xy": [80, 50]}]
    logs = write_log("g1", [frame(t, positions=pos) for t in (0, 4)])
    write_log("g2", [frame(0, positions=[{"pos": "ST", "xy": [90, 50]}])])
    cfg = {"matchup": {}, "games": [make_game("g1"), make_game("g2")]}
    p = aggregate.team_profile(cfg, "Us FC", logs)
    (x, y, label, n), = p["positions_in"]
    assert label == "ST" and n == 3 and round(x, 1) == 83.3


def test_turnovers_are_the_teams_own(write_log):
    logs = write_log("g1", [
        frame(0, "other_team", zone=(2, 1), events=[{"type": "turnover", "team": "analyzed_team"}]),
        frame(4, "analyzed_team", zone=(5, 1), events=[{"type": "turnover", "team": "other_team"}]),
    ])
    p = aggregate.team_profile({"matchup": {}, "games": [make_game("g1")]}, "Us FC", logs)
    assert len(p["turnovers"]) == 1 and p["turnovers"][0]["zone"] == [2, 1]


def test_empty_log_gives_empty_profile(write_log):
    logs = write_log("g1", [])
    p = aggregate.team_profile({"matchup": {}, "games": [make_game("g1")]}, "Us FC", logs)
    assert p["possession_pct"] is None and p["positions_in"] == []


def test_share_ignores_none():
    from collections import Counter
    assert aggregate.share(Counter({"high": 1, "low": 1, None: 5}), "high") == 50.0


def test_config_time_round_trip():
    assert config.parse_time("1:02:03") == 3723
    assert config.format_time(3723) == "62:03"
