"""Tells the two teams apart by shirt color.

For every player box the middle of the shirt is measured (grass pixels left
out). Over the whole game those colors fall into a few groups: one per team,
plus referees and goalkeepers. The two biggest groups are the teams, and the
kit colors the coach picked ("red shirts") decide which group is which.

Works well when the two kits look different on film (red vs white). Similar
kits (dark blue vs black) get mixed up; the app then says so (`separation`).
"""
import numpy as np

# Rough on-film color of each kit color the app offers (RGB).
KIT_RGB = {
    "white": (225, 225, 225), "black": (35, 35, 40), "red": (190, 35, 45),
    "dark blue": (35, 50, 120), "light blue": (120, 170, 220), "green": (40, 140, 70),
    "yellow": (235, 215, 50), "orange": (235, 125, 35), "purple": (105, 55, 140),
    "maroon": (110, 30, 45), "gray": (130, 130, 135), "grey": (130, 130, 135),
    "pink": (235, 130, 175), "gold": (200, 160, 60), "navy": (30, 40, 80),
    "blue": (40, 80, 170), "lime": (170, 230, 60), "sky blue": (120, 170, 220),
}
L_WEIGHT = 0.6          # lightness counts a bit less than hue (sun vs shadow)
GROUPS = 4              # two teams + referees + goalkeepers/others


def shirt_color_name(kit_text):
    """ "red shirts, white shorts (black sleeves)" -> "red" (None if unknown)."""
    text = (kit_text or "").lower()
    shirt_part = text.split("shirt")[0] if "shirt" in text else text
    for part in (shirt_part, text):
        found = [(part.find(name), -len(name), name) for name in KIT_RGB if name in part]
        if found:
            return min(found)[2]          # first mentioned; longest name wins a tie
    return None


def to_lab(rgb):
    """RGB (0-255, shape (..., 3)) -> weighted Lab, so distances match what eyes see."""
    import cv2
    arr = np.asarray(rgb, dtype=np.uint8).reshape(-1, 1, 3)
    lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
    lab[:, 0] *= L_WEIGHT
    return lab


def shirt_rgb(frame, box, grass_rgb):
    """Median color of the shirt part of a player box, or None.

    Takes the upper body (15-45% down the box, the middle half across) and
    drops pixels that look like the grass behind the player.
    """
    x, y, w, h = (int(round(v)) for v in box[:4])
    y0, y1 = y + int(0.15 * h), y + int(0.45 * h)
    x0, x1 = x + int(0.25 * w), x + int(0.75 * w)
    patch = frame[max(0, y0):max(0, y1), max(0, x0):max(0, x1)].reshape(-1, 3)
    if len(patch) < 6:
        return None
    if grass_rgb is not None:
        dist = np.abs(patch.astype(np.int16) - np.asarray(grass_rgb, np.int16)).sum(axis=1)
        patch = patch[dist > 60]
    if len(patch) < 4:
        return None
    return [int(v) for v in np.median(patch, axis=0)]


def grass_color(frame, mask, scale):
    """Typical grass color in this frame (median of grass pixels)."""
    import cv2
    h, w = mask.shape
    small = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)
    pixels = small[mask]
    return [int(v) for v in np.median(pixels, axis=0)] if len(pixels) else None


def kmeans(points, k, iters=25, seed=0):
    """Plain k-means. Returns (centers, labels)."""
    rng = np.random.default_rng(seed)
    points = np.asarray(points, dtype=np.float32)
    k = min(k, len(points))
    # k-means++ start: spread the first centers out
    centers = [points[rng.integers(len(points))]]
    for _ in range(1, k):
        d = np.min([((points - c) ** 2).sum(1) for c in centers], axis=0)
        centers.append(points[rng.choice(len(points), p=d / d.sum())] if d.sum() else points[0])
    centers = np.array(centers)
    for _ in range(iters):
        labels = np.argmin(((points[:, None] - centers[None]) ** 2).sum(2), axis=1)
        new = np.array([points[labels == i].mean(0) if (labels == i).any() else centers[i]
                        for i in range(k)])
        if np.allclose(new, centers):
            break
        centers = new
    return centers, labels


class TeamModel:
    """Learned from one game's shirt colors; then labels each player box."""

    def __init__(self, shirt_colors, analyzed_kit, other_kit):
        lab = to_lab(shirt_colors)
        centers, labels = kmeans(lab, GROUPS)
        sizes = np.bincount(labels, minlength=len(centers))
        big_two = list(np.argsort(-sizes)[:2])
        self.centers = centers
        self.team_groups = self._name_groups(centers, big_two, analyzed_kit, other_kit)
        a, b = (centers[i] for i in big_two)
        self.separation = float(np.linalg.norm(a - b))       # how different the two kits look
        spread = [np.linalg.norm(lab[labels == i] - centers[i], axis=1) for i in big_two]
        self.max_dist = float(np.mean([np.percentile(s, 90) for s in spread if len(s)]) * 2.0)
        self.group_rgb = {team: self._center_rgb(shirt_colors, labels, i)
                          for team, i in self.team_groups.items()}

    @staticmethod
    def _name_groups(centers, big_two, analyzed_kit, other_kit):
        """Which of the two big groups is the analyzed team, by the coach's kit colors."""
        names = [shirt_color_name(analyzed_kit), shirt_color_name(other_kit)]
        g0, g1 = big_two
        if not all(names) or names[0] == names[1]:
            return {"analyzed_team": g0, "other_team": g1}      # can't tell: a guess
        ref = to_lab([KIT_RGB[n] for n in names])
        straight = np.linalg.norm(centers[g0] - ref[0]) + np.linalg.norm(centers[g1] - ref[1])
        swapped = np.linalg.norm(centers[g1] - ref[0]) + np.linalg.norm(centers[g0] - ref[1])
        if straight <= swapped:
            return {"analyzed_team": g0, "other_team": g1}
        return {"analyzed_team": g1, "other_team": g0}

    @staticmethod
    def _center_rgb(colors, labels, group):
        pick = np.asarray(colors)[labels == group]
        return [int(v) for v in np.median(pick, axis=0)] if len(pick) else [128, 128, 128]

    def team_of(self, shirt):
        """ "analyzed_team", "other_team" or None (referee, goalkeeper, unsure)."""
        if shirt is None:
            return None
        lab = to_lab([shirt])[0]
        dists = np.linalg.norm(self.centers - lab, axis=1)
        best = int(np.argmin(dists))
        if dists[best] > self.max_dist:
            return None
        for team, group in self.team_groups.items():
            if group == best:
                return team
        return None

    def kits_look_alike(self):
        """True when the two kits are too similar on film to be told apart well."""
        return self.separation < 25
