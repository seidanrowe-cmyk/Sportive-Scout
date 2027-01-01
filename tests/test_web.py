"""The website: pages load, forms save, and other sites or computers are kept out."""
import pytest

from src import auto_analysis, config, games_store, jobs
from src.web import create_app, forms, server


@pytest.fixture
def site(tmp_path, monkeypatch):
    """The app with its own empty folders, and an "analysis" that does nothing."""
    monkeypatch.setattr(config, "GAMES_FILE", tmp_path / "games.yaml")
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "FRAMES_DIR", tmp_path / "frames")
    monkeypatch.setattr(config, "LOCAL_SETTINGS_FILE", tmp_path / "local.yaml")
    monkeypatch.setattr(server, "check_film", lambda app, path: (None, 120.0))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("CODESPACES", raising=False)
    started = []
    app = create_app(jobs.Jobs(lambda game_id, progress, **options: started.append(options)))
    client = app.test_client()
    client.started, client.folder = started, tmp_path
    return client


def fill(**changes):
    values = {"file": "game.mp4", "mine": "yes", "team": "Lions", "other": "Tigers",
              "team_shirt": "white", "other_shirt": "black", "direction": "right",
              "goal_time": "1:10", "goal_team": "other_team", "goal_position": "ST", "goal_how": "wide"}
    return dict(values, **changes)


@pytest.mark.parametrize("page", ["/", "/about", "/films", "/films/new", "/settings", "/sample",
                                  "/sample/us", "/sample/them", "/sample/plan", "/sample/game"])
def test_pages_load_with_no_films(site, page):
    assert site.get(page).status_code == 200


def test_report_without_films_goes_to_the_films_page(site):
    assert site.get("/report").location == "/films"


def test_adding_a_film_saves_it_and_starts_watching(site):
    answer = site.post("/films/new", data=fill())
    assert answer.location == "/films/lions_vs_tigers"
    game = games_store._read(config.GAMES_FILE)["games"][0]
    assert game["kit_colors"]["analyzed_team"] == "white shirts"
    assert game["goal_times"] == [{"time": "1:10", "team": "other_team", "position": "ST", "how": "wide"}]
    assert site.get(answer.location).status_code == 200
    assert site.get("/films").status_code == 200
    for page in ("", "/game", "/us", "/them", "/plan"):
        assert site.get("/report" + page).status_code == 200


def test_mistakes_keep_what_was_typed_and_say_what_to_do(site):
    answer = site.post("/films/new", data=fill(other_shirt="white", kickoff_time="9:00"))
    assert answer.status_code == 422
    assert "wear the same color" in answer.text and "only" in answer.text
    assert 'value="Tigers"' in answer.text
    assert not config.GAMES_FILE.exists()


def test_swapping_teams_trades_the_shirts(site):
    site.post("/films/new", data=fill())
    while site.application.jobs.active("lions_vs_tigers"):
        pass
    site.post("/films/lions_vs_tigers/swap")
    kits = games_store._read(config.GAMES_FILE)["games"][0]["kit_colors"]
    assert kits == {"analyzed_team": "black shirts", "other_team": "white shirts"}


def test_the_api_is_only_used_with_a_key_and_a_tick(site):
    assert server._run_options({"claude": "on"})["claude_key"] is None
    site.post("/settings", data={"key": "sk-test"})
    assert server._run_options({})["claude_key"] is None
    assert server._run_options({"claude": "on"})["claude_key"] == "sk-test"
    assert "sk-test" not in site.get("/settings").text


def test_other_websites_and_computers_are_refused(site):
    assert site.get("/films", base_url="http://evil.example").status_code == 403
    assert site.post("/films/new", data=fill(), headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert site.post("/films/new", data=fill(), headers={"Origin": "http://evil.example"}).status_code == 403
    assert not config.GAMES_FILE.exists()


def test_only_videos_can_be_opened_by_path(site):
    secret = site.folder / "secret.txt"
    secret.write_text("private")
    for page in ("still", "check"):
        answer = site.get(f"/api/{page}?path={secret}")
        assert answer.status_code in (404, 422) and "private" not in answer.text


def test_film_is_sent_in_pieces(site):
    film = site.folder / "game.mp4"
    film.write_bytes(bytes(range(256)) * 4)
    site.post("/films/new", data=fill(file=str(film)))
    url = "/films/lions_vs_tigers/video"
    part = site.get(url, headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.data == bytes(range(10, 20))
    assert part.headers["Content-Range"] == "bytes 10-19/1024"
    assert site.get(url, headers={"Range": "bytes=5000-"}).status_code == 416


def test_edit_form_shows_the_saved_game_again():
    values = forms.read(_Form(fill(kickoff_time="0:10")))
    assert forms.from_game(forms.to_fields(values)) == dict(values, playoff=False, opponent_strength="similar")


class _Form(dict):
    def getlist(self, key):
        return [self[key]] if key in self else []


def test_marking_a_moment_puts_it_in_the_report_data(site):
    site.post("/films/new", data=fill())
    url = "/films/lions_vs_tigers/moments"
    assert site.get(url).status_code == 200
    assert site.post(url, data={"do": "add", "time": "0:30", "team": "analyzed_team", "type": "corner",
                                "note": "<b>short</b>"}).status_code == 302
    page = site.get(url).text
    assert "&lt;b&gt;short&lt;/b&gt;" in page and "1:10" in page.replace("01:10", "1:10")
    assert site.post(url, data={"do": "add", "time": "later", "team": "analyzed_team",
                                "type": "shot"}).status_code == 422
    site.post(url, data={"do": "all_shots", "all_shots": "on"})
    game = games_store._read(config.GAMES_FILE)["games"][0]
    assert game["all_shots_marked"] is True and len(game["moments"]) == 1
    assert site.post(url, data={"do": "add"}, headers={"Origin": "https://evil.example"}).status_code == 403
