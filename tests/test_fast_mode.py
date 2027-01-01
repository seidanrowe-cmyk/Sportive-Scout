"""Fast full-game mode: bigger grids, sound-based key moments, Pass 2 windows."""
import numpy as np
from PIL import Image

from src import config, extract, moment_finder
from tests.conftest import make_game


# ---------- grids ----------

def test_cell_names_for_3x3_grid():
    names = extract.cell_names(3)
    assert len(names) == 9
    assert names[0] == "top-left" and names[4] == "center" and names[8] == "bottom-right"


def test_regular_cell_names_unchanged():
    assert extract.cell_names(2) == ["top-left", "top-right", "bottom-left", "bottom-right"]


def test_fast_grid_holds_nine_frames(tmp_path):
    frames = []
    for i in range(9):
        path = tmp_path / f"f{i}.jpg"
        Image.new("RGB", (528, 297), (40, 140, 60)).save(path)
        frames.append({"path": path, "seconds": i * 8.0})
    out = tmp_path / "grid.jpg"
    extract.build_grid(frames, make_game(), out, cols=3)
    assert Image.open(out).size == (528 * 3, 297 * 3)


def test_fast_pass2_window_is_one_grid():
    s = extract.MODES["fast"]
    frames = (s["pass2_before"] + s["pass2_after"]) // s["pass2_interval"] + 1
    assert frames == s["grid_cols"] ** 2


# ---------- finding loud moments ----------

def test_spike_found_where_sound_jumps():
    rng = np.random.default_rng(0)
    loud = 100 + rng.normal(0, 5, 600)
    loud[200:203] += 200            # crowd roar
    loud[450] += 150                # smaller roar
    peaks = moment_finder.pick_peaks(moment_finder.spike_scores(loud), max_count=5)
    seconds = [s for s, _ in peaks]
    assert 200 <= seconds[0] <= 202
    assert 450 in seconds


def test_peaks_are_spread_out():
    scores = np.zeros(200)
    scores[[50, 55, 60, 150]] = [5, 6, 4, 3]
    seconds = [s for s, _ in moment_finder.pick_peaks(scores, max_count=10, min_gap=30)]
    assert seconds == [55, 150]      # 50 and 60 are too close to 55


def test_quiet_game_finds_nothing():
    loud = np.full(300, 100.0)
    assert moment_finder.pick_peaks(moment_finder.spike_scores(loud), max_count=5) == []


## ---------- muted sound ----------

def test_no_sound_track_is_a_problem():
    assert "no sound" in moment_finder.sound_problem(np.zeros(0))


def test_muted_sound_is_a_problem():
    assert "muted" in moment_finder.sound_problem(np.full(600, 3.0))


def test_normal_sound_is_fine():
    assert moment_finder.sound_problem(np.full(600, 900.0)) is None


# ---------- replays (no sound needed) ----------

def test_long_cutaway_run_marks_the_play_before_it():
    # live every 8s, then 24s of close-ups/replays starting at 48s
    timeline = [(t, False) for t in range(0, 48, 8)]
    timeline += [(t, True) for t in (48, 56, 64)] + [(72, False), (80, False)]
    found = moment_finder.replay_moments(timeline, 8, play_seconds=5400)
    assert found == [{"seconds": 40, "replay_seconds": 24}]


def test_short_cutaway_is_not_a_replay():
    timeline = [(0, False), (8, True), (16, False)]      # one 8s close-up
    assert moment_finder.replay_moments(timeline, 8, play_seconds=5400) == []


# ---------- coach's focus areas and own times ----------

def logged(t, *types):
    return {"source": "pass1", "video_seconds": t, "events": [{"type": x} for x in types]}


def test_default_focus_is_shots_only():
    log = [logged(100, "shot"), logged(200, "turnover"), logged(300, "press")]
    found = moment_finder.logged_moments(make_game(), log)
    assert [m["seconds"] for m in found] == [100]


def test_focus_on_turnovers_and_pressing():
    log = [logged(100, "shot"), logged(200, "turnover"), logged(300, "press")]
    game = make_game(focus=["turnovers", "pressing"])
    found = moment_finder.logged_moments(game, log)
    assert [(m["seconds"], m["event"]) for m in found] == [(200, "turnover"), (300, "press")]


def test_coach_times_always_used(tmp_path, monkeypatch):
    monkeypatch.setattr(moment_finder.config, "LOGS_DIR", tmp_path)
    game = make_game(must_see=["12:30", "55:10"])
    found = moment_finder.all_moments(game, fast=False)
    assert found == [{"seconds": 750.0, "why": "coach"}, {"seconds": 3310.0, "why": "coach"}]


def test_sound_off_in_games_yaml_is_respected(tmp_path, monkeypatch):
    monkeypatch.setattr(moment_finder.config, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(moment_finder.config, "FRAMES_DIR", tmp_path)
    monkeypatch.setattr(moment_finder, "sound_moments",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    assert moment_finder.all_moments(make_game(use_sound=False), fast=True) == []


def test_muted_film_leaves_a_note(tmp_path, monkeypatch):
    monkeypatch.setattr(moment_finder.config, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(moment_finder.config, "FRAMES_DIR", tmp_path)
    monkeypatch.setattr(moment_finder, "sound_moments", lambda *a, **k: ([], "the sound is muted"))
    notes = []
    moment_finder.all_moments(make_game(), fast=True, notes=notes)
    assert "muted" in notes[0]


def test_regular_mode_ignores_sound(tmp_path, monkeypatch):
    monkeypatch.setattr(moment_finder.config, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(moment_finder, "sound_moments",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    assert extract.key_moments(make_game(), "regular") == []


# ---------- Pass 2 windows ----------

def test_windows_merge_and_keep_every_reason():
    s = extract.MODES["fast"]
    moments = [{"seconds": 600.0, "why": "sound"}, {"seconds": 610.0, "why": "shot"},
               {"seconds": 1200.0, "why": "coach"}]
    windows = extract.key_moments(make_game(), "fast", moments=moments)
    assert windows == [
        {"start": 600 - s["pass2_before"], "end": 610 + s["pass2_after"],
         "why": ["shot", "sound"]},
        {"start": 1200 - s["pass2_before"], "end": 1200 + s["pass2_after"], "why": ["coach"]},
    ]


def test_old_standard_manifest_reads_as_regular(tmp_path, monkeypatch):
    monkeypatch.setattr(extract.config, "FRAMES_DIR", tmp_path)
    (tmp_path / "g1" / "pass1").mkdir(parents=True)
    (tmp_path / "g1" / "pass1" / "manifest.json").write_text('{"mode": "standard"}')
    assert extract.pass1_mode(make_game()) == "regular"


# ---------- the final whistle ----------

def test_film_after_the_final_whistle_is_left_out():
    game = make_game(game_end="95:00")
    assert extract.pass1_segments(game, 115 * 60) == [(0, 45 * 60), (50 * 60, 45 * 60)]
    assert config.half_for(game, 94 * 60) == 2
    assert config.half_for(game, 96 * 60) == 0
    assert extract.pass1_segments(make_game(), 115 * 60)[1] == (50 * 60, 65 * 60)    # no whistle given
