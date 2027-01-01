"""Marked moments, goals found from kickoffs, and the story of a game."""
import copy

from src import aggregate, config, moments, story
from src.web import forms

US, THEM = "analyzed_team", "other_team"


def game(**extra):
    g = {"id": "a_vs_b", "file": "x.mp4", "team_analyzed": "us", "analyzed_team_name": "A",
         "other_team_name": "B", "kit_colors": {}, "attacking_direction": "right",
         "kickoff_time": "0:00", "first_half_end": "40:00", "second_half_start": "50:00",
         "game_end": "90:00"}
    return config._prepare_game(dict(g, **extra))


def moment(t, ball_x, lined_up=False, half=1):
    spread = [[20, 30, 35, 40, 42, 45, 48, 49]] * 2 if lined_up else [[30, 45, 50, 60, 70, 75, 80, 85]] * 2
    return {"video_seconds": t, "timestamp": config.format_time(t), "half": half, "view": "wide",
            "ball_xy": [ball_x, 50], "events": [],
            "analyzed_team_positions": [{"xy": [x, 50]} for x in spread[0]],
            # the other team's half is the far one, so its own half reads high for us
            "other_team_positions": [{"xy": [x, 50]} for x in spread[1]]}


def film():
    """Play both ways, then a goal at the right end and the kickoff after it."""
    entries = [moment(t, 50, lined_up=True) for t in (0, 8)]
    entries += [moment(t, x) for t, x in zip(range(100, 400, 8), [40, 60, 30, 70] * 10)]
    entries += [moment(t, x) for t, x in ((400, 70), (408, 88), (416, 92), (424, 60))]
    return entries + [moment(t, 50, lined_up=True) for t in (460, 468)] + [moment(480, 55)]


def test_a_goal_is_found_from_the_kickoff_after_it():
    found = moments.find_goals(game(), film())
    assert [g["team"] for g in found] == [US]
    assert 400 <= found[0]["seconds"] <= 416 and found[0]["kickoff"] == 460


def test_kickoffs_that_start_a_half_are_not_goals():
    assert moments.find_goals(game(), film()[:40]) == []


def test_a_found_goal_waits_for_the_coach():
    entries = moments.add_found_goals(game(), film())
    events = [e for entry in entries for e in entry["events"]]
    at = events[0]["at"]
    assert len(moments.open_goals(game(), events)) == 1
    assert moments.open_goals(game(not_goals=[at]), events) == []
    assert moments.open_goals(game(goal_times=[{"time": at, "team": US}]), events) == []
    # the score is already complete, so this one can't be a goal
    done = game(final_score="1-0", goal_times=[{"time": "20:00", "team": US}])
    assert moments.open_goals(done, events) == []


def test_unusable_moments_are_dropped_and_details_kept():
    assert moments.clean({"time": "soon", "team": US, "type": "shot"}) is None
    assert moments.clean({"time": "3:00", "team": "nobody", "type": "shot"}) is None
    got = moments.clean({"time": "3:05", "team": US, "type": "shot", "outcome": "in", "side": "left",
                         "spot": [200, 1], "shirt": 9})
    assert got == {"time": "03:05", "team": US, "type": "shot", "side": "left", "shirt": "9"}


def test_marked_shots_replace_tracked_ones():
    tracked = [{"type": "shot", "team": US, "video_seconds": 100, "outcome": "goal"},
               {"type": "press", "team": US, "video_seconds": 100}]
    marked = [{"type": "shot", "team": US, "video_seconds": 110, "outcome": "goal"}]
    assert [e["type"] for e in moments.merge(tracked, marked)] == ["press", "shot"]
    assert [e["type"] for e in moments.merge(tracked, [], only_marked_shots=True)] == ["press"]


