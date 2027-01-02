"""The coach's chat: free answers, Claude's lookups (with a stand-in, no cost), and the page."""
import time
from types import SimpleNamespace as NS

import pytest

from src import aggregate, config, sample_data
from src.ask import agent, builtin, drills
from src.ask.chat import Chats
from src.ask.facts import REF, Facts
from src.claude_api import ApiKeyProblem
from src.web import ask_view, create_app
from tests.conftest import frame, make_game

COUNTER = {"type": "counter", "time": "10:00", "team": "other_team", "shirt": "7", "note": "Down the line."}


def two_teams(write_log, **game):
    """Us FC against Them FC, one film watched by the free tracking."""
    frames = [dict(frame(t, possession="other_team" if t % 8 else "analyzed_team"),
                   source_detail="tracking") for t in range(0, 2400, 4)]
    cfg = {"games": [make_game(**game)]}
    folder = write_log("g1", frames)
    return [aggregate.team_profile(cfg, n, folder) for n in ("Us FC", "Them FC")]


@pytest.fixture
def facts(write_log):
    return Facts(*two_teams(write_log, moments=[COUNTER], goal_times=[
        {"time": "20:00", "team": "other_team", "position": "ST", "how": "counter", "note": "Tap-in."}]))


@pytest.fixture(scope="module")
def sample():
    sample_data.ensure()
    cfg = config.load_config(config.SAMPLE_GAMES_FILE)
    return Facts(*(aggregate.team_profile(cfg, cfg["matchup"][k], config.SAMPLE_LOGS_DIR)
                   for k in ("our_team", "opponent")))


# ---------- facts ----------

def test_both_teams_share_one_list_of_moments(facts):
    assert [(m["ref"], m["side_of"], m["kind"]) for m in facts.moments] == [
        ("1@10:00", "them", "counter"), ("1@20:00", "them", "goal")]
    assert facts.find(against="us", kind="shot")[0]["ref"] == "1@20:00"
    assert facts.find(side="us") == [] and facts.find(half=2) == []


def test_what_was_not_measured_is_named_never_zero(facts):
    them = facts.team("them")
    assert "shots_for" not in them
    assert any("press" in gap for gap in them["not_measured"])
    assert any("shirt numbers" in gap for gap in facts.not_measured("us"))


# ---------- free answers ----------

def test_press_answer_is_honest_and_copies_their_shape(facts):
    got = builtin.answer("what drills could I do to simulate the real game press of this team so we "
                         "will be better prepared for them", facts)
    assert "can't tell you how hard Them FC press" in got["text"]
    drill = got["drills"][0]
    assert "4-4-2" in drill["setup"] and sum(p["team"] == "them" for p in drill["players"]) == 4


def test_player_answer_only_names_shirts_read_on_film(facts, write_log):
    asked = "what player should We focus on marking and double team?"
    assert "#7 of Them FC" in builtin.answer(asked, facts)["text"]
    nobody = Facts(*two_teams(write_log, goal_times=[{"time": "20:00", "team": "other_team"}]))
    text = builtin.answer(asked, nobody)["text"]
    assert "can't name one of their players" in text and "#" not in text and "[1@20:00]" in text


def test_our_weakness_even_with_a_typo(sample):
    text = builtin.answer("what is the biggest weakenss for our team?", sample)["text"]
    assert text.startswith("**Our biggest weakness")


@pytest.mark.parametrize("question, starts", [
    ("How do we beat them?", "**Where Northgate United can be hurt"),
    ("How do they score?", "**How Northgate United attack"),
    ("How do we stop their attack?", "**What to stop against Northgate United"),
    ("What formation do they play?", "- Northgate United: 4-2-3-1"),
    ("What's the weather?", "I couldn't tell")])
def test_common_questions_go_to_the_right_answer(sample, question, starts):
    assert builtin.answer(question, sample)["text"].startswith(starts)


def test_free_answers_only_point_at_real_moments(sample):
    for q in ask_view.ideas("Northgate United") + ["corners", "goals", "subs late", "our strengths", "drills"]:
        text = builtin.answer(q, sample)["text"]
        assert set(REF.findall(text)) == set(sample.known(text))


@pytest.mark.parametrize("shape, front", [("4-3-3", 3), ("4-2-3-1", 1), ("3-5-2", 2), (None, 2)])
def test_press_drill_fits_any_shape(shape, front):
    made = drills.press_drill(shape, None)
    assert f"{front} up front" in made["setup"]
    assert all(0 <= p[k] <= 100 for p in made["players"] for k in "xy")


# ---------- Claude ----------

class FakeClaude:
    """Gives the prepared replies in order and remembers what it was sent."""

    def __init__(self, *replies, tokens=(2000, 500)):
        self.replies, self.sent, self.tokens = list(replies), [], tokens
        self.messages = NS(create=self.create)

    def create(self, **request):
        self.sent.append(dict(request, messages=list(request["messages"])))
        blocks = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        calls = any(b.type == "tool_use" for b in blocks) and request["tool_choice"]["type"] != "none"
        if not calls:
            blocks = [b for b in blocks if b.type == "text"] or [NS(type="text", text="Done.")]
        return NS(content=blocks, stop_reason="tool_use" if calls else "end_turn",
                  usage=NS(input_tokens=self.tokens[0], output_tokens=self.tokens[1]))


def use(tool, /, **given):
    return NS(type="tool_use", id="t1", name=tool, input=given)


DRILL = {"name": "Beat two", "minutes": 15, "setup": "Half pitch", "how": "Play", "point": "Look up",
         "why": "Their front two", "players": [{"team": "us", "x": 10, "y": 50}, {"team": "them", "x": 130, "y": 40}],
         "moves": [{"kind": "pass", "from": [10, 50], "to": [30, 20]}]}


