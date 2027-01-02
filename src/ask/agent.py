"""Optional: Claude answers the coach's question by looking things up.

Only used with the coach's own Anthropic key and only when the box is ticked. Claude gets
a short briefing, then asks for what it needs (the tools below run here, on this computer)
until it can answer. It sees the facts as text: no film and no pictures are sent.

    reply(question, history, facts, key, say) -> {"text", "drills", "by": "claude", "spent"}

Price: MAX_PRICE is a hard stop, worked out before every request from the most it could
cost. A question that gets there is finished with what was already looked up.
"""
import json

from src.ask import drills
from src.ask.facts import KINDS
from src.claude_api import ApiKeyProblem, plain_problems

MODEL = "claude-opus-5-6"
PRICE_IN, PRICE_OUT = 4.00, 20.00            # US$ per million tokens
CACHE_WRITE, CACHE_READ = 1.25, 0.05         # of PRICE_IN
MAX_PRICE = 0.50                             # US$ for one question, never more
MAX_STEPS = 7                                # requests for one question
MAX_OUT, MIN_OUT, FINAL_OUT = 8000, 1500, 4000   # tokens: most a request may write, least worth
                                             # asking for, and what is kept back for the answer
CHARS_PER_TOKEN = 2.2                        # on the safe side: plain text is nearer 3 to 4
HISTORY = 6                                  # earlier questions sent along
RESULT_LIMIT = 14000                         # characters of one lookup

RULES = """You are the assistant coach inside Sportive Scout, a soccer film analysis app. A head \
coach of a high school team asks you about the next game. "We/us" is the coach's own team, "they/them" \
is the opponent. Players are teenagers: keep training loads sensible, and never suggest anything \
meant to hurt or provoke someone.

What you know about these teams comes only from the briefing and the tools. General soccer knowledge \
(drills, tactics) is yours to use, but say when advice is general and not from their film.

Be honest about the film:
- `not_measured` lists what nobody knows. Say so plainly when the question depends on it, then give \
the best useful answer anyway. Never treat "not measured" as zero.
- "seen once" is a hint, "possible pattern" is 2 to 4 times, "strong pattern" is 5 or more.
- Players are known only by shirt numbers somebody marked. Never make up a name, a number or a \
position for a player. If none fit, say who can't be named yet and that numbers can be added on the \
Mark moments page.

Look things up before you answer: read the teams the question is about, and find the moments that \
prove your point.

Film marks look like [1@46:55]. Copy them exactly as the tools give them, right after the claim they \
support. The app turns them into buttons that play that moment. Never write a mark you weren't given.

When the coach asks for a drill, or a drill is the natural answer, call show_drill (at most 3 times). \
The app draws it under your answer, so don't repeat its details in the text. Build it from this \
opponent's own shape and habits.

Answer format: start with the answer in one or two sentences. Then short paragraphs or "- " bullets, \
with **bold** only for the key point. No headings, tables, links or emoji. Plain words, under 220 words."""

