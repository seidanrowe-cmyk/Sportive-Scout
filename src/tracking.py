"""Free automatic analysis: turns video frames into moment-log entries.

For each frame (no AI service, runs on the computer):
  1. `observe`: find players and the ball (src/detector.py), measure the grass,
     the lean of the pitch lines and each player's shirt color. Saved, so a
     stopped analysis picks up where it left off.
  2. After all frames: learn where this film's camera stands from the painted
     lines (src/camera.py; src/pitch.py is the rougher fallback) and the two
     kits (src/teams.py) from every frame at once.
  3. `frame_entry`: one log entry per frame, in the same format Claude used to
     write by hand (see src/analyzer.py): ball zone and spot, possession,
     the analyzed team's shape and block, and player positions with labels.
  4. `add_events`: turnovers (the ball changes team and stays there) and
     presses (3+ defenders close to the ball in the other team's half).

What it can NOT see reliably: shots, crosses, set pieces, who scored, shirt
numbers. Shots and goals come from the goals typed in when adding a game, or
from the optional Claude close look (src/claude_api.py).

Every position here is "screen" style, 0-100: x from the left goal to the
right goal as the camera shows the pitch, y from the far touchline (top) to
the near touchline (bottom). src/analyzer.py flips it per half.
"""
import numpy as np

from src import ball, camera, pitch, teams

CLOSE_UP_HEIGHT = 0.22       # median player taller than this share of the frame = close-up
MIN_PLAYERS_WIDE = 6         # fewer players on the grass than this = not a wide view
BALL_REACH_M = 4.0           # player this close to the ball has it
PRESS_RADIUS_M = 10.0        # defenders this close to the ball count as pressing
PRESS_MIN_PLAYERS = 3
FORMATION_MIN_PLAYERS = 8    # outfield players of the team needed to read its shape


# ---------- 1. one frame ----------

def observe(frame, detector, seconds):
    """Everything measured in one frame, as plain numbers (saved to disk)."""
    h, w = frame.shape[:2]
    mask, scale = pitch.grass_mask(frame)
    grass_rgb = teams.grass_color(frame, mask, scale)
    found = detector.detect(frame, mask)
    touchline = pitch.touchline_fit(mask, scale)
    far_line, near_line = pitch.touchlines(frame, mask, touchline)
    persons = []
    for box in found["persons"]:
        feet_x, feet_y = box[0] + box[2] / 2, box[1] + box[3]
        if not pitch.on_grass(mask, scale, feet_x, feet_y):
            continue                                 # crowd, stands
        persons.append([round(v, 1) for v in box[:4]] + [round(box[4], 2),
                                                          teams.shirt_rgb(frame, box, grass_rgb)])
    balls = [[round(v, 1) for v in b[:4]] + [round(b[4], 2)] for b in found["balls"]
             if pitch.on_grass(mask, scale, b[0] + b[2] / 2, b[1] + b[3] / 2)]
    balls += [[round(v, 1) for v in b] for b in ball.find(frame, mask, persons)]
    halfway = pitch.halfway_line(frame, mask)
    return {
        "seconds": round(seconds, 1), "w": w, "h": h,
        "grass": round(float(mask.mean()), 3),
        "lean": pitch.lean_angle(frame, mask),
        "touchline": [round(v, 5) for v in touchline] if touchline else None,
        "halfway": [round(v, 1) for v in halfway] if halfway else None,
        "far_line": [round(v, 5) for v in far_line] if far_line else None,
        "near_line": [round(v, 5) for v in near_line] if near_line else None,
        "bottom_grass": round(float(mask[-3:].mean()), 2),   # 1.0 = touchline off the bottom
        "lines": camera.line_points(frame, mask, found["persons"]),
        "persons": persons, "balls": balls,
    }


LINE_BORROW_SECONDS = 12     # a touchline hidden in one frame is borrowed from a frame this close


