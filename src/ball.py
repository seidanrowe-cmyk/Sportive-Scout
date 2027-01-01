"""A second look for the ball, for films where it is only a few pixels wide.

The player finder (src/detector.py) misses most balls that small. On open grass
the ball is easy to describe, though: a small, round, white spot, the right size
next to the players at that height of the picture, with nothing but plain grass
around it. That is all this looks for. It stays silent when the ball is at
someone's feet or on a line, because socks and paint look the same there.
"""
import numpy as np

from src import pitch

BALL_M = 0.22                 # a ball is 22 cm wide
SIZE_RANGE = (0.6, 1.9)       # seen width / expected width (blur makes it look bigger)
SCORE = 0.5                   # how sure a find counts, next to the player finder's scores
REACH = 31                    # pixels; anything wider than this is not a ball


def find(frame, mask, persons):
    """[(x, y, w, h, score)] of round white spots alone on the grass, brightest first."""
    import cv2
    fit = pitch.scale_fit([p[:4] for p in persons])
    if fit is None:
        return []
    h, w = frame.shape[:2]
    to_mask = mask.shape[1] / w
    white = cv2.morphologyEx(frame.min(axis=2), cv2.MORPH_TOPHAT, np.ones((REACH, REACH), np.uint8))
    marks = (white > 50).astype(np.uint8)
    for x, y, pw, ph in (p[:4] for p in persons):            # shirts, socks and boots
        edge = 0.12 * ph
        marks[max(0, int(y - edge)):int(y + ph + edge), max(0, int(x - edge)):int(x + pw + edge)] = 0
    count, labels, stats, _ = cv2.connectedComponentsWithStats(marks, connectivity=8)
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    turf = (hsv[..., 0] >= 30) & (hsv[..., 0] <= 90) & (hsv[..., 1] >= 40)
    small = cv2.resize(frame[..., 1], mask.shape[::-1], interpolation=cv2.INTER_AREA)
    usual = float(np.median(small[mask])) if mask.any() else 0.0
    out = []
    for i in range(1, count):
        x, y, bw, bh, area = (int(v) for v in stats[i])
        expected = BALL_M * pitch.ppm_at(fit, y + bh)
        size = (bw + bh) / 2
        if size < 4 or not SIZE_RANGE[0] * expected <= size <= SIZE_RANGE[1] * expected + 2:
            continue
        if max(bw, bh) > 1.7 * min(bw, bh) or area < 0.55 * bw * bh:
            continue                                         # not round
        if not pitch.on_grass(mask, to_mask, x + bw / 2, y + bh / 2):
            continue
        box = (x, y, bw, bh)
        if _alone_on_grass(box, frame, turf, white, usual, int(max(8, 1.3 * expected))):
            bright = float(white[labels == i].mean())
            out.append((bright, (*map(float, box), SCORE)))
    return [ball for _, ball in sorted(out, reverse=True)]


def _alone_on_grass(box, frame, turf, white, usual, reach):
    """Is the spot surrounded by plain, evenly lit grass (not leaves, lines or people)?"""
    x, y, w, h = box
    rows = slice(max(0, y - reach), y + h + reach)
    cols = slice(max(0, x - reach), x + w + reach)
    around = np.ones(turf[rows, cols].shape, bool)
    top, left = y - rows.start, x - cols.start
    around[max(0, top - 2):top + h + 2, max(0, left - 2):left + w + 2] = False
    green = frame[rows, cols, 1][around].astype(float)
    if white[y:y + h, x:x + w].max() < 90 or turf[rows, cols][around].mean() < 0.93:
        return False
    low, mid, high = np.percentile(green, (15, 50, 85))
    even = high - low <= 0.28 * mid                          # leaves and shadows are patchy
    lit = mid >= 0.45 * usual                                # dark trees behind the pitch
    return bool(even and lit and (white[rows, cols][around] > 50).mean() <= 0.04)