_SIDE = {"type": "string", "enum": ["us", "them"], "description": "us = the coach's team, them = the opponent"}
_SPOT = {"type": "array", "items": {"type": "number"}, "description": "[x, y], 0-100"}
TOOLS = [
    {"name": "read_team",
     "description": "Everything the film shows about one team: shapes, where they defend, strengths and "
                    "weaknesses with evidence and film marks, and what was not measured. Call this first "
                    "for each team the question touches.",
     "input_schema": {"type": "object", "properties": {"side": _SIDE}, "required": ["side"]}},
    {"name": "read_game",
     "description": "One film told in order: score, goals, numbers per half.",
     "input_schema": {"type": "object", "properties": {
         "film": {"type": "integer", "description": "The film number from the briefing"}}, "required": ["film"]}},
    {"name": "find_moments",
     "description": "Moments on film that fit, each with its film mark, minute and the coach's note. Use it to "
                    "find proof, a pattern, or clips to show the team. Leave a filter out to get everything.",
     "input_schema": {"type": "object", "properties": {
         "by": dict(_SIDE, description="Who did it"),
         "against": dict(_SIDE, description="Who it was done to"),
         "kind": {"type": "string", "enum": list(KINDS), "description": "shot includes goals"},
         "half": {"type": "integer", "enum": [1, 2]},
         "shirt": {"type": "string", "description": "A shirt number"}}}},
    {"name": "read_players",
     "description": "The shirt numbers of one team that somebody read on film, and what each did. Call this "
                    "for any question about a player, marking or double-teaming.",
     "input_schema": {"type": "object", "properties": {"side": _SIDE}, "required": ["side"]}},
    {"name": "read_game_plan",
     "description": "How the two teams match up: their weaknesses that suit us, their strengths that hit a "
                    "weak spot of ours, and what we should fix.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "show_drill",
     "description": "Draw one practice drill under the answer. The picture is a pitch with us attacking left "
                    "to right: x 0 = our goal line, 50 = halfway, 100 = their goal line; y 0 = our left "
                    "sideline, 100 = our right.",
     "input_schema": {"type": "object", "properties": {
         "name": {"type": "string"},
         "minutes": {"type": "integer"},
         "setup": {"type": "string", "description": "Space, players and equipment, in one or two sentences"},
         "how": {"type": "string", "description": "How it runs and how each side scores"},
         "point": {"type": "string", "description": "The one thing to shout"},
         "why": {"type": "string", "description": "What on film this answers, in under 12 words"},
         "players": {"type": "array", "description": "Everyone in the starting position, 4 to 22", "items": {
             "type": "object", "properties": {"team": {"type": "string", "enum": ["us", "them", "keeper"]},
                                              "x": {"type": "number"}, "y": {"type": "number"}},
             "required": ["team", "x", "y"]}},
         "moves": {"type": "array", "description": "Up to 8 arrows for the key passes and runs", "items": {
             "type": "object", "properties": {"kind": {"type": "string", "enum": ["pass", "run"]},
                                              "from": _SPOT, "to": _SPOT}, "required": ["kind", "from", "to"]}}},
         "required": ["name", "minutes", "setup", "how", "point", "why", "players"]}},
]


def briefing(facts):
    """Who is who and which films there are. Facts only; the rules are in RULES."""
    lines = [f"Our team (us): {facts.names['us']}. Opponent (them): {facts.names['them']}."]
    for i, tale in enumerate(facts.stories, 1):
        score = "{}-{}".format(*tale["final"]) if tale["final"] else "score not typed in"
        lines.append(f"Film {i}: {' vs '.join(tale['names'].values())}, {score}.")
    for side in ("us", "them"):
        gaps = facts.not_measured(side)
        if gaps:
            lines.append(f"Not measured for {facts.names[side]}: {' '.join(gaps)}")
    return "\n".join(lines)


def reply(question, history, facts, key, say=lambda text: None, client=None):
    """Answer one question. `history`: [(question, answer text)], oldest first.
    `say` gets a few words about what Claude is doing right now."""
    import anthropic
    client = client or anthropic.Anthropic(api_key=key.strip(), timeout=120, max_retries=1)
    system = f"{RULES}\n\nBriefing:\n{briefing(facts)}"
    # Earlier answers go along as plain text. Everything after that is only ever added to.
    messages = []
    for asked, answered in history[-HISTORY:]:
        messages += [{"role": "user", "content": asked}, {"role": "assistant", "content": answered}]
    messages.append({"role": "user", "content": question})
    made, spent, text = [], 0.0, ""
    say("Reading the report")
    for step in range(MAX_STEPS):
        # Keep enough back to still write an answer. When that no longer fits, answer now.
        left = MAX_PRICE - spent
        room = _room(system, messages, left - _price_out(FINAL_OUT) - _price_in(system, messages))
        last = step == MAX_STEPS - 1 or room < MIN_OUT
        if last:
            room = _room(system, messages, left)
            if room < MIN_OUT:
                break
        with plain_problems(anthropic):
            response = client.messages.create(
                model=MODEL, max_tokens=room, system=system, messages=messages, tools=TOOLS,
                tool_choice={"type": "none" if last else "auto"},
                output_config={"effort": "medium"}, cache_control={"type": "ephemeral"})
        spent += cost(response.usage)
        said = "\n\n".join(b.text for b in response.content if b.type == "text").strip()
        text = said or text
        if response.stop_reason != "tool_use":
            if response.stop_reason == "refusal":
                raise ApiKeyProblem("Claude didn't want to answer that one.")
            if response.stop_reason == "max_tokens" and said:
                text += "\n\n(The answer was cut short here.)"
            break
        messages.append({"role": "assistant", "content": response.content})
        results = []
        for block in response.content:
            if block.type == "tool_use":
                say(doing(block.name, block.input, facts))
                results.append(dict(run_tool(block.name, block.input, facts, made),
                                    type="tool_result", tool_use_id=block.id))
        messages.append({"role": "user", "content": results})
    if not text and not made:
        raise ApiKeyProblem("Claude ran out of room before it had an answer. Try a narrower question.")
    return {"text": text or "Here's what I'd run:", "drills": made, "by": "claude", "spent": round(spent, 4)}


