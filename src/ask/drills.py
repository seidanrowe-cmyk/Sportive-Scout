"""Practice drills for the chat. The plain ones come from the report (coach_summary.py);
the press drill is built from the shapes seen on film.

A drill: {name, minutes, setup, how, point, why, players, moves}. `players` and `moves` draw
it: players {team: us|them|keeper, x, y}, moves {from: [x, y], to: [x, y], kind: run|pass},
0-100 along and across the pitch, us attacking left to right.
"""
from src.coach_summary import FIX_DRILLS, USE_DRILLS


def drill(topic, use=False, why=""):
    """A ready-made drill. `use`: to take advantage of something; otherwise to cope with it."""
    found = (USE_DRILLS if use else FIX_DRILLS).get(topic) or FIX_DRILLS.get(topic) or USE_DRILLS.get(topic)
    return dict(found, why=why) if found else None


def lines_of(shape):
    """ "4-2-3-1" -> [4, 2, 3, 1], or [] when there is no clear shape."""
    parts = str(shape or "").split("-")
    return [int(n) for n in parts] if len(parts) >= 3 and all(n.isdigit() for n in parts) else []


def _across(n, low=12, high=88):
    """n spots spread evenly across the pitch."""
    return [50.0] if n == 1 else [low + i * (high - low) / (n - 1) for i in range(n)]


def press_drill(their_shape, our_shape, block=None):
    """Play out against a press lined up the way the opponent defends."""
    theirs, ours = lines_of(their_shape), lines_of(our_shape)
    front, behind = (theirs[-1], theirs[-2]) if theirs else (2, 2)
    total = min(6, max(4, front + 2))
    behind = min(behind, total - front)
    back = ours[0] if ours and ours[0] in (3, 4, 5) else 4
    start = {"high": "at the edge of our box", "low": "just behind halfway"}.get(block, "ten steps inside our half")
    shape = f"{front} up front and {behind} behind them" + (f", like their {their_shape}" if theirs else "")
    us = [{"team": "keeper", "x": 4, "y": 50}]
    us += [{"team": "us", "x": 17, "y": y} for y in _across(back)]
    us += [{"team": "us", "x": 33, "y": y} for y in (36, 64)]
    them = [{"team": "them", "x": 25, "y": y} for y in _across(front, 34, 66)]
    them += [{"team": "them", "x": 41, "y": y} for y in _across(behind, 24, 76)]
    wide = us[1]
    return {"name": "Play through their press" if theirs else "Play out under pressure", "minutes": 20,
            "setup": f"Half the pitch. Keeper, {back} defenders and 2 midfielders against {total} "
                     f"pressers in bibs: {shape}.",
            "how": f"Pressers start {start}. Walk through it for 3 minutes, then 4 rounds of 3 minutes "
                   "live with a minute's rest. We score by passing or dribbling over halfway. If they "
                   "win it they have 6 seconds to score, just like in the game.",
            "point": "Look before the ball comes. When two of them jump to one side, get it to the "
                     "other side in three passes.",
            "why": "Copies how they line up without the ball" if theirs else
                   "A general version, because their shape without the ball isn't clear on film",
            "players": us + them,
            "moves": [{"from": [4, 50], "to": [17, wide["y"]], "kind": "pass"},
                      {"from": [17, wide["y"]], "to": [33, 36], "kind": "pass"},
                      {"from": [25, them[0]["y"]], "to": [18, wide["y"] + 7], "kind": "run"}]}


def clean(given):
    """A drill Claude wrote, checked and trimmed to what the app can show. Raises ValueError
    with a reason Claude can act on."""
    out = {}
    for key, longest in (("name", 80), ("setup", 500), ("how", 700), ("point", 300), ("why", 160)):
        if not isinstance(given.get(key), str) or not given[key].strip():
            raise ValueError(f"{key} is missing")
        out[key] = given[key].strip()[:longest]
    out["minutes"] = min(60, max(1, int(given.get("minutes") or 15)))
    out["players"] = [{"team": p["team"], "x": _spot(p["x"]), "y": _spot(p["y"])}
                      for p in (given.get("players") or [])[:24] if p.get("team") in ("us", "them", "keeper")]
    if len(out["players"]) < 2:
        raise ValueError("players needs everyone's starting spot")
    out["moves"] = [{"kind": m["kind"], "from": [_spot(v) for v in m["from"]], "to": [_spot(v) for v in m["to"]]}
                    for m in (given.get("moves") or [])[:8]
                    if m.get("kind") in ("pass", "run") and len(m.get("from") or []) == len(m.get("to") or []) == 2]
    return out


def _spot(v):
    return min(100.0, max(0.0, float(v)))
