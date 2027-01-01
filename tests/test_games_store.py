"""Tests for adding a game from the app's "Add a game" form."""
import io

import yaml

from src import config, games_store


def form(**over):
    base = {"id": "lions_vs_eagles", "file": "lions.mp4", "team_analyzed": "us",
            "analyzed_team_name": "Lions", "other_team_name": "Eagles",
            "analyzed_kit": "red shirts, white shorts", "other_kit": "white shirts, white shorts",
            "attacking_direction": "left", "kickoff_time": "01:30"}
    base.update(over)
    return base


def test_make_game_id_is_file_safe_and_unique():
    assert games_store.make_game_id("St. Mary's", "Central HS") == "st_mary_s_vs_central_hs"
    assert games_store.make_game_id("A", "B", taken={"a_vs_b"}) == "a_vs_b_2"


def test_kit_description():
    assert games_store.kit_description("red", "black") == "red shirts, black shorts"
    assert games_store.kit_description("red", "black", " white sleeves ") == \
        "red shirts, black shorts (white sleeves)"


def test_add_game_replaces_examples_and_sets_matchup(tmp_path):
    games_file = tmp_path / "games.yaml"
    games_file.write_text("""
matchup: {our_team: "Team A", opponent: "Team B"}
games:
  - {id: team_a_game, file: team_a_game.mp4, analyzed_team_name: "Team A"}
  - {id: team_b_game, file: team_b_game.mp4, analyzed_team_name: "Team B"}
""")                                                     # like the examples the app ships with
    games_store.add_game(games_store.build_entry(form()), games_file)

    cfg = config.load_config(games_file)
    assert cfg["matchup"] == {"our_team": "Lions", "opponent": "Eagles"}
    assert [g["id"] for g in cfg["games"]] == ["lions_vs_eagles"]
    game = cfg["games"][0]
    assert game["kit_colors"]["analyzed_team"] == "red shirts, white shorts"
    assert game["attacking_direction"] == "left"
    assert game["kickoff_s"] == 90
    assert (tmp_path / "games.yaml.bak").exists()


def test_adding_opponent_keeps_our_team(tmp_path):
    games_file = tmp_path / "games.yaml"
    games_store.add_game(games_store.build_entry(form()), games_file)
    games_store.add_game(games_store.build_entry(form(
        id="hawks_vs_bears", team_analyzed="opponent", analyzed_team_name="Hawks",
        other_team_name="Bears")), games_file)
    data = yaml.safe_load(games_file.read_text())
    assert data["matchup"] == {"our_team": "Lions", "opponent": "Hawks"}
    assert len(data["games"]) == 2


def test_save_upload_never_overwrites(tmp_path):
    class Upload(io.BytesIO):
        name = "my game.mp4"
    first = games_store.save_upload(Upload(b"one"), tmp_path)
    second = games_store.save_upload(Upload(b"two"), tmp_path)
    assert first == "my_game.mp4" and second == "my_game_2.mp4"
    assert (tmp_path / first).read_bytes() == b"one"
    assert games_store.list_videos(tmp_path)[0] in {first, second}


def test_update_game_saves_close_look_choices(tmp_path):
    games_file = tmp_path / "games.yaml"
    games_store.add_game(games_store.build_entry(form()), games_file)
    assert games_store.update_game("lions_vs_eagles",
                                   {"focus": ["turnovers"], "must_see": ["12:30"]}, games_file)
    game = config.get_game(config.load_config(games_file), "lions_vs_eagles")
    assert game["focus"] == ["turnovers"] and game["must_see_s"] == [750.0]
    assert not games_store.update_game("nope", {}, games_file)


# ---------- film folder (videos read in place, e.g. from Google Drive) ----------

def test_video_path_plain_name_is_in_film_folder_and_full_path_is_kept(tmp_path):
    assert config.video_path({"file": "lions.mp4"}) == config.FILM_DIR / "lions.mp4"
    full = tmp_path / "My Drive" / "Game film" / "lions.mp4"
    assert config.video_path({"file": str(full)}) == full
    assert config.video_label({"file": "lions.mp4"}) == "film/lions.mp4"
    assert config.video_label({"file": str(full)}) == str(full)


def test_film_folder_is_remembered(tmp_path):
    settings = tmp_path / "local_settings.yaml"
    assert games_store.load_film_folder(settings) is None
    games_store.save_film_folder(tmp_path / "Game film", settings)
    assert games_store.load_film_folder(settings) == tmp_path / "Game film"


# ---------- fixing, deleting and choosing the matchup ----------

def two_games(tmp_path):
    games_file = tmp_path / "games.yaml"
    games_store.add_game(games_store.build_entry(form()), games_file)
    games_store.add_game(games_store.build_entry(form(
        id="hawks_vs_bears", team_analyzed="opponent", analyzed_team_name="Hawks",
        other_team_name="Bears")), games_file)
    return games_file


def test_renaming_a_team_renames_it_in_the_matchup(tmp_path):
    games_file = two_games(tmp_path)
    games_store.update_game("lions_vs_eagles", {"analyzed_team_name": "U-High"}, games_file)
    assert config.load_config(games_file)["matchup"]["our_team"] == "U-High"


def test_delete_game_removes_its_data_but_never_the_film(tmp_path):
    games_file = two_games(tmp_path)
    film = tmp_path / "lions.mp4"
    film.write_bytes(b"film")
    logs, frames = tmp_path / "logs", tmp_path / "frames"
    (frames / "lions_vs_eagles" / "tracking").mkdir(parents=True)
    logs.mkdir()
    (logs / "lions_vs_eagles.json").write_text("[]")
    assert games_store.delete_game("lions_vs_eagles", games_file, logs, frames)
    cfg = config.load_config(games_file)
    assert [g["id"] for g in cfg["games"]] == ["hawks_vs_bears"]
    assert cfg["matchup"]["our_team"] == ""            # no film of them left
    assert film.exists() and not (logs / "lions_vs_eagles.json").exists()
    assert not (frames / "lions_vs_eagles").exists()
    assert not games_store.delete_game("../etc", games_file, logs, frames)


def test_matchup_can_be_any_two_teams(tmp_path):
    games_file = two_games(tmp_path)
    games = config.load_config(games_file)["games"]
    assert games_store.team_names(games) == ["Lions", "Eagles", "Hawks", "Bears"]
    games_store.set_matchup("Bears", "Lions", games_file)
    assert config.load_config(games_file)["matchup"] == {"our_team": "Bears", "opponent": "Lions"}
