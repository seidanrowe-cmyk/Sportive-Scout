"""Finds out exactly where the camera looks, from the painted lines.

Game cameras stand in one place and only turn and zoom. So the place (how far
behind the touchline, how high, where along it) is learned once per film, and then
each picture only needs three numbers: turn (pan), tilt and zoom. They are found by
laying a drawing of a soccer pitch over the picture until its lines fall on the
white lines seen in the grass, the way you'd line up a tracing.

    lines  = line_points(frame, mask, persons)      once per picture, saved
    place  = learn_place(pictures)                  once per film (about a minute)
    view   = find_view(observation, place, lean)    once per picture
    meters = to_meters(points, view, place, size)   any spot in that picture

Checked on a full high school game filmed by an auto-tracking camera: the drawn
lines land within about 2 m of the painted ones.

World: X = meters from the left goal line, Y = meters from the far touchline
(toward the camera), Z = up.
"""
from dataclasses import dataclass

import numpy as np

from src import pitch

PLAYER_HEIGHT = 1.75                 # meters, head to feet of a detected box
CIRCLE, BOX_DEEP, BOX_WIDE, SMALL_DEEP, SMALL_WIDE, SPOT = 9.15, 16.5, 40.3, 5.5, 18.3, 11.0


# ---------- the lines seen in a picture ----------

