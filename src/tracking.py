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
PRESS_CLOSEST_M = 4.0         # and one of them this close to the ball, or nobody is pressing it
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
FAR_EDGE_M = 0.3             # the far side is strict: benches stand right behind that line


def _only_on_pitch(obs):
    """Drop people and balls outside the painted lines, when the camera's view is known."""
    length, width = obs["place"][3:]

    def inside(boxes, bottom):
        if not boxes:
            return []
        spots = camera.to_meters([(b[0] + b[2] / 2, b[1] + b[3] * bottom) for b in boxes],
                                 obs["view"], obs["place"], (obs["w"], obs["h"]))
        return [b for b, (x, y) in zip(boxes, spots)
                if -EDGE_M <= x <= length + EDGE_M and FAR_EDGE_M <= y <= width + EDGE_M]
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


def where_they_stood(entry):
    """Everybody seen in one moment, goalkeepers too: {team: [[x, y]]}, each team as it
    attacks (its own goal at 0). Unlike the labelled positions, which wait for a nearly
    complete team, this is there for every wide moment. Used to spot kickoffs and crowds."""
    sides = {"analyzed_team": entry["_attacks"]}
    sides["other_team"] = "left" if entry["_attacks"] == "right" else "right"
    return {team: [[round(v) for v in to_team_view(p["xy"], side)]
                   for p in entry.get("_players") or [] if p["team"] == team]
            for team, side in sides.items()}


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
    if spot:
        _name_keeper(out, defends_left, lambda x: x)
        _name_keeper(out, defends_right, lambda x: 100 - x)
    return out


KEEPER_ALONE = 5             # a keeper stands this much (0-100) behind the last defender


def _name_keeper(everyone, team, from_goal):
    """Keepers often wear a color close to one of the kits. When no one was called this
    end's keeper yet, it is whoever stands alone in front of the goal, behind the defense."""
    if any(p["role"] == "goalkeeper" and p["team"] == team for p in everyone):
        return
    near = sorted((p for p in everyone if p["role"] == "player"), key=lambda p: from_goal(p["xy"][0]))
    if len(near) < 2:
        return
    last, x, y = near[0], from_goal(near[0]["xy"][0]), near[0]["xy"][1]
    if x < GOAL_AREA_X and 25 < y < 75 and from_goal(near[1]["xy"][0]) - x >= KEEPER_ALONE:
        last["role"], last["team"] = "goalkeeper", team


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
LINE_SIZES = {"def": range(3, 6), "mid": range(2, 6), "att": range(1, 4)}   # lines teams play in


def to_team_view(xy, attacks):
    """Screen spot -> spot as the team sees it (x=100 the goal it attacks,
    y=0 its left touchline). Facing right, its left is the top of the screen."""
    x, y = xy
    return (x, y) if attacks == "right" else (100 - x, 100 - y)


SAME_SPOT = (1.5, 2.5)       # two boxes of one team this close (0-100) are one player seen twice
OWN_BOX_X = 20               # the last of 11 standing this near their own goal is the keeper


def outfield_ten(spots, attacks):
    """A team's outfield players, cleaned up: a player boxed twice counts once, and
    when 11 are left the one in front of their own goal is the keeper."""
    kept = []
    for s in spots:
        if not any(abs(s[0] - k[0]) < SAME_SPOT[0] and abs(s[1] - k[1]) < SAME_SPOT[1] for k in kept):
            kept.append(s)
    if len(kept) < 10:                      # two players really standing close together
        kept = list(spots) if len(spots) <= 10 else kept
    if len(kept) == 11:
        last = min(kept, key=lambda s: to_team_view(s, attacks)[0])
        if to_team_view(last, attacks)[0] < OWN_BOX_X:
            kept.remove(last)
    return kept


