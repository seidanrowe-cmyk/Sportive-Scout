"""Free answers to a coach's question, written by rules on this computer.

    answer(question, facts) -> {"text", "drills", "by": "app"}

It spots what the question is about (a topic) and which team, then writes what the film
shows, what it doesn't, and what to do about it. It can't follow a conversation; a question
it doesn't understand gets told so, never a guess.
"""
import difflib
import re

from src import coach_summary
from src.ask import drills
from src.ask.facts import mark
from src.visualize import POSITION_GROUPS, position_group

# topic -> words that point to it. Order matters: the first topic that fits wins.
TOPICS = [
    ("press", "press presses pressing pressure pressed gegenpress"),
    ("set_piece", "corner corners setpiece setpieces penalty penalties freekick freekicks"),
    ("player", "player players striker forward winger midfielder defender scorer mark marking "
               "double doubleteam dangerous number shirt"),
    ("weakness", "weakness weaknesses weak weakest vulnerable struggle struggling worst problem "
                 "problems improve exploit mistakes"),
    ("strength", "strength strengths strong strongest best threat threats"),
    ("shape", "formation formations shape lineup line-up system block"),
    ("counter", "counterattack counterattacks counterattacking transition transitions break breaks"),
    ("defend", "defend defending stop stopping prevent contain against"),
    ("attack", "attack attacking score scoring beat win create chances"),
    ("late", "late tired substitutes substitutions subs bench"),
    ("goals", "goal goals result happened conceded conceding"),
    ("summary", "summary summarize plan gameplan focus week prepare overview"),
]
DRILL_WORDS = set("drill drills practice practise train training session exercise exercises "
                  "simulate rehearse".split())
WORDS = {w: topic for topic, words in reversed(TOPICS) for w in words.split()}
US, THEM = {"our", "ours", "us", "we", "my", "ourselves"}, \
    {"their", "theirs", "them", "they", "opponent", "opponents", "opposition", "this", "these"}
OUR = {"our", "ours", "my"}        # "what player should we mark?" is still about them
DRILL_TOPIC = {"press": "press", "set_piece": "set_piece", "counter": "counter", "defend": "attack"}
# words that name a kind of drill -> (the report's drill, True when it's for using a weakness)
DRILL_HINTS = {"shooting": ("few_chances", False), "finishing": ("few_chances", False),
               "scoring": ("few_chances", False), "passing": ("possession", True),
               "possession": ("possession", True), "switching": ("possession", True),
               "crosses": ("attack", False), "crossing": ("attack", True), "wing": ("attack", True),
               "fouls": ("fouls", False), "fouling": ("fouls", False), "long": ("long_ball", False)}


def answer(question, facts):
    words = _words(question)
    topic, side = _topic(words, question), _side(words, question, facts)
    wants_drill = bool(words & DRILL_WORDS)
    if not facts.watched("us") and not facts.watched("them"):
        return _done("No film has been watched yet, so there's nothing to answer from. Add a film "
                     "and analyze it first.")
    if topic is None and not wants_drill:
        return _done(_lost(facts))
    if topic == "press":
        return _press(facts, "us" if side == "us" and words & OUR else "them", wants_drill)
    if topic == "player":
        return _player(facts, "us" if side == "us" and words & OUR else "them")
    if wants_drill:
        return _drill(facts, words, topic, side)
    if topic == "attack" and words & {"beat", "win", "we", "us"}:
        side = None                          # "how do we beat them" is about us attacking
    return {"weakness": _weakness, "strength": _strength, "set_piece": _set_piece, "shape": _shape,
            "counter": _tagged("counter", "counter-attacks"), "late": _tagged("late", "the last 15 minutes"),
            "defend": _defend, "attack": _attack, "goals": _goals, "summary": _summary,
            }[topic](facts, side)


# ---------- understanding the question ----------

def _words(question):
    text = question.lower().replace("\u2019", "'")
    for two, one in (("set piece", "setpiece"), ("free kick", "freekick"), ("counter attack", "counterattack"),
                     ("counter-attack", "counterattack"), ("on the counter", "counterattack"),
                     ("double team", "doubleteam"), ("double-team", "doubleteam"), ("game plan", "gameplan"),
                     ("line up", "lineup")):
        text = text.replace(two, one)
    return set(re.findall(r"[a-z][a-z\-]+", text))


