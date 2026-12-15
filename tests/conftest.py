"""Shared helpers for the tests: build tiny fake games and logs by hand.

Every test makes its own small log, so each one shows exactly which frames
lead to which number or finding.
"""
import json

import pytest

from src import config


def make_game(game_id="g1", team="Us FC", other="Them FC", goal_times=None, **extra):
    """A game entry as games.yaml would describe it (after config fills defaults)."""
    raw = {
        "id": game_id, "analyzed_team_name": team, "other_team_name": other,
        "attacking_direction": "right", "kickoff_time": "00:00",
        "first_half_end": "45:00", "second_half_start": "50:00",
        "goal_times": goal_times or [],
    }
    raw.update(extra)
    return config._prepare_game(raw)


def frame(t, possession="analyzed_team", zone=(3, 2), events=(), view="wide",
          source="pass1", batch=1, shape_in="4-3-3", shape_out="4-4-2",
          block="mid", positions=None, xy=None):
    """One stored log entry (already in team-relative coordinates)."""
    has_ball = possession == "analyzed_team"
    return {
        "timestamp": config.format_time(t), "video_seconds": t,
        "half": 1 if t < 45 * 60 else 2, "game_minute": t / 60,
        "source": source, "batch": batch, "view": view, "possession": possession,
        "ball_zone": list(zone) if zone else None, "ball_xy": xy,
        "analyzed_team_shape": shape_in if has_ball else shape_out,
        "analyzed_team_block": None if has_ball else block,
        "other_team_shape": "4-4-2", "other_team_block": "mid",
        "events": [dict(e) for e in events], "players": [],
        "analyzed_team_positions": positions or [],
        "other_team_positions": [], "confidence": 0.7, "note": "",
    }


@pytest.fixture
def write_log(tmp_path):
    """write_log(game_id, entries) -> the logs folder to pass to aggregate."""
    def _write(game_id, entries):
        (tmp_path / f"{game_id}.json").write_text(json.dumps(entries))
        return tmp_path
    return _write
