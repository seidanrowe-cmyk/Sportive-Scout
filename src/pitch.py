"""Turns where something is on the SCREEN into where it is on the PITCH.

The camera pans to follow the ball, so the left of the screen is not always the
same part of the pitch. Three simple measurements fix most of that, with no AI:

1. The grass. Its top edge is the far touchline (the ad boards sit just above).
2. The lean of the lines across the pitch (mowing stripes, halfway line, box
   lines). They look upright when the camera looks straight across, lean like
   "/" when it turns toward the LEFT goal and like "\\" toward the RIGHT goal.
   The more lean, the further toward that goal. How much lean means "at the
   box" is learned from the game itself (the camera reaches both boxes during
   a game), see `calibrate`.
3. How tall the players look. A player is about 1.8 m tall, so player boxes
   tell how many pixels make a meter at each height of the screen. That turns
   "300 pixels left of the middle of the screen" into "about 15 m".

Positions come out as pitch coordinates 0-100 (x: left goal -> right goal as
the camera sees it, y: far touchline -> near touchline). Expect errors of
about 5-15 m; good enough for 6 x 4 zone heat maps and average positions, not
for exact distances.

GUESSES (tune after checking real film):
  - DEFAULT_METERS_PER_DEGREE: links lean to meters; used until a game has enough
    frames to learn it. Assumes one main camera level with midfield.
  - DEPTH_STRETCH: see _depth_meters.
  - PLAYER_HEIGHT_M 1.8, PITCH_LENGTH_M 105, PITCH_WIDTH_M 68.
"""
import numpy as np

PITCH_LENGTH_M = 105.0
PITCH_WIDTH_M = 68.0
PLAYER_HEIGHT_M = 1.8
CAMERA_AIM_LIMIT = 33.0     # meters from midfield the camera aims at when play is in the box
SMALL = 160                 # width of the small copy used for the grass mask

# Grass in OpenCV HSV (hue 0-180): yellow-green to green, not too dark or gray.
GRASS_HUE = (30, 90)
GRASS_MIN_SAT = 40
GRASS_MIN_VAL = 35


