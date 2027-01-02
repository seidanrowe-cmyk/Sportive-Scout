"""Optional deeper look: the app sends key-moment pictures to Claude itself.

Only used when the coach pastes an Anthropic API key in the app's settings.
Without a key everything else still works (free tracking, src/auto_analysis.py).

What Claude adds that free tracking can't see: shots (with outcome, the
shooter's position and how the chance was built), crosses, set pieces, long
balls and counters at the key moments (goals, the coach's own times, loud
crowd moments, replays and the coach's focus areas).

`ApiAnalyzer` is the `Analyzer` from src/analyzer.py, so its answers are saved
exactly like the hand-written logs were. Pictures are the Pass 2 grids from
src/extract.py (frames from one moment combined into one image, each labeled
with its video time).

Cost: about 2,000-3,000 words' worth of tokens per moment. See
`estimate_cost`; the app shows it before anything is sent.
"""
import base64
import json
import re
from contextlib import contextmanager

from src import config
from src.analyzer import Analyzer

MODEL = "claude-opus-5-5"
PRICE_IN_PER_M = 4.00          # US$ per million input tokens (Claude Opus 5.5)
PRICE_OUT_PER_M = 20.00        # US$ per million output tokens
TOKENS_PER_GRID = 2000         # a ~1600 x 900 grid image
TOKENS_PROMPT = 2500           # the instructions below
TOKENS_OUT_PER_MOMENT = 3000   # the answer, including thinking

INSTRUCTIONS = """You are a soccer video analyst. You get grid images: each cell is one
frame of broadcast film, labeled in yellow with `video time | half game-minute`.
All the cells of one request are one key moment, a few seconds apart, in time order.

Write one JSON entry per cell, in SCREEN coordinates (as seen in the picture):
{
  "timestamp": "12:34",              // exactly the video time on the cell label
  "view": "wide",                    // wide | close | replay | other
  "possession": "analyzed_team",     // analyzed_team | other_team | contested | dead_ball
  "ball_screen": [col, row],         // 6 x 4 grid over the PITCH as the camera shows it:
                                     //   col 1-6 left goal -> right goal, row 1-4 far -> near touchline
  "ball_xy_screen": [x, y],          // optional, 0-100 the same way, for shot spots
  "events": [ ... ],                 // see below; log each event ONCE, on the cell where it happens
  "players": [],                     // shirt numbers you can READ clearly, else leave empty
  "confidence": 0.6,                 // 0-1, lower it when unsure
  "note": "short plain description"
}
Events (each a JSON object):
  {"type": "shot", "team": "analyzed_team"|"other_team",
   "outcome": "goal"|"on_target"|"off_target"|"blocked",
   "position": "ST"|"LW"|"RW"|"CAM"|"CM"|"DM"|"LB"|"RB"|"CB"|... (where the shooter plays),
   "build_up": "wide"|"central"|"counter"|"set_piece"|"long_ball"|"press"}
  {"type": "set_piece", "team": ..., "subtype": "corner"|"free_kick"|"throw_in"|"penalty"}
  {"type": "turnover", "team": <the team that LOST the ball>}
  {"type": "cross"|"long_ball"|"counter"|"press"|"tackle"|"interception", "team": ...}
Rules: never invent what you can't see; a replay or close-up is view "replay"/"close"
and gets no ball_screen; never guess a shirt number.
Reply with ONLY a JSON object: {"entries": [ ... one per cell ... ]}"""


class ApiKeyProblem(RuntimeError):
    """The key is missing or was refused; the message says so in plain words."""


@contextmanager
def plain_problems(a, kept=""):
    """Turn the API's errors into ApiKeyProblem with words a coach can act on.
    `a`: the anthropic module. `kept`: what isn't lost, added where it helps."""
    kept = f"; {kept}" if kept else ""
    try:
        yield
    except a.AuthenticationError as error:
        raise ApiKeyProblem("Claude didn't accept the API key. Check it was copied "
                            "whole (it starts with sk-ant-).") from error
    except a.PermissionDeniedError as error:
        raise ApiKeyProblem("That API key isn't allowed to use Claude. Check the "
                            "account at console.anthropic.com.") from error
    except a.RateLimitError as error:
        raise ApiKeyProblem("Claude is busy or the account hit its limit. Wait a few "
                            f"minutes and press the button again{kept}.") from error
    except a.APIConnectionError as error:
        raise ApiKeyProblem("Couldn't reach Claude. Check the internet connection.") from error
    except a.APIStatusError as error:
        if "credit" in str(error).lower():
            raise ApiKeyProblem("The Anthropic account is out of credit. Add some at "
                                "console.anthropic.com, then try again.") from error
        raise ApiKeyProblem(f"Claude returned an error ({error.status_code}). Try again "
                            f"later{kept}.") from error


def estimate_cost(n_grids, n_moments):
    """Rough US$ for sending `n_grids` grid images over `n_moments` requests."""
    tokens_in = n_grids * TOKENS_PER_GRID + n_moments * TOKENS_PROMPT
    tokens_out = n_moments * TOKENS_OUT_PER_MOMENT
    return tokens_in / 1e6 * PRICE_IN_PER_M + tokens_out / 1e6 * PRICE_OUT_PER_M