def line_labels(view):
    """Position names for spots seen from the team's own view, in the same order.

    Players are split into a back, middle and front line so that each line is as
    straight as it can be, among the splits that make a real formation (LINE_SIZES), then named left to right. Returns (labels, "4-3-3").
    """
    order = sorted(range(len(view)), key=lambda i: view[i][0])
    xs = [view[i][0] for i in order]
    sizes = [(d, m, len(xs) - d - m) for d in LINE_SIZES["def"] for m in LINE_SIZES["mid"]
             if len(xs) - d - m in LINE_SIZES["att"]]

    def untidy(size):                   # how far players stand from their own line's middle
        lines = np.split(np.array(xs), np.cumsum(size)[:2])
        return sum(((line - line.mean()) ** 2).sum() for line in lines)
    backs, mids, _ = min(sizes, key=untidy)
    lines = [order[:backs], order[backs:backs + mids], order[backs + mids:]]
    labels = [None] * len(view)
    for name, line in zip(("def", "mid", "att"), lines):
        for i, label in zip(sorted(line, key=lambda i: view[i][1]), LINE_LABELS[name][len(line)]):
            labels[i] = label
    return labels, "-".join(str(len(line)) for line in lines)


def label_positions(spots, attacks):
    """Give each outfield player a position label from where they stand in one moment.

    Needs FORMATION_MIN_PLAYERS of the team in view. Returns {"positions":
    [{"pos", "xy_screen"}], "shape": "4-3-3"} (shape only when all 10 are in
    view) or None. steady_shapes() replaces these with the whole film's shape.
    """
    spots = outfield_ten(spots, attacks)
    if not FORMATION_MIN_PLAYERS <= len(spots) <= 10:
        return None
    labels, shape = line_labels([to_team_view(s, attacks) for s in spots])
    return {"positions": [{"pos": label, "xy_screen": [round(v, 1) for v in s]}
                          for label, s in zip(labels, spots)],
            "shape": shape if len(spots) == 10 else None}


def block_of(spots, attacks):
    """low / mid / high: how far up the pitch the team's back line stands
    (the average of its 4 deepest outfield players), or None with too few."""
    if len(spots) < 6:
        return None
    xs = sorted(to_team_view(s, attacks)[0] for s in spots)
    back = float(np.mean(xs[:4]))
    return "low" if back < 25 else "mid" if back < 42 else "high"


# ---------- the team's shape over the whole film ----------

MIN_FULL = 12                # moments with all 10 in view needed to learn a team's shape
MIN_STATE = 8                # moments with (or without) the ball needed to name that shape
TO_METERS = np.array([1.05, 0.68])       # 0-100 spot -> meters on a 105 x 68 pitch


def match_up(cost):
    """Cheapest one-to-one match of rows to columns (rows <= columns): the column for
    each row. The classic "Hungarian" method, kept short."""
    n, m = cost.shape
    u, v, row_of, way = np.zeros(n + 1), np.zeros(m + 1), np.zeros(m + 1, int), np.zeros(m + 1, int)
    for i in range(1, n + 1):
        row_of[0], j0 = i, 0
        least, used = np.full(m + 1, np.inf), np.zeros(m + 1, bool)
        while row_of[j0]:
            used[j0] = True
            reduced = np.append(np.inf, cost[row_of[j0] - 1] - u[row_of[j0]] - v[1:])
            closer = ~used & (reduced < least)
            least[closer], way[closer] = reduced[closer], j0
            j1 = int(np.argmin(np.where(used, np.inf, least)))
            step = least[j1]
            u[row_of[used]] += step
            v[used] -= step
            least[~used] -= step
            j0 = j1
        while j0:
            row_of[j0] = row_of[way[j0]]
            j0 = way[j0]
    out = np.zeros(n, int)
    out[row_of[1:][row_of[1:] > 0] - 1] = np.nonzero(row_of[1:])[0]
    return out


def _centered(view):
    """Spots in meters around the team's own middle: the shape, wherever it stands."""
    meters = np.asarray(view) * TO_METERS
    return meters - meters.mean(axis=0)


def _roles_for(view, roles):
    """Which of the 10 jobs each player is doing in one moment."""
    return match_up(((_centered(view)[:, None] - roles[None]) ** 2).sum(2))