def grass_mask(frame, width=SMALL):
    """True where the (small copy of the) frame is grass. Returns (mask, scale)."""
    import cv2
    h, w = frame.shape[:2]
    scale = width / w
    small = cv2.resize(frame, (width, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    mask = ((hue >= GRASS_HUE[0]) & (hue <= GRASS_HUE[1])
            & (sat >= GRASS_MIN_SAT) & (val >= GRASS_MIN_VAL)).astype(np.uint8)
    # Fill holes left by players and white lines.
    kernel = np.ones((5, 5), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    return mask.astype(bool), scale


def top_edge(mask):
    """Per column: the top row of the grass that reaches down to the lower half
    of the picture (the pitch), or None. Green bits in the stands are skipped
    because they are not connected to the pitch below them."""
    h = mask.shape[0]
    start = int(0.75 * h)
    rows = []
    for col in mask.T:
        if not col[start]:
            rows.append(None)
            continue
        y = start
        while y > 0 and (col[y - 1] or (y > 1 and col[y - 2])):   # allow 1-pixel gaps
            y -= 1
        rows.append(y)
    return rows


def touchline_fit(mask, scale):
    """Fit a straight line to the grass's top edge (the far touchline).

    Returns (slope, intercept) in FULL-frame pixels (y = slope * x + intercept),
    or None when there isn't enough of an edge (close-ups, sky shots).
    slope > 0 means the edge drops toward the right of the screen.
    """
    rows = top_edge(mask)
    h = mask.shape[0]
    pts = [(x, y) for x, y in enumerate(rows)
           if y is not None and 0 < y < 0.6 * h and mask[min(h - 1, y + 3):y + 8, x].mean() > 0.8]
    if len(pts) < 0.4 * mask.shape[1]:
        return None
    xs, ys = np.array(pts, dtype=float).T
    for _ in range(2):                      # drop points far off the line (a player's head, a goal)
        slope, inter = np.polyfit(xs, ys, 1)
        resid = np.abs(ys - (slope * xs + inter))
        keep = resid <= max(2.0, 2.5 * np.median(resid))
        xs, ys = xs[keep], ys[keep]
    slope, inter = np.polyfit(xs, ys, 1)
    return float(slope), float(inter / scale)


def on_grass(mask, scale, x, y):
    """Is full-frame point (x, y) on the grass? (Players' feet, the ball.)"""
    h, w = mask.shape
    mx, my = int(x * scale), int(y * scale)
    if not (0 <= mx < w and 0 <= my < h):
        return False
    y0, y1 = max(0, my - 1), min(h, my + 2)
    x0, x1 = max(0, mx - 1), min(w, mx + 2)
    return bool(mask[y0:y1, x0:x1].any())


def scale_fit(persons):
    """Pixels per meter as a straight line of screen height: ppm(y) = a * y + b.

    Uses player box heights (feet at y + h). Returns (a, b) or None with too few
    players. Far players look smaller, so a is usually > 0.
    """
    if len(persons) < 4:
        return None
    feet = np.array([p[1] + p[3] for p in persons])
    ppm = np.array([p[3] / PLAYER_HEIGHT_M for p in persons])
    if np.ptp(feet) < 20:
        return 0.0, float(np.median(ppm))
    a, b = np.polyfit(feet, ppm, 1)
    if a < 0:                                # nonsense (too few or odd boxes): flat
        return 0.0, float(np.median(ppm))
    return float(a), float(b)


def ppm_at(fit, y):
    a, b = fit
    return max(1.0, a * y + b)


# ---------- camera aim from the lean of the pitch's stripes and lines ----------

def lean_angle(frame, mask, left=0.25, right=0.75):
    """Main lean (degrees from upright) of the lines that cross the pitch, in the
    middle part of the screen. Mowing stripes, the halfway line and the box
    lines all run goal-line direction, so they look upright when the camera
    looks straight across the pitch, lean like "/" (positive) when it looks
    toward the LEFT goal, and like "\\" (negative) toward the RIGHT goal.
    Returns None when there isn't enough grass to tell.
    """
    import cv2
    width = 480
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (width, max(1, int(h * width / w))), interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 1.5)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    m = cv2.resize(mask.astype(np.uint8), (gray.shape[1], gray.shape[0]),
                   interpolation=cv2.INTER_NEAREST)
    m = cv2.erode(m, np.ones((9, 9), np.uint8)).astype(bool)       # stay off the pitch edge
    m[:, :int(left * width)] = False
    m[:, int(right * width):] = False
    strength = np.hypot(gx, gy)
    angle = (np.degrees(np.arctan2(gy, gx)) + 90) % 180 - 90       # 0 = upright line
    use = m & (np.abs(angle) < MAX_LEAN) & (strength > 3)
    if use.sum() < 200:
        return None
    hist, edges = np.histogram(angle[use], bins=2 * MAX_LEAN, range=(-MAX_LEAN, MAX_LEAN),
                               weights=np.minimum(strength[use], 40))
    hist = np.convolve(hist, [1, 2, 3, 2, 1], "same")
    return float(edges[np.argmax(hist)] + 0.5)


MAX_LEAN = 72               # degrees; flatter edges are touchline-direction lines


def camera_aim(lean, meters_per_degree=None):
    """Pitch x (meters, 0 = left goal on screen) that the middle of the screen looks at.

    Measured on pro film: each degree of lean moves the aim about 0.35 m from
    midfield (lean 0 = midfield, about 65 degrees = halfway to the goal from
    the box edge). The number depends on how high and far back the camera is,
    so `calibrate` learns it per film.
    """
    if lean is None:
        return None
    k = meters_per_degree or DEFAULT_METERS_PER_DEGREE
    return float(np.clip(PITCH_LENGTH_M / 2 - k * lean, 0, PITCH_LENGTH_M))


DEFAULT_METERS_PER_DEGREE = 0.35


def halfway_line(frame, mask):
    """Find the halfway line: a long white line, nearly upright, that runs from
    the far touchline most of the way down the picture. (Box lines are shorter
    and, when they are on screen, lean a lot.) Returns (x_top, y_top, x_bottom,
    y_bottom) in full-frame pixels, or None.
    """
    import cv2
    width = 480
    h, w = frame.shape[:2]
    s = width / w
    small = cv2.resize(frame, (width, max(1, int(h * s))), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    field = cv2.resize(mask.astype(np.uint8), (small.shape[1], small.shape[0]),
                       interpolation=cv2.INTER_NEAREST)
    field = cv2.dilate(field, np.ones((5, 5), np.uint8))
    white = ((hsv[..., 1] < 60) & (hsv[..., 2] > 170) & (field > 0)).astype(np.uint8) * 255
    rows = np.flatnonzero(field.any(axis=1))
    if rows.size == 0:
        return None
    grass_height = rows[-1] - rows[0]
    segments = cv2.HoughLinesP(white, 1, np.pi / 180, threshold=40,
                               minLineLength=int(0.35 * grass_height), maxLineGap=12)
    best = None
    for x1, y1, x2, y2 in (segments.reshape(-1, 4) if segments is not None else []):
        if y1 > y2:
            x1, y1, x2, y2 = x2, y2, x1, y1
        if y2 - y1 < 0.35 * grass_height:
            continue
        if abs(np.degrees(np.arctan2(x2 - x1, y2 - y1))) > HALFWAY_MAX_LEAN:
            continue
        length = np.hypot(x2 - x1, y2 - y1)
        if best is None or length > best[0]:
            best = (length, (x1 / s, y1 / s, x2 / s, y2 / s))
    return best[1] if best else None


HALFWAY_MAX_LEAN = 35       # degrees from upright


def aim_from_halfway(line, fit, frame_w, frame_h):
    """Camera aim (pitch meters) from the halfway line: x = 52.5 m where the line is."""
    x1, y1, x2, y2 = line
    y = frame_h / 2
    x_at = x1 + (x2 - x1) * (y - y1) / (y2 - y1) if y2 != y1 else x1
    return float(np.clip(PITCH_LENGTH_M / 2 + (frame_w / 2 - x_at) / ppm_at(fit, y),
                         0, PITCH_LENGTH_M))


def calibrate(leans, min_frames=60):
    """Learn this film's meters-per-degree for camera_aim from all its leans.

    The camera reaches both penalty areas several times in a game, so the
    strongest leans (98th percentile) are taken as "looking at the box edge"
    (CAMERA_AIM_LIMIT m from midfield). Short films keep the default.
    """
    leans = [abs(v) for v in leans if v is not None]
    if len(leans) < min_frames:
        return DEFAULT_METERS_PER_DEGREE
    strong = float(np.percentile(leans, 98))
    if strong < 20:                           # camera hardly turns: keep the default
        return DEFAULT_METERS_PER_DEGREE
    return float(np.clip(CAMERA_AIM_LIMIT / strong, 0.25, 0.6))


def to_pitch(x, y, frame_w, touchline, fit, aim_x, near_y=None):
    """Full-frame pixel (x, y) of a player's feet or the ball -> pitch (0-100, 0-100).

    x: camera aim + horizontal distance from the screen middle, in meters.
    y: from the far touchline (0) to the near touchline (100). The near
       touchline is usually below the picture; it is placed where the depth in
       meters adds up to the pitch width.
    """
    slope, intercept = touchline
    ppm = ppm_at(fit, y)
    meters_x = aim_x + (x - frame_w / 2) / ppm
    far_y = slope * x + intercept
    meters_y = _depth_meters(far_y, y, fit)
    if near_y is not None and near_y > far_y:
        meters_y = PITCH_WIDTH_M * (y - far_y) / (near_y - far_y)
    px = 100 * meters_x / PITCH_LENGTH_M
    py = 100 * meters_y / PITCH_WIDTH_M
    return float(np.clip(px, 0, 100)), float(np.clip(py, 0, 100))


def _depth_meters(far_y, y, fit, step=4):
    """Meters from the far touchline down to screen row y.

    Walks down the screen adding up 1 / pixels-per-meter, because things lower
    on the screen are closer and bigger. Depth looks squashed by the camera's
    angle, so the result is stretched by a fixed factor (3.7, measured on
    pro broadcast film where both touchlines were visible; a guess elsewhere).
    """
    if y <= far_y:
        return 0.0
    rows = np.arange(far_y, y, step)
    meters = sum(step / ppm_at(fit, r) for r in rows)
    return float(min(PITCH_WIDTH_M, meters * DEPTH_STRETCH))


DEPTH_STRETCH = 3.7
