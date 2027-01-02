"""What the film shows about the two teams, as plain data for the chat to answer from.

    f = Facts(us, them)          two team profiles (src/aggregate.py)
    f.team("them")               shape, findings, and what was NOT measured
    f.find(side="them", kind="goal")   moments, each with its [film@time] mark

The same honesty rules as the report apply: numbers nobody counted are left out and named
in `not_measured`, so neither kind of answer can mistake "not watched" for zero.
"""
import re

from src import coach_summary, config, moments, story
from src.aggregate import same_team, share
from src.insights import (chance_side, context_notes, enough, game_plan, possession_clear,
                          strengths, weaknesses)

REF = re.compile(r"\[(\d+@\d+:\d\d)\]")
OTHER_SIDE = {"us": "them", "them": "us"}
KINDS = ("goal", "shot", "corner", "free_kick", "penalty", "counter", "turnover", "press",
         "cross", "long_ball")


def mark(ref):
    return f"[{ref}]"


class Facts:
    def __init__(self, us, them):
        self.profiles = {"us": us, "them": them}
        self.names = {"us": us["team"], "them": them["team"]}
        self.films = []                      # game ids: film 1 is the first one here
        self.moments = []                    # every event, once each, in film order
        self.stories = story.games(us, them)
        for tale in self.stories:
            self.films.append(tale["game_id"])
        for side in ("us", "them"):
            for stats in self.profiles[side].get("per_game", []):
                if stats["game_id"] in self.films and not any(
                        m["game"] == stats["game_id"] for m in self.moments):
                    self._add_moments(stats)
        self.refs = {m["ref"]: {"game": m["game"], "time": m["time"]} for m in self.moments}

    # ---------- moments ----------

    def _add_moments(self, stats):
        game = stats["game"]
        names = {"analyzed_team": game["analyzed_team_name"], "other_team": game["other_team_name"]}
        events = [e for e in stats["events"] if e["type"] not in ("shot", "likely_goal", "maybe_goal")]
        rows = [self._moment(e, game, names) for e in events + stats["shots"]
                if e.get("timestamp") and e.get("team") in names]
        self.moments += sorted(rows, key=lambda m: m["seconds"] or 0)

    def _moment(self, e, game, names):
        game_id = game["id"]
        kind = e.get("subtype") if e["type"] == "set_piece" else \
            "goal" if e["type"] == "shot" and e.get("outcome") == "goal" else e["type"]
        out = {"ref": self.ref(game_id, e["timestamp"]), "game": game_id, "time": e["timestamp"],
               "seconds": e.get("video_seconds"), "minute": round(e.get("game_minute") or 0),
               "half": config.half_for(game, e.get("video_seconds") or 0),
               "team": names[e["team"]], "side_of": self.side_named(names[e["team"]]), "kind": kind}
        for key, source in (("how", "build_up"), ("position", "position"), ("outcome", "outcome"),
                            ("down_their", "side"), ("shirt", "shirt"), ("note", "note")):
            if e.get(source) and e[source] != "unknown":
                out[key] = e[source]
        if e.get("likely"):
            out["unconfirmed"] = True        # found from a kickoff; the coach hasn't said yes
        return out

    def ref(self, game_id, time):
        """ "1@46:55" for a moment of a film in this report."""
        return f"{self.films.index(game_id) + 1}@{time}" if game_id in self.films else None

    def side_named(self, name):
        """"us", "them", or None for a third team in one of the films."""
        return next((s for s, n in self.names.items() if same_team(n, name)), None)

    def find(self, side=None, kind=None, against=None, shirt=None, half=None):
        """Moments that fit. `against`: what was done TO that side. "shot" includes goals."""
        out = []
        for m in self.moments:
            if side and m["side_of"] != side:
                continue
            if against and not (m["game"] in self._games_of(against) and m["side_of"] != against):
                continue
            if kind and m["kind"] != kind and not (kind == "shot" and m["kind"] == "goal"):
                continue
            if shirt and m.get("shirt") != str(shirt):
                continue
            if half and m["half"] != half:
                continue
            out.append(m)
        return out

    def _games_of(self, side):
        return [g["game_id"] for g in self.profiles[side].get("per_game", [])]

    def players(self, side):
        """[(shirt, [moments])] for the numbers somebody read on film, busiest first."""
        found = {}
        for m in self.moments:
            if m["side_of"] == side and m.get("shirt"):
                found.setdefault(m["shirt"], []).append(m)
        return sorted(found.items(), key=lambda kv: -len(kv[1]))

    # ---------- teams ----------

    def watched(self, side):
        return bool(self.profiles[side]["frames_wide"])

    def block(self, side):
        """Where they defend without the ball: ("high" | "mid" | "low", % of the time), or None."""
        p = self.profiles[side]
        if not p["block_out_main"] or not enough(p["block_out"]):
            return None
        return p["block_out_main"], round(share(p["block_out"], p["block_out_main"]))

    def shots_known(self, side):
        p = self.profiles[side]
        return bool(p["shots_counted"] or p["close_looks"])

    def findings(self, side, which):
        """Strengths or weaknesses, strongest evidence first, each with its film marks."""
        found = (strengths if which == "strengths" else weaknesses)(self.profiles[side])
        return [self.finding(f) for f in coach_summary._best(found)]

    def finding(self, f):
        refs = [self.ref(m["game"], m["time"]) for m in f["moments"]]
        return dict(f, refs=[r for r in refs if r in self.refs])

    def plan(self):
        """The game plan's pairs: their weakness with what we're good at, and so on."""
        plan = game_plan(self.profiles["us"], self.profiles["them"])
        for key in ("exploit", "counter"):
            plan[key] = [dict(m, item=self.finding(m["item"])) for m in plan[key]]
        plan["fix"] = [self.finding(f) for f in plan["fix"]]
        return plan

    def not_measured(self, side):
        """What nobody can say about this team yet, in words."""
        p = self.profiles[side]
        if not self.watched(side):
            return [f"No film of {p['team']} has been watched."]
        out = []
        if not p["events_for"] or not any(e["type"] == "press" for e in p["events_for"]):
            out.append("How often or how hard they press. The free tracking guesses presses, "
                       "but most guesses were wrong when checked on film, so they're left out.")
        if not self.shots_known(side):
            out.append("Shots, corners and free kicks, because nobody has marked them. "
                       "Only goals are known.")
        if not possession_clear(p):
            out.append("Possession, because the ball was too small to see most of the time.")
        if not self.players(side):
            out.append("Individual players, because no shirt numbers have been marked.")
        if not p["formation_out"]:
            out.append("Their shape without the ball.")
        if any(g["missing"] for g in self.stories if p["team"] in g["names"].values()):
            out.append("Every goal: the final score says some are missing from the report.")
        return out

    def team(self, side):
        """Everything known about one team, as plain data (what Claude gets to read)."""
        p, block = self.profiles[side], self.block(side)
        out = {"team": p["team"], "minutes_of_film": round(p["minutes_covered"]),
               "films": len(p["games"]), "context": context_notes(p),
               "not_measured": self.not_measured(side)}
        if not self.watched(side):
            return out
        out.update(shape_with_ball=p["formation_in"], shape_without_ball=p["formation_out"],
                   defends_mostly=f"{block[0]} block, {block[1]}% of the time" if block else None,
                   goals_for=len(p["goals_for"]), goals_against=len(p["goals_against"]))
        if possession_clear(p):
            out["possession_percent"] = round(p["possession_pct"])
        if self.shots_known(side):
            out.update(shots_for=len(p["shots_for"]), shots_against=len(p["shots_against"]))
            for key, shots in (("chances_come_down_their", p["shots_for"]),
                               ("chances_against_come_down_attackers", p["shots_against"])):
                found = chance_side(shots)
                if found:
                    out[key] = f"{found[0]} ({found[1]} of {found[2]})"
        for which in ("strengths", "weaknesses"):
            out[which] = [{"what": f["title"], "detail": f["detail"], "evidence": f["evidence"],
                           "for_the_opponent": f["action"], "film": [mark(r) for r in f["refs"][:6]]}
                          for f in self.findings(side, which)]
        return out

    def game(self, number):
        """One film told in order: score, goals, chances and set pieces."""
        tale = self.stories[number - 1]
        names = tale["names"]
        return {"film": number, "teams": list(names.values()), "score": tale["final"],
                "headline": tale["headline"], "goals_missing": tale["missing"],
                "numbers_first_half_second_half_game": dict(tale["numbers"]),
                "goals": [self.say(m) for m in self.moments
                          if m["game"] == tale["game_id"] and m["kind"] == "goal"]}

    def say(self, m):
        """A moment as plain data, without the parts only the app needs."""
        out = {"film": mark(m["ref"])}
        out.update({k: v for k, v in m.items() if k not in ("ref", "game", "time", "seconds", "side_of")})
        if m.get("how"):
            out["how"] = moments.HOW.get(m["how"], m["how"])
        return out

    def known(self, text):
        """{ref: {game, time}} for the marks in an answer that are real moments."""
        return {r: self.refs[r] for r in REF.findall(text) if r in self.refs}