def clean_observations(observations):
    """Leave out people who are not on the pitch: outside a touchline (bench,
    stewards, ball kids) or standing on the ad boards behind the far touchline.
    When the near touchline is hidden in a frame (a bench roof in front of it;
    not when the grass simply runs off the bottom of the picture), the line
    from the nearest frame within LINE_BORROW_SECONDS is used. Returns
    new observations; the saved ones are not changed."""
    seen = [o for o in observations if o.get("near_line")]
    out = []
    for obs in observations:
        if obs.get("view"):
            out.append(_only_on_pitch(obs))
            continue
        near = obs.get("near_line")
        if near is None and seen and obs.get("bottom_grass", 1.0) < 0.5:
            other = min(seen, key=lambda o: abs(o["seconds"] - obs["seconds"]))
            if abs(other["seconds"] - obs["seconds"]) <= LINE_BORROW_SECONDS:
                near = other["near_line"]
        top = obs.get("touchline")
        keep = [p for p in obs["persons"]
                if not pitch.off_pitch(p, obs.get("far_line"), near)
                and not (top and _on_the_boards(p, top))]
        out.append(dict(obs, persons=keep))
    return out


EDGE_M = 1.5                 # meters outside the lines that still count (throw-ins, corners)


def _only_on_pitch(obs):
    """Drop people and balls outside the painted lines, when the camera's view is known."""
    length, width = obs["place"][3:]

    def inside(boxes, bottom):
        if not boxes:
            return []
        spots = camera.to_meters([(b[0] + b[2] / 2, b[1] + b[3] * bottom) for b in boxes],
                                 obs["view"], obs["place"], (obs["w"], obs["h"]))
        return [b for b, (x, y) in zip(boxes, spots)
                if -EDGE_M <= x <= length + EDGE_M and -EDGE_M <= y <= width + EDGE_M]
    return dict(obs, persons=inside(obs["persons"], 1.0), balls=inside(obs["balls"], 1.0))


def _on_the_boards(box, top):
    """Feet at (or above) the grass's top edge: an ad board picture, not a player."""
    x, y, w, h = box[:4]
    feet_x, feet_y = x + w / 2, y + h
    return feet_y < top[0] * feet_x + top[1] + 0.2 * h


# ---------- 2. what is learned from the whole film ----------

class FilmModel:
    """Camera depth + team colors, learned from all observations of one film."""

    def __init__(self, observations, game):
        self.meters_per_degree = pitch.calibrate([o["lean"] for o in observations if is_wide(o)])
        shirts = [p[5] for o in observations if is_wide(o) for p in o["persons"] if p[5]]
        kits = game.get("kit_colors") or {}
        self.teams = (teams.TeamModel(shirts, kits.get("analyzed_team"), kits.get("other_team"))
                      if len(shirts) >= 20 else None)


def is_wide(obs):
    """A wide shot of play (not a close-up, replay graphic or crowd shot)."""
    persons = obs["persons"]
    lines_seen = len(obs.get("lines") or []) >= 80
    if (obs["touchline"] is None and not lines_seen) or len(persons) < MIN_PLAYERS_WIDE:
        return False
    return float(np.median([p[3] for p in persons])) < CLOSE_UP_HEIGHT * obs["h"]


# ---------- 3. one log entry ----------