def _topic(words, question):
    """The first topic the question mentions, forgiving a typo ("weakenss")."""
    hits = {WORDS[w] for w in words if w in WORDS}
    if not hits:
        for w in words:
            close = difflib.get_close_matches(w, WORDS, 1, 0.84) if len(w) > 5 else []
            hits |= {WORDS[c] for c in close}
    if "player" in hits and not words & {"player", "players", "mark", "marking", "doubleteam", "who",
                                         "which", "scorer", "shirt", "number"}:
        hits.discard("player")               # "stop their winger" is about defending
    return next((t for t, _ in TOPICS if t in hits), None)


def _side(words, question, facts):
    """Which team the question is about: "us", "them" or None when it doesn't say."""
    asked = question.lower()
    named = [s for s, n in facts.names.items() if n and n.lower() in asked]
    if len(named) == 1:
        return named[0]
    if words & OUR and not words & {"their", "theirs"}:
        return "us"
    if words & (THEM - {"this", "these"}) or re.search(r"\b(this|these|that|other) (team|guys)", asked):
        return "them"
    return "us" if words & US else None


# ---------- answers ----------

def _press(facts, side, wants_drill):
    """What's known about a team's press. Never claims one that wasn't seen."""
    p, name = facts.profiles[side], facts.names[side]
    won = [m for m in facts.find(side=side) if m.get("how") == "press"]
    seen = facts.find(side=side, kind="press")
    block = facts.block(side)
    lines = []
    if seen:
        lines.append(f"{name} were seen pressing {_times(len(seen))}: {_film(seen)}.")
    elif facts.watched(side):
        lines.append(f"**I can't tell you how hard {name} press.** The app's own guesses at presses "
                     "were wrong too often when checked on film, so it doesn't count them. "
                     "Here's what it does know.")
    else:
        lines.append(f"No film of {name} has been watched yet, so this is a general answer.")
    known = []
    if p["formation_out"]:
        known.append(f"Without the ball they line up in a {p['formation_out']}.")
    if block:
        known.append({"high": f"They defend high up the pitch ({block[1]}% of the time), so expect "
                              "them to come after our defenders.",
                      "mid": f"They wait around halfway more than anywhere else ({block[1]}% of the time), so "
                             "expect the pressure to start there and not at our box.",
                      "low": f"They sit deep more than anything else ({block[1]}% of the time), so a high press is not "
                             "their usual game."}[block[0]] if side == "them" else
                     f"We mostly defend in a {block[0]} block ({block[1]}% of the time).")
    if won:
        known.append(f"{_count(len(won), 'chance')} came from winning the ball high: {_film(won)}.")
    lines.append(_bullets(known))
    if side == "us":
        lines.append("This drill works on pressing together." if wants_drill else "")
        return _done(lines, [drills.drill("press", use=True, why="Works on our own press")]
                     if wants_drill else [])
    watch = (won or facts.find(side=side, kind="turnover") or [])[:1]
    if not seen and facts.watched(side):
        lines.append("Before you build a week on it, watch five minutes of their film right after "
                     "they lose the ball and see how many of them chase it."
                     + (f" {mark(watch[0]['ref'])} is a good place to start." if watch else ""))
    lines.append("To practice against it, have your second team copy that shape:" if p["formation_out"]
                 else "To practice against a press:")
    return _done(lines, [drills.press_drill(p["formation_out"], facts.profiles["us"]["formation_in"],
                                            block and block[0])])