def line_points(frame, mask, persons=(), limit=500):
    """White painted-line pixels on the grass: [[x, y], ...] in full-frame pixels.

    Keeps thin bright marks with grass on both sides, so track edges, ad boards and
    the middle of big painted logos don't count, and drops players.
    """
    import cv2
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    bright = cv2.min(frame[..., 0], frame[..., 2]).astype(np.uint8)     # white, not green
    size = max(5, int(w / 110)) | 1
    top = cv2.morphologyEx(bright, cv2.MORPH_TOPHAT, np.ones((size, size), np.uint8))
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    turf = ((hue >= 30) & (hue <= 90) & (sat >= 40) & (val >= 30)).astype(np.uint8)
    thin = top > 28
    gap = max(3, size // 2)
    up, down = np.roll(turf, gap, 0), np.roll(turf, -gap, 0)
    left, right = np.roll(turf, gap, 1), np.roll(turf, -gap, 1)
    both = ((up & down) | (left & right)).astype(bool)
    field = cv2.resize(mask.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)
    marks = (thin & both & field).astype(np.uint8)
    for p in persons:
        x, y, pw, ph = p[:4]
        marks[max(0, int(y - 3)):int(y + ph + 4), max(0, int(x - 0.4 * pw)):int(x + 1.4 * pw)] = 0
    _clear_above_pitch(marks, mask)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(marks, connectivity=8)
    long_enough = np.maximum(stats[:, 2], stats[:, 3]) >= w / 50
    long_enough[0] = False
    ys, xs = np.nonzero(long_enough[labels])
    # One point per small square, so a thick line near the camera doesn't outvote
    # the thin ones far away.
    cell = max(3, int(w / 300))
    _, first = np.unique((ys // cell) * w + xs // cell, return_index=True)
    xs, ys = xs[first], ys[first]
    if len(xs) > limit:
        keep = np.random.default_rng(0).choice(len(xs), limit, replace=False)
        xs, ys = xs[keep], ys[keep]
    return np.stack([xs, ys], 1).tolist()


def _clear_above_pitch(marks, mask):
    """Wipe everything above the grass that reaches the lower half of the picture
    (trees, the far side's stands)."""
    h, w = marks.shape
    rows = pitch.top_edge(mask)
    step = w / len(rows)
    for i, row in enumerate(rows):
        top = h if row is None else int(row * h / mask.shape[0]) - 2
        marks[:max(0, top), int(i * step):int((i + 1) * step)] = 0


# ---------- the pitch and the camera ----------

# A "place" is an array: side (meters along the pitch from the halfway line, + = toward
# the right goal), back (behind the near touchline), high, and the pitch's length and width.
PLACE_LOW = np.array([-35.0, 0.5, 2.5, 88.0, 48.0])
PLACE_HIGH = np.array([35.0, 90.0, 45.0, 118.0, 78.0])
STEP = 0.5                   # meters between the points of the drawn pitch


def _segment(a, b):
    n = max(2, int(np.hypot(b[0] - a[0], b[1] - a[1]) / STEP) + 1)
    return np.linspace(a, b, n)


def pitch_lines(length, width):
    """The drawing of the pitch: points along every painted line, (N, 2) meters."""
    mid, half = width / 2, length / 2
    parts = [_segment((0, 0), (length, 0)), _segment((0, width), (length, width)),
             _segment((0, 0), (0, width)), _segment((length, 0), (length, width)),
             _segment((half, 0), (half, width))]
    turn = np.linspace(0, 2 * np.pi, int(2 * np.pi * CIRCLE / STEP))
    parts.append(np.stack([half + CIRCLE * np.cos(turn), mid + CIRCLE * np.sin(turn)], 1))
    for goal, into in ((0, 1), (length, -1)):
        for deep, wide in ((BOX_DEEP, BOX_WIDE), (SMALL_DEEP, SMALL_WIDE)):
            x, y0, y1 = goal + into * deep, mid - wide / 2, mid + wide / 2
            parts += [_segment((goal, y0), (x, y0)), _segment((goal, y1), (x, y1)),
                      _segment((x, y0), (x, y1))]
        arc = np.stack([goal + into * (SPOT + CIRCLE * np.cos(turn)), mid + CIRCLE * np.sin(turn)], 1)
        parts.append(arc[(arc[:, 0] - goal) * into > BOX_DEEP])
    return np.concatenate(parts)


class Pitch:
    """The drawing plus a quick "which line is closest to this spot" table."""
    CELL, EDGE = 0.5, 20.0

    def __init__(self, length, width):
        import cv2
        self.points = pitch_lines(length, width)
        shape = (int((width + 2 * self.EDGE) / self.CELL) + 1, int((length + 2 * self.EDGE) / self.CELL) + 1)
        empty = np.ones(shape, np.uint8)
        cells = np.round((self.points + self.EDGE) / self.CELL).astype(int)
        empty[cells[:, 1], cells[:, 0]] = 0
        _, labels = cv2.distanceTransformWithLabels(empty, cv2.DIST_L2, 5,
                                                    labelType=cv2.DIST_LABEL_PIXEL)
        table = np.zeros((labels.max() + 1, 2))
        table[labels[cells[:, 1], cells[:, 0]]] = self.points
        self.nearest = table[labels]

    def closest(self, xy):
        """Closest line point for each spot (spots far outside use the edge)."""
        cells = np.round((xy + self.EDGE) / self.CELL)
        rows, cols = self.nearest.shape[:2]
        col = np.clip(np.nan_to_num(cells[..., 0]), 0, cols - 1).astype(int)
        row = np.clip(np.nan_to_num(cells[..., 1]), 0, rows - 1).astype(int)
        return self.nearest[row, col]


def homographies(views, place, size):
    """(K, 3, 3) matrices: pitch meters (X, Y, 1) -> picture pixels, for K views.
    A view is (pan, tilt, log of zoom, roll): pan + = turned right, tilt + = looking down,
    zoom = focal length as a share of the picture's width, roll = the picture leaning.
    (Auto-tracking cameras cut a small picture out of a wide one, which makes it lean
    more the further it is turned.)"""
    views = np.atleast_2d(views)
    pan, tilt, zoom = views[:, 0], views[:, 1], np.exp(views[:, 2]) * size[0]
    side, back, high, length, width = place
    spot = np.array([length / 2 + side, width + back, high])
    sp, cp, st, ct = np.sin(pan), np.cos(pan), np.sin(tilt), np.cos(tilt)
    zero = np.zeros_like(sp)
    right = np.stack([cp, sp, zero], 1)
    ahead = np.stack([ct * sp, -ct * cp, -st], 1)
    down = np.stack([-st * sp, st * cp, -ct], 1)
    sr, cr = np.sin(views[:, 3])[:, None], np.cos(views[:, 3])[:, None]
    right, down = cr * right + sr * down, cr * down - sr * right
    rows = np.stack([zoom[:, None] * right + size[0] / 2 * ahead,
                     zoom[:, None] * down + size[1] / 2 * ahead, ahead], 1)     # (K, 3, 3)
    offset = -rows @ spot
    return np.concatenate([rows[:, :, :2], offset[:, :, None]], 2)


def _apply(matrices, points):
    """(K, 3, 3) on (N, 2) or (K, N, 2) points -> (K, N, 2), and which are in front."""
    pts = np.broadcast_to(points, (len(matrices),) + points.shape[-2:])
    out = np.einsum("kij,knj->kni", matrices, np.concatenate([pts, np.ones(pts.shape[:2] + (1,))], 2))
    w = out[..., 2]
    safe = np.where(np.abs(w) < 1e-6, 1e-6, w)
    return out[..., :2] / safe[..., None], w > 0.5


# ---------- how well a view fits ----------

@dataclass
class Picture:
    """What one picture offers for the fit."""
    size: tuple
    points: np.ndarray       # line points
    top: tuple | None        # (slope, intercept) of the grass's top edge
    feet: np.ndarray         # (N, 2) players' feet
    tall: np.ndarray         # (N,) their height in pixels

    @classmethod
    def of(cls, obs):
        people = np.array([p[:4] for p in obs["persons"]], float).reshape(-1, 4)
        return cls((obs["w"], obs["h"]), np.array(obs.get("lines") or [], float).reshape(-1, 2),
                   obs.get("touchline"), people[:, :2] + people[:, 2:] * [0.5, 1.0], people[:, 3])


def misfit(views, place, pitch_, pic, cap):
    """(K,) how far the seen lines are from the drawn ones: 0 = on them, 1 = nowhere near.
    Distances are in pixels of the picture, cut off at `cap` so stray marks don't rule."""
    to_pic = homographies(views, place, pic.size)
    on_pitch, _ = _apply(np.linalg.inv(to_pic), pic.points)
    back, front = _apply(to_pic, pitch_.closest(on_pitch))
    off = np.where(front, np.hypot(*np.moveaxis(back - pic.points, 2, 0)), cap)
    return np.minimum(off, cap).mean(1) / cap


def size_misfit(views, place, pic):
    """(K,) how wrong the players' sizes would be (0 = right, 1 = 2.7 times off)."""
    if len(pic.feet) < 4:
        return np.zeros(len(np.atleast_2d(views)))
    to_pic = homographies(views, place, pic.size)
    spots, _ = _apply(np.linalg.inv(to_pic), pic.feet)
    views = np.atleast_2d(views)
    side, back, high, length, width = place
    away = np.hypot(spots[..., 0] - length / 2 - side, spots[..., 1] - width - back)
    zoom = np.exp(views[:, 2]) * pic.size[0]
    expected = zoom[:, None] * PLAYER_HEIGHT / np.hypot(away, high)
    return np.minimum(np.abs(np.median(np.log(pic.tall / expected), 1)), 1.0)


def on_pitch_share(view, place, pic, margin=3.0):
    """Share of the people seen who would stand on (or right next to) the pitch."""
    if not len(pic.feet):
        return 0.0
    spots, _ = _apply(np.linalg.inv(homographies(view, place, pic.size)), pic.feet)
    x, y = spots[0].T
    return float(((x > -margin) & (x < place[3] + margin)
                  & (y > -margin) & (y < place[4] + margin)).mean())


PANS = np.radians(np.arange(-63, 64, 3.0))
ZOOMS = np.log(np.geomspace(0.35, 3.0, 14))


WIDE_SEARCH, QUICK_SEARCH = np.linspace(-0.1, 0.2, 13), np.linspace(-0.04, 0.04, 3)    # extra tilt


def rough_views(place, pic, lean=0.0, tilts=WIDE_SEARCH):
    """Views to try first: every turn and zoom, tilted so that the far touchline lies
    at the grass's top edge."""
    pan, zoom = (a.ravel() for a in np.meshgrid(PANS, ZOOMS))
    w, h = pic.size
    side, back, high, length, width = place
    top = pic.top[0] * w / 2 + pic.top[1] if pic.top else 0.35 * h
    drop = np.arctan(high * np.cos(pan) / (width + back))
    tilt = drop - np.arctan((top - h / 2) / (np.exp(zoom) * w))
    views = np.stack([pan, tilt, zoom, np.zeros_like(pan)], 1)
    straight = np.concatenate([views + [0, d, 0, 0] for d in tilts])
    straight[:, 3] = lean * straight[:, 0]
    return straight


def _score(views, place, pitch_, pic, cap):
    return misfit(views, place, pitch_, pic, cap) + 0.35 * size_misfit(views, place, pic)


def unseen(view, place, pitch_, pic):
    """Share of the drawn lines inside the picture with no seen line close by."""
    w, h = pic.size
    pts, front = _apply(homographies(view, place, pic.size), pitch_.points)
    pts = pts[0][front[0]]
    pts = pts[(pts[:, 0] > 10) & (pts[:, 0] < w - 10) & (pts[:, 1] > 0) & (pts[:, 1] < h - 5)]
    if len(pts) < 20:
        return 1.0
    cell = w / 60                                    # one drawn point per small square
    _, first = np.unique((pts // cell).astype(int), axis=0, return_index=True)
    gaps = pts[first][:, None] - pic.points[None]
    return float((np.hypot(gaps[..., 0], gaps[..., 1]).min(1) > w / 80).mean())

HOLD_ROLL = 2e-3            # how hard roll is pulled to its usual lean


def polish(view, place, pitch_, pic, lean=0.0, rounds=14):
    """Nudge a view until the lines meet (least squares, letting go of stray marks)."""
    cap = pic.size[0] / 40
    for i in range(rounds):
        reach = max(cap / 6, cap / 2 ** (i / 3))
        r, J = _slopes(view, place, pitch_, pic, reach)
        step = np.linalg.lstsq(J.T @ J + np.diag([1e-7, 1e-7, 1e-7, HOLD_ROLL]) * len(r),
                               -J.T @ r - [0, 0, 0, HOLD_ROLL * len(r) * (view[3] - lean * view[0])], rcond=None)[0]
        step = np.clip(step, -0.06, 0.06)
        view = view + step
        if np.abs(step).max() < 1e-5:
            break
    return view


def _slopes(view, place, pitch_, pic, reach):
    """Weighted distances seen line -> drawn line, and how each changes with the view."""
    def gaps(v, target=None):
        m = homographies(v, place, pic.size)
        if target is None:
            on_pitch, _ = _apply(np.linalg.inv(m), pic.points)
            target = pitch_.closest(on_pitch[0])
        back, front = _apply(m, target)
        return (back[0] - pic.points), front[0], target
    gap, front, target = gaps(view)
    far = np.hypot(*gap.T)
    weight = np.sqrt(front / (1 + (far / reach) ** 2) ** 2) / pic.size[0]
    columns = []
    for k in range(4):
        nudged = view.copy()
        nudged[k] += 1e-4
        columns.append(((gaps(nudged, target)[0] - gap) / 1e-4 * weight[:, None]).ravel())
    return (gap * weight[:, None]).ravel(), np.stack(columns, 1)


def fit_view(place, pitch_, pic, lean=0.0, tries=10, tilts=WIDE_SEARCH):
    """Best (view, misfit) for one picture, or (None, 1.0)."""
    if len(pic.points) < 40:
        return None, 1.0
    w = pic.size[0]
    few = Picture(pic.size, pic.points[::max(1, len(pic.points) // 60)], pic.top, pic.feet, pic.tall)
    views = rough_views(place, pic, lean, tilts)
    rough = _score(views, place, pitch_, few, w / 30)
    best, taken = (None, 9.0), []
    for i in np.argsort(rough):
        if any(np.abs(views[i] - t).max() < 0.07 for t in taken):
            continue
        taken.append(views[i])
        view = polish(views[i], place, pitch_, pic, lean)
        score = float(_score(view, place, pitch_, pic, w / 100)[0]
                      + 0.3 * unseen(view, place, pitch_, pic)
                      + 0.3 * (1 - on_pitch_share(view, place, pic))
                      + 4 * max(0.0, abs(view[3] - lean * view[0]) - 0.015))
        if score < best[1]:
            best = (view, score)
        if len(taken) == tries:
            break
    return best


# ---------- where the camera stands ----------

def polish_place(place, views, pics, lean=0.0, rounds=14):
    """Move the camera's place, the pitch's size and every view together until the
    lines in all the pictures meet. Returns (place, views)."""
    # Gentle pull toward common values, for what the pictures don't show.
    usual = np.array([0.0, *place[1:]])
    hold = np.array([1 / 60, 1 / 60, 1 / 30, 1 / 25, 1 / 25]) * 0.02
    for i in range(rounds):
        reach = max(1 / 300, 1 / 50 / 2 ** (i / 3))
        pitch_ = Pitch(place[3], place[4])
        A, b = np.diag(hold ** 2), -hold ** 2 * (place - usual)
        solved = []
        for view, pic in zip(views, pics):
            r, J, Jp = _all_slopes(view, place, pitch_, pic, reach * pic.size[0])
            n = len(r)
            V = J.T @ J / n + np.diag([1e-7, 1e-7, 1e-7, HOLD_ROLL])
            C, gv, gp = J.T @ Jp / n, J.T @ r / n, Jp.T @ r / n
            gv[3] += HOLD_ROLL * (view[3] - lean * view[0])
            inv = np.linalg.inv(V)
            A, b = A + Jp.T @ Jp / n - C.T @ inv @ C, b - gp + C.T @ inv @ gv   # views solved out
            solved.append((inv, C, gv))
        move = np.clip(np.linalg.solve(A + np.eye(5) * 1e-12, b), -3, 3)
        move = np.clip(place + move, PLACE_LOW, PLACE_HIGH) - place
        views = [v + np.clip(-inv @ (gv + C @ move), -0.08, 0.08)
                 for v, (inv, C, gv) in zip(views, solved)]
        place = place + move
        if np.abs(move).max() < 1e-3:
            break
    return place, views


def _all_slopes(view, place, pitch_, pic, reach):
    """Like _slopes, plus how the distances change with the camera's place. Drawn
    points are tied to their line, so they move along when the pitch's size changes."""
    r, J = _slopes(view, place, pitch_, pic, reach)
    m = homographies(view, place, pic.size)
    on_pitch, _ = _apply(np.linalg.inv(m), pic.points)
    target = pitch_.closest(on_pitch[0])
    back, front = _apply(m, target)
    far = np.hypot(*(back[0] - pic.points).T)
    weight = np.sqrt(front[0] / (1 + (far / reach) ** 2) ** 2) / pic.size[0]
    length, width = place[3], place[4]
    # Share of a size change each drawn point takes: left end 0, halfway line half, right end 1.
    along = np.select([target[:, 0] < BOX_DEEP + 4.5, target[:, 0] > length - BOX_DEEP - 4.5], [0, 1], 0.5)
    onside = (target[:, 1] < 0.3) | (target[:, 1] > width - 0.3)
    along = np.where(onside, target[:, 0] / length, along)
    across = np.where(target[:, 1] < 0.3, 0.0, np.where(target[:, 1] > width - 0.3, 1.0, 0.5))
    straight = (np.abs(target[:, 0]) < 0.3) | (np.abs(target[:, 0] - length) < 0.3) \
        | (np.abs(target[:, 0] - length / 2) < 0.3)
    across = np.where(straight & ~onside, target[:, 1] / width, across)
    columns = []
    for k in range(5):
        nudged, moved = place.copy(), target.copy()
        nudged[k] += 1e-3
        if k == 3:
            moved[:, 0] += 1e-3 * along
        if k == 4:
            moved[:, 1] += 1e-3 * across
        new, _ = _apply(homographies(view, nudged, pic.size), moved)
        columns.append(((new[0] - back[0]) / 1e-3 * weight[:, None]).ravel())
    return r, J, np.stack(columns, 1)


BACKS, HIGHS, WIDTHS = (5, 9, 15, 25, 42), (5, 7.5, 11, 16, 24), (54, 61, 68)


def learn_place(pics):
    """Find the camera's place from pictures spread over the film.
    Returns (place array, lean, average misfit); lean = roll per pan."""
    pics = [p for p in pics if len(p.points) >= 80]
    if len(pics) < 4:
        return None, 0.0, 1.0
    few = [Picture(p.size, p.points[::max(1, len(p.points) // 90)], p.top, p.feet, p.tall)
           for p in pics[:6]]
    rough = []
    for width in WIDTHS:
        drawn = Pitch(105, width)
        for back in BACKS:
            for high in HIGHS:
                place = np.array([0.0, back, high, 105.0, width])
                score = np.mean([_score(rough_views(place, p, tilts=QUICK_SEARCH), place, drawn, p, p.size[0] / 30).min()
                                 for p in few])
                rough.append((score, back, high, width))
    starts = [np.array([0.0, back, high, 105.0, width]) for _, back, high, width in sorted(rough)[:3]]
    tried = [_settle(place, 0.0, pics, 4) for place in starts]
    place, lean, _ = min(tried, key=lambda t: t[2])
    # The pitch's length only shows when both a goal area and midfield line up, so
    # a few lengths are tried one by one.
    for length in LENGTHS:
        tried.append(_settle(np.array([*place[:3], length, place[4]]), lean, pics, 2))
    place, lean, _ = min(tried, key=lambda t: t[2])
    drawn = Pitch(place[3], place[4])
    score = float(np.median([fit_view(place, drawn, p, lean)[1] for p in pics]))
    return place, lean, score


LENGTHS = (92.0, 97.0, 101.0, 109.0, 113.0)


def _settle(place, lean, pics, rounds):
    """Go back and forth between "best views for this place" and "best place for
    these views". Returns (place, lean, middle misfit)."""
    for _ in range(rounds):
        drawn = Pitch(place[3], place[4])
        fits = [fit_view(place, drawn, p, lean, 4, QUICK_SEARCH) for p in pics]
        good = sorted(range(len(pics)), key=lambda i: fits[i][1])[:max(4, int(0.75 * len(pics)))]
        place, views = polish_place(place, [fits[i][0] for i in good], [pics[i] for i in good], lean)
        turned = np.array(views)
        lean = float(np.clip((turned[:, 0] * turned[:, 3]).sum()
                             / max(0.05, (turned[:, 0] ** 2).sum()), -0.6, 0.6))
    drawn = Pitch(place[3], place[4])
    score = float(np.median([fit_view(place, drawn, p, lean, 8, QUICK_SEARCH)[1] for p in pics]))
    return place, lean, score


# ---------- what the rest of the app uses ----------

TRUST_SCORE = 1.05          # a worse fit than this is not used (GUESS from one film)
TRUST_ON_PITCH = 0.55       # share of people who must stand on the pitch (the rest: bench, fans)
TRUST_FILM = 0.95           # the film's middle score must beat this, or its lines can't be used
LEARN_FROM = 16             # pictures used to learn where the camera stands


def learn(observations):
    """Where this film's camera stands: {"place": [...], "lean": x}, or None when the
    pitch's lines can't be followed (too faint, covered, or a camera that moves about)."""
    useful = [o for o in observations if len(o.get("lines") or []) >= 80 and len(o["persons"]) >= 8]
    if len(useful) < 8:
        return None
    picks = [useful[int(i)] for i in np.linspace(0, len(useful) - 1, min(LEARN_FROM, len(useful)))]
    place, lean, score = learn_place([Picture.of(o) for o in picks])
    if place is None or score > TRUST_FILM:
        return None
    return {"place": [round(float(v), 3) for v in place], "lean": round(lean, 5)}


def find_view(obs, place, lean, drawn=None):
    """Where the camera looks in one picture, as a plain list, or None if unsure."""
    pic = Picture.of(obs)
    view, score = fit_view(np.array(place), drawn or Pitch(place[3], place[4]), pic, lean)
    if view is None or score > TRUST_SCORE or on_pitch_share(view, place, pic) < TRUST_ON_PITCH:
        return None
    return [round(float(v), 5) for v in view]


def to_meters(points, view, place, size):
    """Picture pixels -> meters on the pitch (x from the left goal line, y from the far
    touchline). Spots above the horizon come out as not-a-number."""
    points = np.asarray(points, float).reshape(-1, 2)
    spots, front = _apply(np.linalg.inv(homographies(view, place, size)), points)
    back, ahead = _apply(homographies(view, place, size), np.nan_to_num(spots[0]))
    return np.where(ahead[0][:, None], spots[0], np.nan)


def draw(frame, view, place):
    """The drawn pitch laid over a picture, for checking."""
    import cv2
    h, w = frame.shape[:2]
    pts, front = _apply(homographies(view, place, (w, h)), pitch_lines(place[3], place[4]))
    out = frame.copy()
    for (x, y), ok in zip(pts[0], front[0]):
        if ok and 0 <= x < w and 0 <= y < h:
            cv2.circle(out, (int(x), int(y)), max(2, w // 500), (255, 60, 200), -1)
    return out