def frame_entry(obs, model, timestamp, analyzed_attacks="right"):
    """Raw log entry (src/analyzer.py format) for one observation.

    `analyzed_attacks`: screen side the analyzed team attacks at this moment
    (needed only to give players position labels like LB / ST).
    """
    entry = {"timestamp": timestamp, "view": "wide" if is_wide(obs) else "other",
             "possession": "contested", "events": [], "confidence": 0.2,
             "note": "automatic tracking"}
    if entry["view"] != "wide" or model.teams is None:
        return entry

    fit = pitch.scale_fit([p[:4] for p in obs["persons"]])
    spot, aim = find_spotter(obs, model, fit)
    if fit is None or spot is None:
        return entry
    players = [pl for pl in people(obs, model, spot, fit, analyzed_attacks)
               if pl["role"] != "referee"]

    ball, ball_found = _ball_spot(obs, spot, aim, players)
    possession = _possession(obs, players) if ball_found else None
    entry.update({
        "possession": possession or "contested",
        "ball_xy_screen": [round(v, 1) for v in ball],
        "ball_screen": zone_of(*ball),
        "confidence": round(0.45 + (0.2 if ball_found else 0) + (0.1 if possession else 0), 2),
        "note": "automatic tracking" + ("" if ball_found else "; ball not seen, camera aim used"),
    })
    entry["_players"] = players                    # used by add_events, removed before saving
    entry["_ball_found"] = ball_found

    outfield = [pl for pl in players if pl["role"] == "player"]    # shapes leave out keepers
    mine = [pl for pl in outfield if pl["team"] == "analyzed_team"]
    theirs = [pl for pl in outfield if pl["team"] == "other_team"]
    labelled = label_positions([pl["xy"] for pl in mine], analyzed_attacks)
    if labelled:
        entry["analyzed_team_positions"] = labelled["positions"]
        entry["analyzed_team_shape"] = labelled["shape"]
    other_side = "left" if analyzed_attacks == "right" else "right"
    labelled_other = label_positions([pl["xy"] for pl in theirs], other_side)
    if labelled_other:
        entry["other_team_positions"] = labelled_other["positions"]
        entry["other_team_shape"] = labelled_other["shape"]
    entry["analyzed_team_block"] = block_of([pl["xy"] for pl in mine], analyzed_attacks)
    entry["other_team_block"] = block_of([pl["xy"] for pl in theirs], other_side)
    return entry


GOAL_AREA_X = 17             # odd shirt this close (0-100) to a goal end = its goalkeeper


def people(obs, model, spot, fit, analyzed_attacks="right"):
    """Everyone on the pitch in one frame: team, role and pitch spot.

    Each is {"team": "analyzed_team"/"other_team"/None, "role": "player"/
    "goalkeeper"/"referee", "xy", "ppm", "feet", "box"}. An odd shirt (not
    either team's kit) near a goal end is that end's goalkeeper; anywhere else
    it is a referee. `spot` may be None (pitch spot unknown): then odd shirts
    are all called referees.
    """
    labels = model.teams.label_frame([p[5] for p in obs["persons"]])
    defends_left = "analyzed_team" if analyzed_attacks == "right" else "other_team"
    defends_right = "other_team" if defends_left == "analyzed_team" else "analyzed_team"
    out = []
    for p, label in zip(obs["persons"], labels):
        feet = (p[0] + p[2] / 2, p[1] + p[3])
        xy = list(spot(*feet)) if spot else None
        role, team = "player", label
        if label in ("odd", None):
            role, team = "referee", None
            if xy and xy[0] < GOAL_AREA_X:
                role, team = "goalkeeper", defends_left
            elif xy and xy[0] > 100 - GOAL_AREA_X:
                role, team = "goalkeeper", defends_right
        out.append({"team": team, "role": role, "xy": xy, "box": p[:4], "feet": feet,
                    "ppm": pitch.ppm_at(fit, feet[1]) if fit else None})
    return out


def find_spotter(obs, model, fit):
    """(function: screen pixel -> pitch spot, pitch x in meters the camera looks at).
    Uses the painted lines (src/camera.py) when this film's lines can be followed; a
    picture where they can't is skipped then, rather than guessed. Films without
    usable lines fall back to the rougher way (src/pitch.py). (None, None) = unknown."""
    if obs.get("place"):
        if not obs.get("view"):
            return None, None
        size, length, width = (obs["w"], obs["h"]), obs["place"][3], obs["place"][4]

        def spot(x, y):
            mx, my = camera.to_meters((x, y), obs["view"], obs["place"], size)[0]
            return (float(np.clip(100 * np.nan_to_num(mx) / length, 0, 100)),
                    float(np.clip(100 * np.nan_to_num(my) / width, 0, 100)))
        return spot, spot(obs["w"] / 2, obs["h"] / 2)[0] * pitch.PITCH_LENGTH_M / 100
    aim = camera_aim(obs, model, fit) if fit else None
    return (_spotter(obs, fit, aim), aim) if aim is not None else (None, None)


