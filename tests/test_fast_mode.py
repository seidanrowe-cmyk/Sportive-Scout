"""Fast full-game mode: bigger grids, sound-based key moments, Pass 2 windows."""
import numpy as np
from PIL import Image

from src import extract, moment_finder
from tests.conftest import make_game


# ---------- grids ----------

def test_cell_names_for_3x3_grid():
    names = extract.cell_names(3)
    assert len(names) == 9
    assert names[0] == "top-left" and names[4] == "center" and names[8] == "bottom-right"


def test_standard_cell_names_unchanged():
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


# ---------- Pass 2 windows ----------

def test_fast_key_moments_include_sound_and_goals(tmp_path, monkeypatch):
    monkeypatch.setattr(extract.config, "LOGS_DIR", tmp_path)   # no Pass 1 log
    game = make_game(goal_times=[{"time": "20:00", "team": "analyzed_team"}])
    windows = extract.key_moments(game, "fast", sound_moments=[{"seconds": 600.0}])
    s = extract.MODES["fast"]
    assert windows == [(600 - s["pass2_before"], 600 + s["pass2_after"]),
                       (1200 - s["pass2_before"], 1200 + s["pass2_after"])]


def test_standard_mode_ignores_sound(tmp_path, monkeypatch):
    monkeypatch.setattr(extract.config, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(moment_finder, "find_moments",
                        lambda game: (_ for _ in ()).throw(AssertionError("called")))
    assert extract.key_moments(make_game(), "standard") == []
