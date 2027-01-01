"""Free automatic tracking: teams by color, pitch positions, labels, events, saving.

No video or model is needed: observations are built by hand, the way
tracking.observe would save them.
"""
import json

import numpy as np
import pytest

from src import aggregate, auto_analysis, claude_api, config, detector, extract, pitch, teams, tracking
from tests.conftest import make_game

RED, WHITE, BLACK = [190, 40, 45], [225, 225, 225], [30, 30, 35]


# ---------- team colors ----------

@pytest.mark.parametrize("text, name", [
    ("red shirts, white shorts", "red"),
    ("dark blue shirts, white shorts (black sleeves)", "dark blue"),
    ("light blue shirts, navy shorts", "light blue"),
    ("", None),
])
def test_shirt_color_name(text, name):
    assert teams.shirt_color_name(text) == name


def _shirts(rng, n_red=200, n_white=200, n_black=30):
    noise = lambda base, n: np.clip(np.array(base) + rng.normal(0, 8, (n, 3)), 0, 255).astype(int)
    return np.vstack([noise(RED, n_red), noise(WHITE, n_white), noise(BLACK, n_black)]).tolist()


def test_team_model_names_groups_by_kit_colors():
    rng = np.random.default_rng(1)
    model = teams.TeamModel(_shirts(rng), "white shirts, black shorts", "red shirts, red shorts")
    assert model.team_of(WHITE) == "analyzed_team"
    assert model.team_of(RED) == "other_team"
    assert model.team_of(BLACK) is None            # referee
    assert not model.kits_look_alike()


def test_team_model_swaps_when_kits_swap():
    rng = np.random.default_rng(2)
    model = teams.TeamModel(_shirts(rng), "red shirts", "white shirts")
    assert model.team_of(RED) == "analyzed_team"


def test_team_model_keeps_a_kit_in_shade_with_its_team():
    # Half the red team plays in shadow (darker red); they must still be red, not "odd".
    rng = np.random.default_rng(4)
    dark_red = [135, 35, 40]
    shirts = _shirts(rng) + np.clip(np.array(dark_red) + rng.normal(0, 6, (150, 3)),
                                    0, 255).astype(int).tolist()
    model = teams.TeamModel(shirts, "red shirts", "white shirts")
    assert model.team_of(dark_red) == "analyzed_team"
    assert model.team_of(BLACK) is None


def test_white_shirt_in_shadow_is_brightened_by_the_grass_beside_it():
    frame = np.zeros((200, 200, 3), np.uint8)
    frame[:] = (30, 50, 25)                        # grass in the shadow of a building
    frame[60:120, 90:110] = (75, 75, 75)           # a white shirt there looks gray
    lit_grass = [60, 100, 50]
    assert min(teams.shirt_rgb(frame, (90, 60, 20, 60), lit_grass)) >= 145
    assert max(teams.shirt_rgb(frame, (90, 60, 20, 60), [30, 50, 25])) == 75   # same light: unchanged


def test_kit_colors_pick_the_teams_even_when_shade_makes_an_extra_group():
    # White in sun, white in deep shade and maroon: shade white must not become the maroon team.
    rng = np.random.default_rng(7)
    noise = lambda base, n: np.clip(np.array(base) + rng.normal(0, 6, (n, 3)), 0, 255).astype(int).tolist()
    shirts = noise([225, 225, 225], 200) + noise([120, 122, 128], 120) + noise([110, 35, 50], 200)
    model = teams.TeamModel(shirts, "maroon shirts", "white shirts")
    assert model.team_of([110, 35, 50]) == "analyzed_team"
    assert model.team_of([120, 122, 128]) == "other_team"


def test_someone_alone_in_front_of_goal_is_the_keeper():
    player = lambda x, y=50: {"role": "player", "team": "other_team", "xy": (x, y)}
    alone = [player(4), player(20), player(30)]
    tracking._name_keeper(alone, "analyzed_team", lambda x: x)
    assert (alone[0]["role"], alone[0]["team"]) == ("goalkeeper", "analyzed_team")
    crowd = [player(4), player(6), player(30)]     # a corner: nobody stands alone
    tracking._name_keeper(crowd, "analyzed_team", lambda x: x)
    assert all(p["role"] == "player" for p in crowd)