def learn_roles(views, tries=5, rounds=8, sample=80):
    """The 10 jobs in a team: where each stands within the team, on average.

    Players swap places all the time, so every moment is matched to the 10 average
    spots, the spots are averaged again, and so on until they settle. A few starting
    points are tried on a sample of moments; the best one is finished on all of them."""
    def settle(roles, views):
        for _ in range(rounds):
            sums, cost = np.zeros((10, 2)), 0.0
            for view in views:
                spots, jobs = _centered(view), _roles_for(view, roles)
                sums[jobs] += spots
                cost += ((spots - roles[jobs]) ** 2).sum()
            roles = sums / len(views)
        return cost, roles
    some = views[::max(1, len(views) // sample)]
    starts = np.linspace(0, len(some) - 1, tries).astype(int)
    _, best = min((settle(_centered(some[i]), some) for i in starts), key=lambda r: r[0])
    return settle(best, views)[1]


# The formations teams play: (how far up, across from their left, job) for each player.
_BACK_4 = [(0, 38, "LCB"), (0, 62, "RCB"), (5, 12, "LB"), (5, 88, "RB")]
_BACK_3 = [(0, 25, "LCB"), (0, 50, "CB"), (0, 75, "RCB")]
_BACK_5 = [(0, 28, "LCB"), (0, 50, "CB"), (0, 72, "RCB"), (8, 8, "LWB"), (8, 92, "RWB")]
_TWO_UP = [(58, 40, "LS"), (58, 60, "RS")]
_ONE_UP = [(60, 50, "ST")]
FORMATIONS = {
    "4-4-2": _BACK_4 + [(28, 40, "LCM"), (28, 60, "RCM"), (33, 10, "LM"), (33, 90, "RM")] + _TWO_UP,
    "4-3-3": _BACK_4 + [(24, 50, "CM"), (30, 30, "LCM"), (30, 70, "RCM"),
                        (52, 15, "LW"), (52, 85, "RW")] + _ONE_UP,
    "4-2-3-1": _BACK_4 + [(22, 38, "LDM"), (22, 62, "RDM"), (42, 12, "LW"), (42, 88, "RW"),
                          (42, 50, "AM")] + _ONE_UP,
    "4-1-4-1": _BACK_4 + [(17, 50, "DM"), (33, 38, "LCM"), (33, 62, "RCM"), (36, 10, "LM"),
                          (36, 90, "RM")] + _ONE_UP,
    "3-5-2": _BACK_3 + [(28, 8, "LWB"), (28, 92, "RWB"), (24, 50, "CM"), (30, 32, "LCM"),
                        (30, 68, "RCM")] + _TWO_UP,
    "3-4-3": _BACK_3 + [(28, 10, "LM"), (28, 90, "RM"), (25, 38, "LCM"), (25, 62, "RCM"),
                        (54, 18, "LW"), (54, 82, "RW")] + _ONE_UP,
    "5-3-2": _BACK_5 + [(30, 50, "CM"), (33, 28, "LCM"), (33, 72, "RCM")] + _TWO_UP,
    "5-4-1": _BACK_5 + [(30, 38, "LCM"), (30, 62, "RCM"), (35, 12, "LM"), (35, 88, "RM")] + _ONE_UP,
}
MAX_UNLIKE = 1.5             # further than this from every formation = "unclear" (GUESS)


def _unit_shape(spots):
    """The shape alone: centered, and the same length and width for every team."""
    meters = _centered([s[:2] for s in spots])
    return meters / (meters.std(axis=0) + 1e-6)


def name_shape(spots):
    """The known formation 10 average spots look most like. Returns (job for each spot,
    "4-2-3-1" or None when no formation is close)."""
    shape, best = _unit_shape(spots), None
    for name, plan in FORMATIONS.items():
        cost = ((shape[:, None] - _unit_shape(plan)[None]) ** 2).sum(2)
        jobs = match_up(cost)
        unlike = cost[np.arange(10), jobs].sum()
        if best is None or unlike < best[0]:
            best = (unlike, [plan[j][2] for j in jobs], name)
    return best[1], best[2] if best[0] <= MAX_UNLIKE else None


def steady_shapes(entries):
    """One moment says little about a formation: someone is always out of place. Work out
    each team's 10 jobs over the whole film, then name the shape with and without the
    ball from where those jobs stand on average. Too few clear moments = no shape."""
    for team in ("analyzed_team", "other_team"):
        key, seen = f"{team}_positions", []
        for e in entries:
            side = e.get("_attacks", "right")
            if team == "other_team":
                side = "left" if side == "right" else "right"
            view = [to_team_view(p["xy_screen"], side) for p in e.get(key) or []]
            if view:
                seen.append((e, view))
        full = [view for _, view in seen if len(view) == 10]
        if len(full) < MIN_FULL:
            for e, _ in seen:
                e[key], e[f"{team}_shape"] = [], None
            continue
        roles = learn_roles(full)
        jobs = [_roles_for(view, roles) for _, view in seen]
        overall = name_shape(roles / TO_METERS)[0]
        for state in ("analyzed_team", "other_team", "contested"):
            mine = [i for i, (e, _) in enumerate(seen) if e["possession"] == state]
            where = [[seen[i][1][n] for i in mine for n in np.nonzero(jobs[i] == job)[0]]
                     for job in range(10)]
            labels, shape = overall, None
            if len(mine) >= MIN_STATE and all(where):
                labels, shape = name_shape([np.mean(spots, axis=0) for spots in where])
            for i in mine:
                e = seen[i][0]
                e[f"{team}_shape"] = shape
                for p, job in zip(e[key], jobs[i]):
                    p["pos"] = labels[job]


# ---------- 4. events across frames ----------

SPELL_GAP = 10               # seconds between two looks that still count as one spell on the ball
MOVED_M = 3.0                # a ball that moved less than this between looks is a dead ball
EDGE = 3                     # and so is one this close (0-100) to a touchline or goal line


def add_events(entries):
    """Add turnovers and presses, then drop the helper fields. Both are hints about where
    to look closer: checked on film, too few were real, so the report leaves them out
    (aggregate.HINTS).

    Turnover: one team clearly had the ball in two looks in a row, then the other team
    did in two looks in a row, with the ball moving in between. A single look isn't
    enough: loose balls, throw-ins and free kicks look the same. Logged on the first look
    where it changed, with `team` = the team that LOST the ball.
    """
    known = [e for e in entries if e["possession"] in ("analyzed_team", "other_team")]
    for a, b, cur, nxt in zip(known, known[1:], known[2:], known[3:]):
        if a["possession"] == b["possession"] != cur["possession"] == nxt["possession"] \
                and all(y["_seconds"] - x["_seconds"] <= SPELL_GAP
                        for x, y in ((a, b), (b, cur), (cur, nxt))) \
                and _in_play(b, cur) and _in_play(cur, nxt):
            cur["events"].append({"type": "turnover", "team": b["possession"]})
    for e in entries:
        press = _press_team(e)
        if press:
            e["events"].append({"type": "press", "team": press})
        for key in ("_players", "_ball_found", "_seconds", "_attacks"):
            e.pop(key, None)
    return entries


def _in_play(a, b):
    """Did the ball move between two looks, away from the lines?"""
    (ax, ay), (bx, by) = a["ball_xy_screen"], b["ball_xy_screen"]
    inside = all(EDGE < v < 100 - EDGE for v in (ax, ay, bx, by))
    return inside and np.hypot((ax - bx) * pitch.PITCH_LENGTH_M / 100,
                               (ay - by) * pitch.PITCH_WIDTH_M / 100) >= MOVED_M


def _press_team(e):
    """The team pressing in this frame, or None.

    Pressing = 3+ players of the team WITHOUT the ball within 10 m of it, one of them
    within 4 m (players standing around a throw-in or a dead ball don't count), in
    the half that team attacks (pressing high, not defending its own box).
    """
    if e["possession"] not in ("analyzed_team", "other_team") or not e.get("_ball_found"):
        return None
    defending = "other_team" if e["possession"] == "analyzed_team" else "analyzed_team"
    bx, by = e["ball_xy_screen"]
    near, closest = 0, np.inf
    for pl in e["_players"]:
        if pl["team"] != defending:
            continue
        dx = (pl["xy"][0] - bx) * pitch.PITCH_LENGTH_M / 100
        dy = (pl["xy"][1] - by) * pitch.PITCH_WIDTH_M / 100
        near += np.hypot(dx, dy) <= PRESS_RADIUS_M
        closest = min(closest, np.hypot(dx, dy))
    attacks = e.get("_attacks", "right")
    if defending == "other_team":
        attacks = "left" if attacks == "right" else "right"
    ball_x_for_defenders = bx if attacks == "right" else 100 - bx
    return defending if near >= PRESS_MIN_PLAYERS and closest <= PRESS_CLOSEST_M and \
        ball_x_for_defenders > 50 else None