# ---------- price ----------

def _price_out(tokens):
    return tokens * PRICE_OUT / 1e6


def _price_in(system, messages):
    """The most the next request can cost to read."""
    size = len(system) + len(json.dumps(TOOLS)) + len(json.dumps(messages, default=_plain))
    return size / CHARS_PER_TOKEN * PRICE_IN * CACHE_WRITE / 1e6


def _room(system, messages, money):
    """How many tokens the next request may write without going over `money`."""
    left = money - _price_in(system, messages)
    return max(0, min(MAX_OUT, int(left / PRICE_OUT * 1e6)))


def _plain(block):
    return block.model_dump() if hasattr(block, "model_dump") else vars(block)


def cost(usage):
    """US$ of one request, from Claude's own counts."""
    def n(key):
        return getattr(usage, key, 0) or 0
    return ((n("input_tokens") + n("cache_creation_input_tokens") * CACHE_WRITE
             + n("cache_read_input_tokens") * CACHE_READ) * PRICE_IN + n("output_tokens") * PRICE_OUT) / 1e6


# ---------- the tools ----------

def doing(name, given, facts):
    """What to show the coach while a lookup runs."""
    given = given if isinstance(given, dict) else {}
    who = facts.names.get(given.get("side") or given.get("by") or given.get("against"))
    return {"read_team": f"Reading up on {who}", "read_game": "Going through the game",
            "find_moments": "Finding moments on film", "read_players": f"Checking the players of {who}",
            "read_game_plan": "Comparing the two teams", "show_drill": "Drawing a drill"}.get(name, "Looking it up")


def run_tool(name, given, facts, made):
    """One lookup. A bad request comes back as an error Claude can read and fix."""
    try:
        found = _tool(name, given, facts, made)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as error:
        return {"content": f"That didn't work: {error}", "is_error": True}
    text = json.dumps(found, ensure_ascii=False)
    if len(text) > RESULT_LIMIT:
        text = text[:RESULT_LIMIT] + " ... (cut off: ask for less at once)"
    return {"content": text}


def _tool(name, given, facts, made):
    if name == "read_team":
        return facts.team(_one_of(given, "side", facts.names))
    if name == "read_game":
        number = int(given["film"])
        if not 1 <= number <= len(facts.stories):
            raise ValueError(f"there are films 1 to {len(facts.stories)}")
        return facts.game(number)
    if name == "find_moments":
        for key, allowed in (("by", facts.names), ("against", facts.names), ("kind", KINDS), ("half", (1, 2))):
            if given.get(key) is not None:
                _one_of(given, key, allowed)
        found = facts.find(side=given.get("by"), against=given.get("against"), kind=given.get("kind"),
                           half=given.get("half"), shirt=given.get("shirt"))
        return {"found": len(found), "moments": [facts.say(m) for m in found[:40]],
                **({} if found else {"note": "None are marked. That can mean nobody looked: see not_measured."})}
    if name == "read_players":
        side = _one_of(given, "side", facts.names)
        found = facts.players(side)
        return {"team": facts.names[side], "players": [
            {"shirt": s, "moments": [facts.say(m) for m in ms[:12]]} for s, ms in found],
            **({} if found else {"note": "No shirt numbers of this team have been marked on film."})}
    if name == "read_game_plan":
        plan = facts.plan()
        def short(f):
            return {"what": f["title"], "do": f["action"], "evidence": f["evidence"],
                    "film": [f"[{r}]" for r in f["refs"][:5]]}
        return {"when_we_attack": [dict(short(m["item"]), suits_our=m["matches"]) for m in plan["exploit"]],
                "when_we_defend": [dict(short(m["item"]), our_weak_spot=m["matches"]) for m in plan["counter"]],
                "fix_first": [f["title"] for f in plan["fix"]], "set_pieces": plan["set_pieces"]}
    if name == "show_drill":
        if len(made) >= 3:
            raise ValueError("three drills are already shown, which is the most")
        made.append(drills.clean(given))
        return {"shown": made[-1]["name"]}
    raise ValueError(f"there is no tool called {name}")


def _one_of(given, key, allowed):
    if given.get(key) not in allowed:
        raise ValueError(f"{key} must be one of {', '.join(map(str, allowed))}")
    return given[key]
