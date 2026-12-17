"""The one-screen coach summary: 3 takeaways and 1 drill, each backed by the film."""
from src import coach_summary


def f(title, tags, count=5, evidence="strong pattern", action="Do this.", stamps=("10:00",)):
    return {"title": title, "tags": list(tags), "count": count, "evidence": evidence,
            "action": action, "timestamps": list(stamps), "detail": ""}


def patch(monkeypatch, our_s=(), our_w=(), their_s=(), their_w=()):
    lists = {"us": (list(our_s), list(our_w)), "them": (list(their_s), list(their_w))}
    monkeypatch.setattr(coach_summary, "strengths", lambda p: lists[p["key"]][0])
    monkeypatch.setattr(coach_summary, "weaknesses", lambda p: lists[p["key"]][1])
    import src.insights as ins
    monkeypatch.setattr(ins, "strengths", lambda p: lists[p["key"]][0])
    monkeypatch.setattr(ins, "weaknesses", lambda p: lists[p["key"]][1])
    monkeypatch.setattr(ins, "context_notes", lambda p: [])
    monkeypatch.setattr(ins, "_set_piece_notes", lambda us, them: [])
    monkeypatch.setattr(ins, "_first_15", lambda them, s, w: [])
    return {"key": "us", "team": "Us"}, {"key": "them", "team": "Them"}


def test_one_of_each_kind_in_order(monkeypatch):
    us, them = patch(monkeypatch,
                     our_w=[f("We lose it at the back", ["press"])],
                     their_s=[f("Quick counters", ["counter"])],
                     their_w=[f("Weak on their left", ["attack_right"])])
    s = coach_summary.build(us, them)
    assert [t["kind"] for t in s["takeaways"]] == ["use", "watch", "fix"]
    assert s["drill"]["name"] == "Play out under pressure"
    # our own weakness gets the fix, not the opponent's way to use it
    assert s["takeaways"][2]["action"] == coach_summary.FIX_DRILLS["press"]["point"]


def test_fills_up_to_three_and_prefers_stronger_evidence(monkeypatch):
    us, them = patch(monkeypatch, their_w=[
        f("Once", ["press"], count=1, evidence="seen once"),
        f("Often", ["set_piece"], count=7),
        f("Sometimes", ["counter"], count=3, evidence="possible pattern")])
    s = coach_summary.build(us, them)
    assert [t["title"] for t in s["takeaways"]] == ["Often", "Sometimes", "Once"]
    assert s["drill"]["name"] == "Our set-piece routines"     # no weakness of ours: use theirs


def test_empty_film_gives_no_takeaways_and_no_drill(monkeypatch):
    us, them = patch(monkeypatch)
    s = coach_summary.build(us, them)
    assert s == {"takeaways": [], "drill": None}


def test_share_findings_dont_claim_a_count():
    t = {"count": 343, "evidence": "strong pattern", "timestamps": []}
    assert coach_summary.times_seen(t) == "Strong pattern across the moments watched"
    t = {"count": 2, "evidence": "possible pattern", "timestamps": ["01:00"]}
    assert coach_summary.times_seen(t) == "Seen 2 times on film (possible pattern)"


def test_every_drill_has_all_parts():
    for drill in [*coach_summary.FIX_DRILLS.values(), *coach_summary.USE_DRILLS.values()]:
        assert all(drill[k] for k in ("name", "setup", "how", "point", "minutes"))