def _player(facts, side):
    """Who to watch. Only shirts somebody read on film are ever named."""
    name, numbered = facts.names[side], facts.players(side)
    scored = facts.find(side=side, kind="goal")
    chances = facts.find(side=side, kind="shot")
    lines = []
    if numbered:
        shirt, seen = numbered[0]
        top = [(s, ms) for s, ms in numbered if len(ms) == len(seen)]
        who = " and ".join(f"#{s}" for s, _ in top[:3])
        lines.append(f"**{'Start with ' if side == 'them' else 'Look at '}{who} of {name}.** " +
                     (f"They were in {_times(len(seen), 'marked moment')} each." if len(top) > 1 else
                      f"They were in {_times(len(seen), 'marked moment')}, more than anyone else."))
        lines.append(_bullets(f"#{s}: " + "; ".join(
            f"{_kind(m)} {mark(m['ref'])}" + (f" {m['note'].rstrip('.')}" if m.get("note") else "") for m in ms[:3])
            for s, ms in numbered[:3]))
        if len(seen) < 3:
            lines.append("That's very little to go on, and it only counts players whose numbers were "
                         "marked. Check them on film first.")
    else:
        lines.append(f"**I can't name one of their players yet**, because no shirt numbers of {name} "
                     "have been marked." if side == "them" else
                     "**I can't name a player yet**, because no shirt numbers of ours have been marked.")
    where = _danger(facts, side)
    if where:
        lines.append("What the film does show:" if not numbered else "It also helps to know:")
        lines.append(_bullets(where))
    if side == "them":
        lines.append("Double-team only near our box and only out wide, where the sideline helps. "
                     "In the middle it leaves someone free.")
    if not numbered and (scored or chances):
        lines.append(f"To get a name: watch {_film((scored or chances)[:4])}, note the shirt number, and "
                     "add it on the **Mark moments** page. Then ask again.")
    return _done(lines)


def _danger(facts, side):
    """Where a team's goals and chances come from, in sentences."""
    out, scored = [], facts.find(side=side, kind="goal")
    groups = {}
    for m in scored:
        g = position_group(m.get("position"))
        if g:
            groups.setdefault(POSITION_GROUPS[g][0].lower(), []).append(m)
    for group, ms in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:2]:
        out.append(f"{_count(len(ms), 'goal')} came from {_as(side, 'their')} {group}s: {_film(ms)}.")
    for f in facts.findings(side, "strengths"):
        if any(t.startswith("attack_") or t in ("crosses", "counter") for t in f["tags"]):
            out.append(f"{_as(side, f['title'])}{_proof(f)}")
    return out[:4]


def _weakness(facts, side):
    side = side or "them"
    found, name, why = facts.findings(side, "weaknesses"), facts.names[side], ""
    if not found:
        return _done(_nothing(facts, side, "weakness"))
    if side == "us":                         # same order as the report: what they can use comes first
        fix = facts.plan()["fix"]
        found = fix + [f for f in found if f["title"] not in [x["title"] for x in fix]]
        theirs = [s for s in facts.findings("them", "strengths") if set(s["tags"]) & set(found[0]["tags"])]
        if theirs:
            why = f" It matters most this week, because {facts.names['them']} are good at using it: " \
                  f"{_lower(theirs[0]['title'])}."
    top = found[0]
    lines = [f"**{'Our' if side == 'us' else 'Their'} biggest weakness: {_as(side, top['title'])}.** "
             f"{_as(side, top['detail'])}{why}", _evidence(top)]
    made = None
    if side == "us":
        made = coach_summary.FIX_DRILLS.get(coach_summary._drill_key(top))
        made = made and dict(made, why=f"Fixes: {_as(side, top['title'])}")
    else:
        lines.append(f"How to use it: {top['action']}")
    if found[1:3]:
        lines += [f"Next on the list for {name}:",
                  _bullets(_as(side, f["title"]) + _proof(f) for f in found[1:3])]
    return _done(lines, [made])


def _strength(facts, side):
    side = side or "them"
    found = facts.findings(side, "strengths")
    if not found:
        return _done(_nothing(facts, side, "strength"))
    top = found[0]
    lines = [f"**{'Our' if side == 'us' else 'Their'} biggest strength: {_as(side, top['title'])}.** "
             f"{_as(side, top['detail'])}", _evidence(top)]
    if side == "them":
        lines.append(f"How to stop it: {top['action']}")
    if found[1:3]:
        lines += ["Also:", _bullets(_as(side, f["title"]) + _proof(f) for f in found[1:3])]
    return _done(lines)


