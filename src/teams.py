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
SHADE_L_WEIGHT = 0.3    # when asking "same shirt in other light?", lightness counts even less
GROUPS = 6              # color groups first found; shades of one kit are joined after
SAME_KIT = 30           # groups closer than this (shade distance) are one kit (GUESS)
MAX_ODD_PER_FRAME = 3   # referee + linesman + a goalkeeper; more "odd" shirts = players


def shirt_color_name(kit_text):
    """ "red shirts, white shorts (black sleeves)" -> "red" (None if unknown)."""
    text = (kit_text or "").lower()
    shirt_part = text.split("shirt")[0] if "shirt" in text else text
    for part in (shirt_part, text):
        found = [(part.find(name), -len(name), name) for name in KIT_RGB if name in part]
        if found:
            return min(found)[2]          # first mentioned; longest name wins a tie
    return None


def to_lab(rgb, l_weight=L_WEIGHT):
    """RGB (0-255, shape (..., 3)) -> weighted Lab, so distances match what eyes see."""
    import cv2
    arr = np.asarray(rgb, dtype=np.uint8).reshape(-1, 1, 3)
    lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
    lab[:, 0] *= l_weight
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


def best_kmeans(points, k, tries=4):
    """k-means from a few starts; keeps the tightest result."""
    best = None
    for seed in range(tries):
        centers, labels = kmeans(points, k, seed=seed)
        spread = float(((np.asarray(points) - centers[labels]) ** 2).sum())
        if best is None or spread < best[0]:
            best = (spread, centers, labels)
    return best[1], best[2]


def join_shades(centers, sizes):
    """Join color groups that are one kit in sun and shade. Returns a list of
    kits, each a list of group numbers, biggest kit first."""
    shade = centers.copy()
    shade[:, 0] *= SHADE_L_WEIGHT / L_WEIGHT
    kits = [[i] for i in range(len(centers))]

    def middle(kit):                    # size-weighted center, so shades don't chain
        weights = np.array([sizes[i] for i in kit], dtype=float) + 1e-9
        return (shade[kit] * weights[:, None]).sum(0) / weights.sum()
    while len(kits) > 1:
        gap, a, b = min((np.linalg.norm(middle(kits[a]) - middle(kits[b])), a, b)
                        for a in range(len(kits)) for b in range(a + 1, len(kits)))
        if gap >= SAME_KIT:
            break
        kits[a] += kits.pop(b)
    return sorted(kits, key=lambda kit: -sum(sizes[i] for i in kit))


class TeamModel:
    """Learned from one game's shirt colors; then labels each player box.

    1. All shirt colors fall into a few color groups (k-means).
    2. Groups that are the same shirt in sun and in shade are joined into kits.
    3. The two biggest kits are the teams; the coach's kit colors say which is
       which. Any other kit is "odd": referees, goalkeepers.
    4. In one frame at most MAX_ODD_PER_FRAME people can be odd (one referee,
       a linesman, a goalkeeper). If more look odd, the ones closest to a team
       color join that team: they are players in strange light.
    """

    def __init__(self, shirt_colors, analyzed_kit, other_kit):
        lab = to_lab(shirt_colors)
        centers, labels = best_kmeans(lab, GROUPS)
        sizes = np.bincount(labels, minlength=len(centers))
        kits = join_shades(centers, sizes)
        if len(kits) < 2:                       # only one kit seen: split the biggest groups
            order = list(np.argsort(-sizes))
            kits = [[order[0]], order[1:]]
        self.centers = centers
        self.group_kit = {}                     # color group -> team name or "odd"
        team_kits = self._name_kits(lab, labels, kits[:2], analyzed_kit, other_kit)
        for team, kit in team_kits.items():
            for g in kit:
                self.group_kit[g] = team
        for kit in kits[2:]:
            for g in kit:
                self.group_kit[g] = "odd"
        self.team_centers = {team: lab[np.isin(labels, kit)].mean(axis=0)
                             for team, kit in team_kits.items()}
        a, b = self.team_centers.values()
        self.separation = float(np.linalg.norm(a - b))       # how different the two kits look
        self.group_rgb = {team: self._center_rgb(shirt_colors, np.isin(labels, kit))
                          for team, kit in team_kits.items()}

    @staticmethod
    def _name_kits(lab, labels, two_kits, analyzed_kit, other_kit):
        """Which of the two team kits is the analyzed team, by the coach's kit colors."""
        names = [shirt_color_name(analyzed_kit), shirt_color_name(other_kit)]
        k0, k1 = two_kits
        if not all(names) or names[0] == names[1]:
            return {"analyzed_team": k0, "other_team": k1}      # can't tell: a guess
        c0, c1 = (lab[np.isin(labels, k)].mean(axis=0) for k in two_kits)
        ref = to_lab([KIT_RGB[n] for n in names])
        straight = np.linalg.norm(c0 - ref[0]) + np.linalg.norm(c1 - ref[1])
        swapped = np.linalg.norm(c1 - ref[0]) + np.linalg.norm(c0 - ref[1])
        if straight <= swapped:
            return {"analyzed_team": k0, "other_team": k1}
        return {"analyzed_team": k1, "other_team": k0}

    @staticmethod
    def _center_rgb(colors, pick):
        chosen = np.asarray(colors)[pick]
        return [int(v) for v in np.median(chosen, axis=0)] if len(chosen) else [128, 128, 128]

    def _nearest(self, shirt):
        """(kit of the nearest color group, nearest team, distance to that team)."""
        lab = to_lab([shirt])[0]
        group = int(np.argmin(np.linalg.norm(self.centers - lab, axis=1)))
        dists = {t: float(np.linalg.norm(c - lab)) for t, c in self.team_centers.items()}
        team = min(dists, key=dists.get)
        return self.group_kit[group], team, dists[team]

    def team_of(self, shirt):
        """ "analyzed_team", "other_team" or None (odd shirt: referee, goalkeeper).
        For one shirt on its own; label_frame is better for a whole frame."""
        if shirt is None:
            return None
        kit, _, _ = self._nearest(shirt)
        return None if kit == "odd" else kit

    def label_frame(self, shirts):
        """Labels for every person in one frame: "analyzed_team", "other_team",
        "odd" (referee or goalkeeper) or None (shirt not measured)."""
        out, odd = [], []
        for i, shirt in enumerate(shirts):
            if shirt is None:
                out.append(None)
                continue
            kit, team, dist = self._nearest(shirt)
            out.append(kit if kit != "odd" else team)
            if kit == "odd":
                odd.append((dist, i))
        for _, i in sorted(odd, reverse=True)[:MAX_ODD_PER_FRAME]:
            out[i] = "odd"                      # the most un-team-like stay odd
        return out

    def kits_look_alike(self):
        """True when the two kits are too similar on film to be told apart well."""
        return self.separation < 25