def test_claude_looks_things_up_then_answers(facts):
    fake = FakeClaude([use("read_players", side="them")], [use("show_drill", **DRILL)],
                      [NS(type="text", text="Mark **#7** [1@10:00].")])
    said = []
    got = agent.reply("Who do we mark?", [("Before?", "Yes.")], facts, "k", said.append, fake)
    assert got["text"] == "Mark **#7** [1@10:00]." and got["drills"][0]["players"][1]["x"] == 100
    assert '"shirt": "7"' in fake.sent[1]["messages"][-1]["content"][0]["content"]
    assert said[1:] == ["Checking the players of Them FC", "Drawing a drill"]
    assert got["spent"] == pytest.approx(3 * (2000 * 4 + 500 * 20) / 1e6)
    # only ever added to, so Claude's earlier thinking stays valid
    assert fake.sent[2]["messages"][:len(fake.sent[1]["messages"])] == fake.sent[1]["messages"]
    assert "Not measured for Them FC" in fake.sent[0]["system"]


@pytest.mark.parametrize("name, given", [
    ("read_team", {"side": "referee"}), ("read_game", {"film": 9}), ("find_moments", {"kind": "magic"}),
    ("show_drill", {"name": "x"}), ("show_drill", dict(DRILL, players=[{"team": "us"}] * 3)), ("rm", {}),
    ("read_team", "them")])
def test_a_bad_lookup_is_an_error_claude_can_read(facts, name, given):
    made = []
    assert agent.run_tool(name, given, facts, made)["is_error"] and not made


def test_one_question_never_costs_more_than_the_limit(sample):
    """Claude that always wants more, and always writes as much as it may."""
    spent = []

    class Greedy(FakeClaude):
        def create(self, **request):
            size = len(str(request["messages"])) + len(request["system"]) + len(str(agent.TOOLS))
            self.tokens = (0, request["max_tokens"])
            answer = super().create(**request)
            answer.usage.cache_creation_input_tokens = size / 3
            spent.append(agent.cost(answer.usage))
            return answer
    fake = Greedy([use("read_team", side="them"), use("find_moments"), use("read_game_plan")])
    got = agent.reply("Everything?", [], sample, "k", client=fake)
    assert sum(spent) <= agent.MAX_PRICE and got["text"] == "Done."
    assert fake.sent[-1]["tool_choice"] == {"type": "none"}


# ---------- the saved chat ----------

def wait(chats, name="a"):
    for _ in range(200):
        if not chats.waiting(name):
            return
        time.sleep(0.01)
    raise AssertionError("still waiting")


def test_when_claude_fails_the_free_answer_is_given(facts, tmp_path):
    def broken(*_):
        raise ApiKeyProblem("The account is out of credit.")
    chats = Chats(lambda: tmp_path, broken)
    assert chats.ask("a", "Who do we mark?", facts, "k")
    wait(chats)
    saved = chats.read("a")[0]
    assert saved["problem"] == "The account is out of credit." and "#7" in saved["text"]
    assert saved["by"] == "app"


def test_old_answers_follow_their_film_when_films_are_renumbered(facts, tmp_path):
    seen = []
    chats = Chats(lambda: tmp_path, lambda q, history, *_: seen.append(history) or
                  {"text": "ok", "drills": [], "by": "claude"})
    chats._save("a", "first", {"text": "See [1@20:00] and [1@33:33].", "drills": [], "by": "app"}, facts)
    facts.films.insert(0, "new")
    facts.refs = {"2@20:00": {"game": "g1", "time": "20:00"}}
    chats.ask("a", "next", facts, "k")
    wait(chats)
    assert seen == [[("first", "See [2@20:00] and .")]]


# ---------- the page ----------

@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GAMES_FILE", tmp_path / "games.yaml")
    monkeypatch.setattr(config, "CHATS_DIR", tmp_path / "chats")
    monkeypatch.setattr(config, "LOCAL_SETTINGS_FILE", tmp_path / "local.yaml")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return create_app().test_client()


def test_asking_on_the_page_saves_and_shows_the_answer(site):
    answer = site.post("/sample/ask", data={"question": "Our biggest weakness? <script>"})
    assert answer.location == "/sample/ask#latest"
    page = site.get("/sample/ask").text
    assert "Our biggest weakness:" in page and "&lt;script&gt;" in page and "<script>" not in page
    assert site.get("/api/ask/sample").json == {"waiting": False, "text": ""}
    site.post("/sample/ask/clear")
    assert "Our biggest weakness:" not in site.get("/sample/ask").text


def test_claude_is_never_asked_about_the_made_up_teams(site):
    def never(*_):
        raise AssertionError("asked Claude")
    site.application.chats._think = never
    site.post("/settings", data={"key": "sk-test"})
    assert 'name="claude"' not in site.get("/sample/ask").text
    site.post("/sample/ask", data={"question": "Who do we mark?", "claude": "on"})
    assert site.application.chats.read("sample")[0]["by"] == "app"


def test_ask_page_needs_two_teams_and_this_site(site):
    assert site.get("/report/ask").location == "/films"
    assert site.post("/sample/ask", data={"question": "x"},
                     headers={"Origin": "https://evil.example"}).status_code == 403


def test_marks_that_are_not_real_moments_never_become_buttons():
    html = ask_view.text("Go **wide** [1@10:00] [1@99:99] <i>", {"1@10:00": {"game": "g1", "time": "10:00"}}, "report")
    assert html.count("<button") == 1 and "99:99" not in html and "<b>wide</b>" in html and "&lt;i&gt;" in html