def test_label_frame_allows_only_a_few_odd_shirts():
    rng = np.random.default_rng(5)
    model = teams.TeamModel(_shirts(rng), "red shirts", "white shirts")
    frame = [RED] * 8 + [WHITE] * 8 + [BLACK] * 6        # 6 "odd": too many for one frame
    labels = model.label_frame(frame)
    assert labels.count("odd") == teams.MAX_ODD_PER_FRAME
    assert labels[:8] == ["analyzed_team"] * 8 and labels[8:16] == ["other_team"] * 8


def test_people_calls_odd_shirts_keepers_near_a_goal_else_referees():
    rng = np.random.default_rng(6)
    model = type("M", (), {})()
    model.teams = teams.TeamModel(_shirts(rng), "red shirts", "white shirts")
    obs = {"persons": [[100, 400, 20, 50, 0.9, BLACK], [800, 400, 20, 50, 0.9, BLACK],
                       [1500, 400, 20, 50, 0.9, BLACK], [500, 400, 20, 50, 0.9, RED]]}
    spot = lambda x, y: (x / 16, 50.0)                  # 1600 px wide = 0-100
    out = tracking.people(obs, model, spot, None, analyzed_attacks="right")
    assert [(p["role"], p["team"]) for p in out] == [
        ("goalkeeper", "analyzed_team"), ("referee", None),
        ("goalkeeper", "other_team"), ("player", "analyzed_team")]


def test_clean_observations_drops_bench_and_borrows_a_hidden_line():
    player = [700, 500, 20, 60, 0.9, RED]               # feet at 560, on the pitch
    coach = [300, 760, 20, 60, 0.9, BLACK]              # feet at 820, below the near line
    board = [900, 150, 20, 45, 0.9, WHITE]              # feet at 195, on the ad boards
    seen = {"seconds": 0.0, "touchline": [0.0, 200.0], "far_line": None,
            "near_line": [0.0, 780.0], "persons": [player, coach, board]}
    hidden = dict(seen, seconds=8.0, near_line=None, bottom_grass=0.1)   # hidden by a roof
    far_away = dict(seen, seconds=60.0, near_line=None, bottom_grass=0.1)
    off_screen = dict(seen, seconds=4.0, near_line=None, bottom_grass=1.0)
    out = tracking.clean_observations([seen, hidden, far_away, off_screen])
    assert out[0]["persons"] == [player]
    assert out[1]["persons"] == [player]                # borrowed from 8 s earlier
    assert out[2]["persons"] == [player, coach]         # too far in time to borrow
    assert out[3]["persons"] == [player, coach]         # line is below the picture: no guess
    assert seen["persons"] == [player, coach, board]    # saved measurements untouched


# ---------- pitch positions ----------

def test_camera_aim_follows_lean():
    assert pitch.camera_aim(0) == pytest.approx(52.5)
    assert pitch.camera_aim(40) < 52.5          # "/" lean: looking toward the left goal
    assert pitch.camera_aim(-40) > 52.5
    assert pitch.camera_aim(None) is None


def test_calibrate_keeps_default_for_short_films():
    assert pitch.calibrate([30.0] * 10) == pitch.DEFAULT_METERS_PER_DEGREE


def test_screen_middle_is_camera_aim():
    fit = (0.0, 20.0)                            # 20 pixels per meter everywhere
    x, _ = pitch.to_pitch(800, 500, 1600, (0.0, 200.0), fit, aim_x=52.5)
    assert x == pytest.approx(50.0)
    right, _ = pitch.to_pitch(800 + 20 * 21, 500, 1600, (0.0, 200.0), fit, aim_x=52.5)
    assert right == pytest.approx(70.0)          # 21 m right of the middle = 20% of 105 m