def camera_aim(obs, model, fit):
    """Pitch x (m) at the middle of the screen: from the halfway line when it is
    on screen (most exact), else from the lean of the pitch lines."""
    if obs.get("halfway"):
        return pitch.aim_from_halfway(obs["halfway"], fit, obs["w"], obs["h"])
    return pitch.camera_aim(obs["lean"], model.meters_per_degree)


def _spotter(obs, fit, aim):
    """A function: screen pixel -> pitch spot (0-100, 0-100) for this frame."""
    touchline = obs["touchline"]

    def spot(x, y):
        return pitch.to_pitch(x, y, obs["w"], touchline, fit, aim)
    return spot


def _ball_spot(obs, spot, aim, players):
    """Ball spot and whether the ball itself was seen.

    Without a ball, the camera's aim stands in for it (broadcast cameras keep
    the ball near the middle of the screen); its depth is the middle of the
    players near the screen's center.
    """
    if obs["balls"]:
        b = max(obs["balls"], key=lambda b: b[4])
        return spot(b[0] + b[2] / 2, b[1] + b[3] / 2), True
    x = 100 * aim / pitch.PITCH_LENGTH_M
    near = [pl["xy"][1] for pl in players if abs(pl["xy"][0] - x) < 15] or \
           [pl["xy"][1] for pl in players]
    return (x, float(np.median(near)) if near else 50.0), False


def _possession(obs, players):
    """Team of the player closest to the ball, if close enough (in pixels -> m)."""
    b = max(obs["balls"], key=lambda b: b[4])
    bx, by = b[0] + b[2] / 2, b[1] + b[3]
    if obs.get("view"):
        size = (obs["w"], obs["h"])
        ground = camera.to_meters([(bx, by)] + [pl["feet"] for pl in players],
                                  obs["view"], obs["place"], size)
        away = np.hypot(*(ground[1:] - ground[0]).T)
    else:                                                   # depth looks squashed: x2
        away = [np.hypot(pl["feet"][0] - bx, (pl["feet"][1] - by) * 2) / pl["ppm"]
                for pl in players]
    best = None
    for pl, meters in zip(players, away):
        if pl["team"] is None:
            continue
        if meters <= BALL_REACH_M and (best is None or meters < best[0]):
            best = (meters, pl["team"])
    return best[1] if best else None


def zone_of(x, y):
    """0-100 spot -> [column 1-6, row 1-4] (the analyzer's 6 x 4 grid)."""
    return [min(6, int(x / (100 / 6)) + 1), min(4, int(y / 25) + 1)]


# ---------- shape, block and position labels ----------

LINE_LABELS = {
    "def": {1: ["CB"], 2: ["LCB", "RCB"], 3: ["LCB", "CB", "RCB"], 4: ["LB", "LCB", "RCB", "RB"],
            5: ["LWB", "LCB", "CB", "RCB", "RWB"]},
    "mid": {1: ["DM"], 2: ["LCM", "RCM"], 3: ["LCM", "CM", "RCM"], 4: ["LM", "LCM", "RCM", "RM"],
            5: ["LM", "LCM", "CM", "RCM", "RM"]},
    "att": {1: ["ST"], 2: ["LS", "RS"], 3: ["LW", "ST", "RW"], 4: ["LW", "LS", "RS", "RW"]},
}


def to_team_view(xy, attacks):
    """Screen spot -> spot as the team sees it (x=100 the goal it attacks,
    y=0 its left touchline). Facing right, its left is the top of the screen."""
    x, y = xy
    return (x, y) if attacks == "right" else (100 - x, 100 - y)