def profile_of(g, tmp_path, monkeypatch):
    log = [dict(e, source="pass1", source_detail="tracking", possession="contested", covers_s=8,
                confidence=.6, ball_zone=[3, 2], game_minute=1) for e in film()]
    monkeypatch.setattr(aggregate, "load_log", lambda *_: copy.deepcopy(log))
    return [aggregate.team_profile({"games": [g], "matchup": {}}, n, tmp_path) for n in "AB"]


def test_the_story_keeps_score_and_says_what_is_missing(tmp_path, monkeypatch):
    g = game(final_score="2-1", all_shots_marked=True,
             goal_times=[{"time": "6:50", "team": US, "how": "penalty", "spot": [90, 50]},
                         {"time": "60:00", "team": THEM, "side": "left", "spot": [88, 40]}],
             moments=[{"time": "59:50", "team": THEM, "type": "corner", "side": "left"},
                      {"time": "70:00", "team": US, "type": "shot", "outcome": "on_target"}])
    us, them = profile_of(g, tmp_path, monkeypatch)
    [s] = story.games(us, them)
    assert [x["running"] for x in s["goals"]] == [(1, 0), (1, 1)]
    assert s["missing"] == 1 and s["headline"] == ""
    numbers = dict(s["numbers"])
    assert numbers["Shots"][2] == (2, 1)
    # the other team's own report sees the same goals from its side
    assert len(them["goals_for"]) == 1 and them["goals_for"][0]["xy"] == [88, 40]


def test_nobody_counted_means_no_shot_rows(tmp_path, monkeypatch):
    us, them = profile_of(game(), tmp_path, monkeypatch)
    [s] = story.games(us, them)
    assert "Shots" not in dict(s["numbers"]) and not s["shots_counted"]


# ---------- the Mark moments form ----------

def form(**values):
    from werkzeug.datastructures import MultiDict
    return MultiDict(values)


def test_marking_and_removing():
    g = game()
    fields, problem = forms.mark(form(do="add", time="12:00", team=US, type="goal", how="penalty",
                                      spot_x="90", spot_y="50"), g)
    assert not problem and fields["goal_times"] == [
        {"time": "12:00", "team": US, "how": "penalty", "spot": [90.0, 50.0]}]
    g = game(**fields)
    fields, _ = forms.mark(form(do="remove", time="12:00", team=US, type="goal"), g)
    assert fields["goal_times"] == []
    assert forms.mark(form(do="add", time="45:00", team=US, type="shot"), g)[1]      # halftime
    assert forms.mark(form(do="add", time="x", team=US, type="shot"), g)[1]
    assert forms.mark(form(do="refuse", time="12:00", team=US), g)[0] == {"not_goals": ["12:00"]}


def test_editing_a_film_keeps_what_was_marked_about_a_goal():
    g = game(goal_times=[{"time": "12:00", "team": US, "side": "left", "note": "Far post."}])
    assert forms.to_fields(forms.from_game(g), g)["goal_times"][0]["note"] == "Far post."


def test_the_headline_says_how_the_score_moved(tmp_path, monkeypatch):
    g = game(goal_times=[{"time": "6:50", "team": US, "side": "left"},
                         {"time": "60:00", "team": THEM, "side": "left"}])
    [s] = story.games(*profile_of(g, tmp_path, monkeypatch))
    assert s["headline"] == "A led 1\u20130 at halftime. B scored 1 after the break."
    assert dict(s["numbers"])["Goals"] == [(1, 0), (0, 1), (1, 1)]


def test_tracked_presses_and_turnovers_stay_out_of_the_report(tmp_path, monkeypatch):
    log = [dict(film()[3], source="pass1", source_detail=d, possession="contested", covers_s=8,
                confidence=.6, ball_zone=[3, 2], game_minute=1,
                events=[{"type": "press", "team": US}, {"type": "turnover", "team": US}])
           for d in ("tracking", "claude")]
    for keep, n in ((log[:1], 0), (log[1:], 2)):
        monkeypatch.setattr(aggregate, "load_log", lambda *_: copy.deepcopy(keep))
        assert len(aggregate.game_stats(game(), tmp_path)["events"]) == n