def test_aim_from_halfway_line():
    fit = (0.0, 10.0)
    # Halfway line exactly in the middle of the screen: camera looks at midfield.
    assert pitch.aim_from_halfway((800, 100, 800, 900), fit, 1600, 900) == pytest.approx(52.5)
    # Halfway line 100 px (10 m) right of the middle: camera looks 10 m left of it.
    assert pitch.aim_from_halfway((900, 100, 900, 900), fit, 1600, 900) == pytest.approx(42.5)


def test_zone_of():
    assert tracking.zone_of(0, 0) == [1, 1]
    assert tracking.zone_of(99.9, 99.9) == [6, 4]
    assert tracking.zone_of(50, 50) == [4, 3]


# ---------- shapes and labels ----------

def _four_three_three(attacks="right"):
    spots = [(20, 15), (18, 38), (18, 62), (20, 85),       # back four
             (40, 30), (38, 50), (40, 70),                 # midfield three
             (60, 15), (65, 50), (60, 85)]                 # front three
    if attacks == "left":
        spots = [(100 - x, 100 - y) for x, y in spots]
    return spots


def test_label_positions_reads_a_433():
    out = tracking.label_positions(_four_three_three(), "right")
    assert out["shape"] == "4-3-3"
    labels = {p["pos"]: p["xy_screen"] for p in out["positions"]}
    assert labels["LB"] == [20, 15]      # top of the screen is the left when attacking right
    assert labels["ST"] == [65, 50]


def test_label_positions_when_attacking_left():
    out = tracking.label_positions(_four_three_three("left"), "left")
    labels = {p["pos"]: p["xy_screen"] for p in out["positions"]}
    assert out["shape"] == "4-3-3"
    assert labels["LB"] == [80, 85]      # attacking left, their left is the screen's bottom


def test_label_positions_always_gives_a_formation_teams_play():
    # One defender far behind the rest: still a back line of at least three.
    spots = [(5, 50), (25, 20), (26, 50), (27, 80), (40, 20), (41, 40), (42, 60), (43, 80),
             (60, 40), (61, 60)]
    assert tracking.label_positions(spots, "right")["shape"] == "4-4-2"


def test_label_positions_leaves_out_the_keeper_and_double_boxes():
    twice = _four_three_three() + [(40.5, 31)]
    assert tracking.label_positions(twice, "right")["shape"] == "4-3-3"
    with_keeper = _four_three_three() + [(4, 50)]
    assert tracking.label_positions(with_keeper, "right")["shape"] == "4-3-3"


def test_label_positions_needs_enough_players():
    assert tracking.label_positions(_four_three_three()[:5], "right") is None


def test_match_up_finds_the_cheapest_pairs():
    cost = np.array([[4, 1, 3], [2, 0, 5], [3, 2, 2]], float)
    assert list(tracking.match_up(cost)) == [1, 0, 2]
    assert list(tracking.match_up(cost[:2])) == [1, 0]


def _shape_entries(n, possession, rng, attacks="right"):
    out = []
    for _ in range(n):
        spots = np.array(_four_three_three(attacks)) + rng.normal(0, 4, (10, 2))
        labelled = tracking.label_positions([tuple(s) for s in spots], attacks)
        out.append({"possession": possession, "_attacks": attacks,
                    "analyzed_team_positions": labelled["positions"],
                    "analyzed_team_shape": labelled["shape"]})
    return out


def test_steady_shapes_gives_one_formation_for_the_film():
    rng = np.random.default_rng(3)
    entries = _shape_entries(25, "analyzed_team", rng) + _shape_entries(3, "other_team", rng, "left")
    tracking.steady_shapes(entries)
    assert {e["analyzed_team_shape"] for e in entries[:25]} == {"4-3-3"}
    assert entries[-1]["analyzed_team_shape"] is None          # 3 moments without the ball: too few
    names = {p["pos"] for e in entries for p in e["analyzed_team_positions"]}
    assert names == {"LB", "LCB", "RCB", "RB", "LCM", "CM", "RCM", "LW", "ST", "RW"}