def label_positions(spots, attacks):
    """Give each outfield player a position label from where they stand.

    Needs FORMATION_MIN_PLAYERS of the team in view (the goalkeeper's kit is
    different, so he is not among them). Players are split into a back,
    middle and front line by the biggest gaps front-to-back, then named left
    to right. Returns {"positions": [{"pos", "xy_screen"}], "shape": "4-3-3"}
    (shape only when all 10 are in view) or None.
    """
    if len(spots) < FORMATION_MIN_PLAYERS:
        return None
    view = [to_team_view(s, attacks) for s in spots]
    order = sorted(range(len(view)), key=lambda i: view[i][0])
    xs = [view[i][0] for i in order]
    gaps = sorted(range(1, len(xs)), key=lambda i: xs[i] - xs[i - 1], reverse=True)
    cuts = sorted(gaps[:2])
    lines = [order[:cuts[0]], order[cuts[0]:cuts[1]], order[cuts[1]:]]
    if any(len(line) > 5 for line in lines[:2]) or len(lines[2]) > 4:
        return None                                      # not a readable shape
    out = []
    for name, line in zip(("def", "mid", "att"), lines):
        labels = LINE_LABELS[name].get(len(line))
        if not labels:
            return None
        for i, label in zip(sorted(line, key=lambda i: view[i][1]), labels):
            out.append({"pos": label, "xy_screen": [round(v, 1) for v in spots[i]]})
    shape = "-".join(str(len(l)) for l in lines) if len(spots) == 10 else None
    return {"positions": out, "shape": shape}


def block_of(spots, attacks):
    """low / mid / high: how far up the pitch the team's back line stands
    (the average of its 4 deepest outfield players), or None with too few."""
    if len(spots) < 6:
        return None
    xs = sorted(to_team_view(s, attacks)[0] for s in spots)
    back = float(np.mean(xs[:4]))
    return "low" if back < 25 else "mid" if back < 42 else "high"


# ---------- 4. events across frames ----------

def add_events(entries, max_gap=12):
    """Add turnovers and presses, then drop the helper fields.

    Turnover: possession goes from one team to the other and the new team
    still has it in the next frame with a known owner (filters out a ball
    that just bounced off someone). Logged on the frame where it changed,
    with `team` = the team that LOST the ball.
    """
    known = [e for e in entries if e["possession"] in ("analyzed_team", "other_team")]
    for prev, cur, nxt in zip(known, known[1:], known[2:] + [None]):
        if cur["possession"] == prev["possession"]:
            continue
        if cur["_seconds"] - prev["_seconds"] > max_gap:
            continue
        if nxt is not None and nxt["possession"] != cur["possession"]:
            continue
        cur["events"].append({"type": "turnover", "team": prev["possession"]})
    for e in entries:
        press = _press_team(e)
        if press:
            e["events"].append({"type": "press", "team": press})
        for key in ("_players", "_ball_found", "_seconds", "_attacks"):
            e.pop(key, None)
    return entries


def _press_team(e):
    """The team pressing in this frame, or None.

    Pressing = 3+ players of the team WITHOUT the ball within 10 m of it, in
    the half that team attacks (pressing high, not defending its own box).
    """
    if e["possession"] not in ("analyzed_team", "other_team") or not e.get("_ball_found"):
        return None
    defending = "other_team" if e["possession"] == "analyzed_team" else "analyzed_team"
    bx, by = e["ball_xy_screen"]
    near = 0
    for pl in e["_players"]:
        if pl["team"] != defending:
            continue
        dx = (pl["xy"][0] - bx) * pitch.PITCH_LENGTH_M / 100
        dy = (pl["xy"][1] - by) * pitch.PITCH_WIDTH_M / 100
        near += np.hypot(dx, dy) <= PRESS_RADIUS_M
    attacks = e.get("_attacks", "right")
    if defending == "other_team":
        attacks = "left" if attacks == "right" else "right"
    ball_x_for_defenders = bx if attacks == "right" else 100 - bx
    return defending if near >= PRESS_MIN_PLAYERS and ball_x_for_defenders > 50 else None
