"""The analysis step: screen -> team-relative coordinates, and event teams."""
import pytest

from src import analyzer
from tests.conftest import make_game


# ---------- coordinates ----------

def test_zone_unchanged_when_attacking_right():
    assert analyzer.to_relative_zone(5, 1, "right") == [5, 1]


def test_zone_flipped_when_attacking_left():
    # Attacking left: screen column 2 is near the goal they attack (zone 5),
    # and the top of the screen is their right touchline (row 4).
    assert analyzer.to_relative_zone(2, 1, "left") == [5, 4]


def test_xy_flipped_when_attacking_left():
    assert analyzer.to_relative_xy(10, 30, "left") == [90, 70]


# ---------- which team did an event ----------

def test_turnover_without_team_is_refused():
    with pytest.raises(ValueError, match="needs a \"team\""):
        analyzer.normalize_event("turnover", "analyzed_team", "right")


def test_turnover_with_team_is_kept_even_if_other_team_has_ball():
    # The frame shows the team that WON it in possession; the log names the loser.
    ev = analyzer.normalize_event({"type": "turnover", "team": "analyzed_team"},
                                  "other_team", "right")
    assert ev["team"] == "analyzed_team"


def test_press_goes_to_team_without_the_ball():
    ev = analyzer.normalize_event("press", "other_team", "right")
    assert ev["team"] == "analyzed_team"


@pytest.mark.parametrize("kind", ["tackle", "interception", "clearance", "block", "foul"])
def test_defending_events_go_to_team_without_the_ball(kind):
    assert analyzer.normalize_event(kind, "analyzed_team", "right")["team"] == "other_team"


def test_attacking_event_goes_to_team_with_the_ball():
    assert analyzer.normalize_event("cross", "analyzed_team", "right")["team"] == "analyzed_team"


def test_unknown_possession_leaves_team_unknown():
    assert analyzer.normalize_event("press", "contested", "right")["team"] is None


def test_event_type_is_cleaned_up():
    assert analyzer.normalize_event({"type": " Cross ", "team": "other_team"},
                                    "analyzed_team", "right")["type"] == "cross"


# ---------- whole entries ----------

CELLS = {"01:00": {"video_seconds": 60, "half": 1, "game_minute": 1.0},
         "55:00": {"video_seconds": 3300, "half": 2, "game_minute": 50.0}}


def test_entry_flips_ball_in_second_half():
    game = make_game()          # attacks right in the 1st half, so left in the 2nd
    raw = {"timestamp": "55:00", "possession": "analyzed_team", "ball_screen": [1, 1]}
    entry = analyzer.normalize_entry(raw, game, 1, 1, CELLS)
    assert entry["ball_zone"] == [6, 4]


def test_entry_with_unknown_timestamp_is_refused():
    with pytest.raises(ValueError, match="not a frame"):
        analyzer.normalize_entry({"timestamp": "02:00"}, make_game(), 1, 1, CELLS)


def test_entry_turnover_error_names_the_frame():
    raw = {"timestamp": "01:00", "possession": "other_team", "events": ["turnover"]}
    with pytest.raises(ValueError, match="01:00"):
        analyzer.normalize_entry(raw, make_game(), 1, 1, CELLS)


def test_entry_positions_are_relative_to_each_team():
    raw = {"timestamp": "01:00", "possession": "analyzed_team",
           "analyzed_team_positions": [{"pos": "lb", "xy_screen": [30, 10]}],
           "other_team_positions": [{"pos": "ST", "xy_screen": [30, 10]}]}
    entry = analyzer.normalize_entry(raw, make_game(), 1, 1, CELLS)
    # Analyzed team attacks right: no flip. Other team attacks left: flipped.
    assert entry["analyzed_team_positions"] == [{"pos": "LB", "xy": [30, 10]}]
    assert entry["other_team_positions"] == [{"pos": "ST", "xy": [70, 90]}]


def test_bad_position_is_refused():
    raw = {"timestamp": "01:00", "analyzed_team_positions": [{"pos": "CB", "xy_screen": [120, 5]}]}
    with pytest.raises(ValueError, match="0-100"):
        analyzer.normalize_entry(raw, make_game(), 1, 1, CELLS)


def test_confidence_is_clamped():
    entry = analyzer.normalize_entry({"timestamp": "01:00", "confidence": 3}, make_game(), 1, 1, CELLS)
    assert entry["confidence"] == 1.0