@pytest.mark.parametrize("name", tracking.FORMATIONS)
def test_name_shape_knows_its_formations_at_any_size(name):
    rng = np.random.default_rng(1)
    spots = [(30 + x * 0.6 + rng.normal(0, 1), 20 + y * 0.6 + rng.normal(0, 1))
             for x, y, _ in tracking.FORMATIONS[name]]
    labels, shape = tracking.name_shape(spots)
    assert shape == name and labels == [job for *_, job in tracking.FORMATIONS[name]]


def test_name_shape_admits_when_it_looks_like_nothing():
    ring = [(50 + 20 * np.cos(a), 50 + 20 * np.sin(a)) for a in np.linspace(0, 2 * np.pi, 10, False)]
    assert tracking.name_shape(ring)[1] is None


def test_steady_shapes_says_nothing_from_a_few_moments():
    entries = _shape_entries(5, "analyzed_team", np.random.default_rng(3))
    tracking.steady_shapes(entries)
    assert all(not e["analyzed_team_positions"] and e["analyzed_team_shape"] is None for e in entries)


def test_block_of():
    assert tracking.block_of(_four_three_three(), "right") == "low"
    pushed = [(x + 30, y) for x, y in _four_three_three()]
    assert tracking.block_of(pushed, "right") == "high"


# ---------- events ----------

def _entry(t, possession, ball=(50, 50), players=()):
    return {"timestamp": config.format_time(t), "_seconds": t, "possession": possession,
            "events": [], "ball_xy_screen": list(ball), "_ball_found": True,
            "_players": list(players), "_attacks": "right"}


def test_turnover_needs_both_teams_to_really_have_the_ball():
    def run(owners, step=6):
        entries = [_entry(4 * i, {"a": "analyzed_team", "o": "other_team"}[who], (30 + step * i, 50))
                   for i, who in enumerate(owners)]
        tracking.add_events(entries)
        assert "_players" not in entries[0]
        return [(e["timestamp"], ev["team"]) for e in entries for ev in e["events"]]
    assert run("aaoo") == [("00:08", "analyzed_team")]
    assert run("aaoa") == [] and run("aoo") == []       # one look isn't having the ball
    assert run("aaoo", step=0) == []                    # a dead ball


def test_press_is_three_defenders_near_the_ball_in_their_attacking_half():
    near = [{"team": "analyzed_team", "xy": [62 + i, 50]} for i in range(3)]
    entries = [_entry(0, "other_team", ball=(60, 50), players=near)]
    tracking.add_events(entries)
    assert entries[0]["events"] == [{"type": "press", "team": "analyzed_team"}]
    own_half = [_entry(0, "other_team", ball=(20, 50),
                       players=[{"team": "analyzed_team", "xy": [22 + i, 50]} for i in range(3)])]
    tracking.add_events(own_half)
    assert own_half[0]["events"] == []


# ---------- whole run, from saved measurements to stats ----------

def _observation(t, rng):
    """A wide frame: 8 red and 8 white players spread over the screen, a ball."""
    persons = []
    for i in range(16):
        x, y = 100 + 90 * i, 300 + 30 * (i % 8)
        color = RED if i % 2 else WHITE
        jitter = rng.normal(0, 6, 3)
        persons.append([x, y, 20, 60, 0.9, [int(v) for v in np.clip(np.array(color) + jitter, 0, 255)]])
    ball_x = 100 + 90 * (int(t) % 16)
    return {"seconds": float(t), "w": 1600, "h": 900, "grass": 0.6, "lean": 0.0,
            "touchline": [0.0, 200.0], "halfway": None, "persons": persons,
            "balls": [[ball_x, 355 + 30 * (int(t) % 8) - 2, 6, 6, 0.8]]}