def _attack(facts, side):
    if side == "them":
        return _danger_answer(facts)
    pairs = facts.plan()["exploit"]
    if not pairs:
        return _done(_nothing(facts, "them", "weakness"))
    lines = [f"**Where {facts.names['them']} can be hurt:**"]
    lines.append(_bullets(f"{m['item']['action']} {m['item']['title']}{_proof(m['item'])}"
                          + (" This suits us." if m["matches"] else "") for m in pairs[:3]))
    return _done(lines)


def _danger_answer(facts):
    """ "How do they score?" """
    where, goals = _danger(facts, "them"), facts.find(side="them", kind="goal")
    if not where and not goals:
        return _done(_nothing(facts, "them", "way of attacking"))
    return _done([f"**How {facts.names['them']} attack:**", _bullets(where)] +
                 ([f"Their goals on film: {_film(goals)}"] if goals else []))


def _defend(facts, side):
    pairs = facts.plan()["counter"]
    if not pairs:
        return _done(_nothing(facts, "them", "strength"))
    lines = [f"**What to stop against {facts.names['them']}:**"]
    lines.append(_bullets(f"{m['item']['action']} {m['item']['title']}{_proof(m['item'])}"
                          + (" Take extra care, it's a weak spot of ours." if m["matches"] else "")
                          for m in pairs[:3]))
    return _done(lines)


def _set_piece(facts, side):
    plan = facts.plan()
    lines = ["**Set pieces on film:**", _bullets(plan["set_pieces"])]
    for s in ("them", "us"):
        for kind, label in (("strengths", "good at"), ("weaknesses", "weak at")):
            lines += [f"{facts.names[s]} are {label} this: {_lower(f['title'])}{_proof(f)}"
                      for f in facts.findings(s, kind) if "set_piece" in f["tags"]]
    return _done(lines)


def _shape(facts, side):
    out = []
    for s in ([side] if side else ["them", "us"]):
        p, block = facts.profiles[s], facts.block(s)
        if not (p["formation_in"] or p["formation_out"]):
            out.append(f"{p['team']}: no clear shape stood out on film.")
            continue
        out.append(f"{p['team']}: {p['formation_in'] or 'no clear shape'} with the ball, "
                   f"{p['formation_out'] or 'no clear shape'} without it"
                   + (f", mostly in a {block[0]} block ({block[1]}% of the time)" if block else "") + ".")
    return _done([_bullets(out), "The team pages in the report draw where each position stands."])


def _tagged(tag, label):
    def reply(facts, side):
        out = []
        for s in ([side] if side else ["them", "us"]):
            for which in ("strengths", "weaknesses"):
                out += [f"{facts.names[s]}: {_lower(f['title'])}{_proof(f)}" +
                        (f" {f['action']}" if s == "them" else "")
                        for f in facts.findings(s, which) if f["tags"] and f["tags"][0] == tag]
        if out:
            return _done([f"**What the film shows about {label}:**", _bullets(out)])
        return _done(f"Nothing about {label} came up often enough on film to trust.")
    return reply


def _goals(facts, side):
    lines = []
    for i, tale in enumerate(facts.stories, 1):
        names, final = list(tale["names"].values()), tale["final"]
        score = f" {final[0]}\u2013{final[1]} " if final else " vs "
        lines.append(f"**{names[0]}{score}{names[1]}.** {tale['headline']}")
        goals = [m for m in facts.find(kind="goal") if m["game"] == tale["game_id"]]
        lines.append(_bullets(f"{m['team']}, minute {m['minute']} {mark(m['ref'])}"
                              + (f" {m['note']}" if m.get("note") else "")
                              + (" Not confirmed yet." if m.get("unconfirmed") else "") for m in goals))
        if tale["missing"]:
            lines.append(f"{_count(tale['missing'], 'goal')} in the final score wasn't found on film yet."
                         if tale["missing"] == 1 else
                         f"{tale['missing']} goals in the final score weren't found on film yet.")
    return _done(lines)