def game_context(game, batch):
    """The facts Claude needs: who is who, kit colors, attacking side per half."""
    from src.config import attacking_direction
    kits = game.get("kit_colors") or {}
    cells = [c for g in batch["grids"] for c in g["cells"]]
    lines = [
        f"Analyzed team: {game.get('analyzed_team_name')} wearing {kits.get('analyzed_team')}.",
        f"Other team: {game.get('other_team_name')} wearing {kits.get('other_team')}.",
        f"The analyzed team attacks the {attacking_direction(game, 1).upper()} side of the "
        f"screen in the 1st half and the {attacking_direction(game, 2).upper()} side in the 2nd.",
        "Why this moment was picked: " + ", ".join(batch.get("why", [])) + ".",
        f"There are {len(batch['grids'])} grid image(s) with {len(cells)} cells. Cell times, "
        "in order: " + ", ".join(c["timestamp"] for c in cells) + ".",
    ]
    return "\n".join(lines)


def parse_entries(text):
    """Pull the entries list out of Claude's reply (tolerates ``` fences)."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    entries = data.get("entries", []) if isinstance(data, dict) else []
    return [e for e in entries if isinstance(e, dict) and "timestamp" in e]


def clean_entries(entries, valid_times):
    """Keep entries for real cells; drop events or fields the log can't use."""
    out = []
    for e in entries:
        if e.get("timestamp") not in valid_times:
            continue
        e = dict(e)
        e["events"] = [ev for ev in e.get("events", [])
                       if isinstance(ev, (str, dict)) and
                       not (isinstance(ev, dict) and ev.get("type") == "turnover"
                            and ev.get("team") not in ("analyzed_team", "other_team"))]
        bs = e.get("ball_screen")
        if not (isinstance(bs, list) and len(bs) == 2 and 1 <= bs[0] <= 6 and 1 <= bs[1] <= 4):
            e.pop("ball_screen", None)
        xy = e.get("ball_xy_screen")
        if not (isinstance(xy, list) and len(xy) == 2 and all(0 <= v <= 100 for v in xy)):
            e.pop("ball_xy_screen", None)
        e.pop("analyzed_team_positions", None)
        e.pop("other_team_positions", None)
        out.append(e)
    return out


class ApiAnalyzer(Analyzer):
    """Sends one batch's grid images to Claude and returns its entries."""

    def __init__(self, api_key, model=MODEL):
        if not api_key or not api_key.strip():
            raise ApiKeyProblem("No API key yet. Paste one on the Settings page.")
        try:
            import anthropic
        except ImportError as error:
            raise ApiKeyProblem("A part of the app is missing (anthropic). Run "
                                "`pip install -r requirements.txt`, then restart.") from error
        self.anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=api_key.strip())
        self.model = model
        self.usage = {"input_tokens": 0, "output_tokens": 0,
                      "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        self.declined = 0        # moments Claude wouldn't look at (safety check)
        self.unreadable = 0      # answers that came back cut off or not as JSON

    def analyze_batch(self, game, pass_no, batch):
        content = []
        for grid in batch["grids"]:
            data = (config.ROOT / grid["grid"]).read_bytes()
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/jpeg",
                "data": base64.standard_b64encode(data).decode()}})
        content.append({"type": "text", "text": game_context(game, batch)})
        response = self._send(content)
        if response.stop_reason == "refusal":
            # Claude (and the fallback model) declined this moment. Skip it and go on;
            # the free tracking analysis still covers this part of the game.
            self.declined += 1
            return []
        text = "".join(b.text for b in response.content if b.type == "text")
        valid = {c["timestamp"] for g in batch["grids"] for c in g["cells"]}
        entries = parse_entries(text)
        if not entries:
            self.unreadable += 1
        return clean_entries(entries, valid)

    def _send(self, content):
        with plain_problems(self.anthropic, "finished moments are kept"):
            with self.client.beta.messages.stream(
                model=self.model,
                max_tokens=32000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",          # if a request is declined, another model retries it
                output_config={"effort": "medium"},
                # The instructions are the same for every moment, so cache them:
                # repeat reads of a cached prompt cost a tenth of the normal price.
                system=[{"type": "text", "text": INSTRUCTIONS,
                         "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": content}],
            ) as stream:
                response = stream.get_final_message()
        u = response.usage
        self.usage["input_tokens"] += u.input_tokens
        self.usage["output_tokens"] += u.output_tokens
        self.usage["cache_read_input_tokens"] += getattr(u, "cache_read_input_tokens", 0) or 0
        self.usage["cache_creation_input_tokens"] += getattr(u, "cache_creation_input_tokens", 0) or 0
        return response

    def spent(self):
        """US$ spent so far by this analyzer (from Claude's own token counts)."""
        u = self.usage
        return (u["input_tokens"] / 1e6 * PRICE_IN_PER_M
                + u["cache_creation_input_tokens"] / 1e6 * PRICE_IN_PER_M * 1.25
                + u["cache_read_input_tokens"] / 1e6 * PRICE_IN_PER_M * 0.10
                + u["output_tokens"] / 1e6 * PRICE_OUT_PER_M)