def test_build_log_saves_a_log_that_aggregate_reads(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "FRAMES_DIR", tmp_path / "frames")
    from src import analyzer
    monkeypatch.setattr(analyzer.config, "LOGS_DIR", tmp_path / "logs")
    rng = np.random.default_rng(3)
    game = make_game("auto1", kit_colors={"analyzed_team": "red shirts",
                                          "other_team": "white shirts"})
    obs = [_observation(t, rng) for t in range(0, 400, 8)]
    summary = auto_analysis.build_log(game, obs)
    assert summary["frames"] == len(obs)
    assert summary["wide_frames"] == len(obs)
    log = json.loads((tmp_path / "logs" / "auto1.json").read_text())
    assert all(e["source"] == "pass1" for e in log)
    assert all(e["ball_zone"] for e in log)
    stats = aggregate.game_stats(game, tmp_path / "logs")
    assert stats["frames_wide"] == len(obs)
    assert sum(stats["heat_all"].ravel()) == len(obs)
    manifest = json.loads((tmp_path / "frames" / "auto1" / "pass1" / "manifest.json").read_text())
    assert manifest["mode"] == "fast"


# ---------- optional Claude close look (no network: parsing and pricing only) ----------

def test_parse_entries_tolerates_code_fences():
    text = 'Here:\n```json\n{"entries": [{"timestamp": "01:02", "view": "wide"}]}\n```'
    assert claude_api.parse_entries(text) == [{"timestamp": "01:02", "view": "wide"}]
    assert claude_api.parse_entries("no json") == []


def test_clean_entries_drops_bad_cells_and_fields():
    entries = [{"timestamp": "01:02", "ball_screen": [9, 1], "events": [
                   {"type": "turnover"}, {"type": "shot", "team": "analyzed_team"}]},
               {"timestamp": "09:99"}]
    out = claude_api.clean_entries(entries, {"01:02"})
    assert len(out) == 1
    assert "ball_screen" not in out[0]                         # off the 6 x 4 grid
    assert out[0]["events"] == [{"type": "shot", "team": "analyzed_team"}]


def test_estimate_cost_is_small_per_moment():
    assert 0.01 < claude_api.estimate_cost(1, 1) < 0.2


def test_api_analyzer_needs_a_key():
    with pytest.raises(claude_api.ApiKeyProblem):
        claude_api.ApiAnalyzer("  ")


def test_limit_windows_keeps_goals_and_coach_times_first():
    windows = [{"start": i * 100, "end": i * 100 + 20, "why": ["sound"]} for i in range(10)]
    windows[7]["why"] = ["goal"]
    kept = extract.limit_windows(windows, 3)
    assert len(kept) == 3
    assert any(w["why"] == ["goal"] for w in kept)


# ---------- detector box merging ----------

def test_merge_boxes_keeps_best_of_overlapping():
    boxes = [(10, 10, 20, 40, 0.9), (12, 11, 20, 40, 0.6), (100, 10, 20, 40, 0.5)]
    assert detector.merge_boxes(boxes) == [(10.0, 10.0, 20.0, 40.0, 0.9),
                                           (100.0, 10.0, 20.0, 40.0, 0.5)]


# ---------- one-click Analyze: Claude's part reuses answers and keeps to the price ----------

def _fake_pass2(tmp_path, monkeypatch, windows):
    """Patch the picture making so prepare_close_looks runs without video."""
    from src import analyzer
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "FRAMES_DIR", tmp_path / "frames")
    built = []

    def fake_run_pass2(game, fast_sources=None, windows=None, **_):
        built.append(windows)
        folder = tmp_path / "frames" / game["id"] / "pass2"
        folder.mkdir(parents=True, exist_ok=True)
        batches = [{"batch": i, "window": ["00:10", "00:30"], "why": w["why"],
                    "grids": [{"grid": "x.jpg", "cells": []}]}
                   for i, w in enumerate(windows, start=1)]
        (folder / "manifest.json").write_text(json.dumps(
            {"batches": batches, "windows": windows}))
    monkeypatch.setattr(extract, "run_pass2", fake_run_pass2)
    monkeypatch.setattr(extract, "pass2_windows", lambda *a, **k: windows["now"])
    return built, analyzer