def _summary(facts, side):
    data = coach_summary.build(facts.profiles["us"], facts.profiles["them"])
    if not data["takeaways"]:
        return _done("Too little was seen clearly on film to say anything you could trust.")
    found = [f"**{t['label']}:** {t['title']}. {t['action']}{_see(facts.finding(t))}"
             for t in data["takeaways"]]
    return _done(["Focus on these:", _bullets(found)], [data["drill"]] if data["drill"] else [])


def _drill(facts, words, topic, side):
    """A drill for a topic, or for what the film says to work on."""
    hint = next((DRILL_HINTS[w] for w in sorted(words) if w in DRILL_HINTS), None)
    if hint or topic in DRILL_TOPIC:
        key, use = hint or (DRILL_TOPIC[topic], False)
        related = [f for s, which in (("them", "strengths"), ("us", "weaknesses"))
                   for f in facts.findings(s, which) if coach_summary._drill_key(f) == key]
        why = f"On film: {related[0]['title']}" if related and not use else "You asked for this one"
        return _done("Try this one:", [drills.drill(key, use, why)])
    if topic in ("weakness", "attack") and side != "us":             # getting at their weak spot
        for f in [m["item"] for m in facts.plan()["exploit"]]:
            if coach_summary._drill_key(f) in coach_summary.USE_DRILLS:
                return _done(f"This one goes at a weak spot of {facts.names['them']}:",
                             [drills.drill(coach_summary._drill_key(f), True, f"Uses: {f['title']}")])
    data = coach_summary.build(facts.profiles["us"], facts.profiles["them"])
    if not data["drill"]:
        return _done("Nothing came up on film often enough to pick a drill for you. Ask for one by "
                     "topic, like corners, pressing or counter-attacks.")
    return _done("This one fits what the film shows best:", [data["drill"]])


# ---------- wording ----------

def _done(lines, made=()):
    if isinstance(lines, str):
        lines = [lines]
    return {"text": "\n\n".join(l for l in lines if l), "drills": [d for d in made if d], "by": "app"}


def _bullets(items):
    return "\n".join(f"- {i}" for i in items)


def _lost(facts):
    return ("I couldn't tell what you're asking about. The free answers cover these topics: pressing, which "
            "player to mark, strengths, weaknesses, formations, set pieces, counter-attacks, goals and "
            f"drills. Try \u201cWhat is {facts.names['them']}'s biggest weakness?\u201d")


def _nothing(facts, side, what):
    if not facts.watched(side):
        return f"No film of {facts.names[side]} has been watched yet."
    return (f"No {what} of {facts.names[side]} showed up often enough on film to trust."
            + ("" if facts.shots_known(side) else " Marking shots and set pieces on the **Mark moments** "
               "page gives the app much more to go on."))


def _evidence(f):
    refs = " ".join(mark(r) for r in f["refs"][:5])
    return f"It's a {f['evidence']}." .replace("a seen once", "something seen once") + \
        (f" Watch: {refs}" if refs else "")


def _proof(f):
    """The end of a sentence, and where to see it on film."""
    return "." + _see(f)


def _see(f):
    return "".join(" " + mark(r) for r in f["refs"][:3])


def _film(found):
    return " ".join(mark(m["ref"]) for m in found[:6])


def _kind(m):
    return {"goal": "goal", "turnover": "lost the ball", "free_kick": "free kick",
            "long_ball": "long ball"}.get(m["kind"], m["kind"])


def _count(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def _times(n, word="time"):
    return f"{n} {word}{'' if n == 1 else 's'}"


def _lower(text):
    return text[:1].lower() + text[1:]


OURS = {"their": "our", "them": "us", "they": "we"}


def _as(side, text):
    """A finding in the coach's voice. The report writes every team as "they"; about the
    coach's own team that reads wrong ("give away free kicks near their box")."""
    if side != "us":
        return text
    def swap(found):
        word = OURS[found.group(0).lower()]
        return word.capitalize() if found.group(0)[0].isupper() else word
    return re.sub(r"\b(?:their|them|they)\b", swap, text, flags=re.I)