def test_close_looks_reuse_answers_until_the_moments_change(tmp_path, monkeypatch):
    windows = {"now": [{"start": 10.0, "end": 30.0, "why": ["goal"]}]}
    built, analyzer = _fake_pass2(tmp_path, monkeypatch, windows)
    game = make_game("auto2")
    auto_analysis.prepare_close_looks(game)
    analyzer.save_entries("auto2", 2, 1, [], 1)          # Claude finished moment 1
    auto_analysis.prepare_close_looks(game)              # same moments: kept
    assert len(built) == 1
    assert analyzer.load_progress("auto2")["pass2"]["done_batches"] == [1]
    windows["now"] = [{"start": 50.0, "end": 70.0, "why": ["coach"]}]
    found = auto_analysis.prepare_close_looks(game)      # new moments: start over
    assert len(built) == 2 and found["moments"] == 1
    assert "pass2" not in analyzer.load_progress("auto2")


def test_send_close_looks_stops_at_the_price_shown(tmp_path, monkeypatch):
    many = [{"start": float(i * 40), "end": float(i * 40 + 20), "why": ["sound"]}
            for i in range(auto_analysis.MAX_CLOSE_LOOKS)]
    built, analyzer = _fake_pass2(tmp_path, monkeypatch, {"now": many})
    game = make_game("auto3")
    auto_analysis.prepare_close_looks(game)
    manifest_path = tmp_path / "frames" / "auto3" / "pass2" / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    for b in manifest["batches"]:                        # every moment needs 4 pictures
        b["grids"] = b["grids"] * 4
    manifest_path.write_text(json.dumps(manifest))
    sent = []
    monkeypatch.setattr(claude_api, "ApiAnalyzer", lambda key: type(
        "A", (), {"spent": lambda self: 0.0})())
    monkeypatch.setattr(analyzer, "save_batch", lambda g, p, b, api: sent.append(b))
    result = auto_analysis.send_close_looks(game, "sk-test", lambda s, t: None)
    cost = claude_api.estimate_cost(4 * len(sent), len(sent))
    assert 0 < len(sent) < auto_analysis.MAX_CLOSE_LOOKS
    assert cost <= auto_analysis.max_close_look_cost()
    assert result["sent"] == len(sent)


def test_claude_can_watch_the_whole_game_or_just_near_the_goals(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(extract, "video_duration", lambda path: 6000)
    monkeypatch.setattr(extract, "pass2_windows", lambda *a, **k: [
        {"start": 100.0, "end": 117.0, "why": ["goal"]}])
    monkeypatch.setattr(auto_analysis.moments, "near_goal", lambda log: [
        {"start": 110, "end": 130}, {"start": 300, "end": 380}])
    game = make_game("auto4")
    whole = auto_analysis.look_windows(game, "all")
    for (start, length) in extract.pass1_segments(game, 6000):      # no gaps, no overlaps
        mine = [w for w in whole if start <= w["start"] < start + length]
        assert mine[0]["start"] == start and abs(mine[-1]["end"] - (start + length)) < 0.2
        assert all(abs(a["end"] - b["start"]) < 0.01 for a, b in zip(mine, mine[1:]))
        assert all(w["end"] - w["start"] <= auto_analysis.LOOK_SECONDS + 0.2 for w in mine)
    near = auto_analysis.look_windows(game, "near")
    assert near[0] == {"start": 100.0, "end": 130.0, "why": ["goal", "near_goal"]}
    assert len(near) == 4                                           # 80 seconds is three looks
    costs = [auto_analysis.max_close_look_cost(w) for w in ("key", "near", "all")]
    assert costs == sorted(costs)


def test_real_spending_also_counts_toward_the_price_limit(tmp_path, monkeypatch):
    many = [{"start": float(i * 40), "end": float(i * 40 + 20), "why": ["sound"]} for i in range(10)]
    _, analyzer = _fake_pass2(tmp_path, monkeypatch, {"now": many})
    game = make_game("auto5")
    auto_analysis.prepare_close_looks(game)
    sent = []
    monkeypatch.setattr(claude_api, "ApiAnalyzer", lambda key: type(
        "A", (), {"spent": lambda self: 1.0 * len(sent)})())       # far dearer than estimated
    monkeypatch.setattr(analyzer, "save_batch", lambda g, p, b, api: sent.append(b))
    result = auto_analysis.send_close_looks(game, "sk-test", lambda s, t: None)
    assert len(sent) == 4 and result["reached"] == 4                # $3.44 is the limit
