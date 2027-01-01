"""Field drawings and charts (matplotlib).

Every drawing shows the analyzed team attacking left -> right, with their
left touchline at the top. Each function returns a matplotlib Figure; the
interface shows it and `save_all` writes PNGs to reports/.
"""
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import Arc, Circle, Rectangle

from src.aggregate import share

# The website's colors: pitch green for the team, orange for what to watch out for.
# They differ in brightness too, so they still read in black and white print.
LIGHT = {"SURFACE": "#ffffff", "LINE": "#9DB3A7", "TEXT": "#12211B", "TEXT_2": "#51605A",
         "GRAY": "#9AA69F", "ON_STRONG": "white",
         "GREENS": ["#F1F6F2", "#A9CDB6", "#3F8A66", "#174833"],
         "ORANGES": ["#fdf0ea", "#f2a07f", "#eb6834", "#8a3410"]}
DARK = {"SURFACE": "#111820", "LINE": "#3b4552", "TEXT": "#eceef1", "TEXT_2": "#a7afba",
        "GRAY": "#5d6773", "ON_STRONG": "#0b0b0b",
        "GREENS": ["#16212d", "#1f4f8c", "#3d8ae6", "#b5d5fa"],
        "ORANGES": ["#22191a", "#8a3a18", "#eb6834", "#f8c6ad"]}
GREEN, ORANGE, LIME = "#1F5D43", "#E4632F", "#7FA32B"


def use_theme(dark=False):
    """Switch every chart drawn after this call to the light or dark palette."""
    pal = DARK if dark else LIGHT
    g = globals()
    for key in ("SURFACE", "LINE", "TEXT", "TEXT_2", "GRAY", "ON_STRONG"):
        g[key] = pal[key]
    g["GREENS"] = LinearSegmentedColormap.from_list("greens", pal["GREENS"])
    g["ORANGES"] = LinearSegmentedColormap.from_list("oranges", pal["ORANGES"])
    g["DARK_MODE"] = dark


use_theme(False)

LENGTH, WIDTH = 105, 68     # pitch size in meters, for drawing


def to_pitch(x, y):
    """0-100 relative coordinates -> drawing coordinates."""
    return x * LENGTH / 100, y * WIDTH / 100


# ---------- the field ----------

def draw_pitch(ax):
    """Draw field markings; y grows downward so the team's left is on top."""
    ax.set_facecolor(SURFACE)
    kw = {"fill": False, "edgecolor": LINE, "linewidth": 1.2}
    ax.add_patch(Rectangle((0, 0), LENGTH, WIDTH, **kw))
    ax.plot([LENGTH / 2] * 2, [0, WIDTH], color=LINE, linewidth=1.2)
    ax.add_patch(Circle((LENGTH / 2, WIDTH / 2), 9.15, **kw))
    for x0, sign in ((0, 1), (LENGTH, -1)):
        ax.add_patch(Rectangle((x0, WIDTH / 2 - 20.16), sign * 16.5, 40.32, **kw))
        ax.add_patch(Rectangle((x0, WIDTH / 2 - 9.16), sign * 5.5, 18.32, **kw))
        ax.add_patch(Arc((x0 + sign * 11, WIDTH / 2), 18.3, 18.3,
                         theta1=-53 if sign == 1 else 127, theta2=53 if sign == 1 else 233,
                         edgecolor=LINE, linewidth=1.2))
    ax.set_xlim(-3, LENGTH + 3)
    ax.set_ylim(WIDTH + 3, -3)
    ax.set_aspect("equal")
    ax.axis("off")


def _figure(title=None):
    fig, ax = plt.subplots(figsize=(8, 5.6))
    fig.patch.set_facecolor(SURFACE)
    draw_pitch(ax)
    if title:
        ax.set_title(title, color=TEXT, fontsize=14, loc="left", pad=10, fontweight="bold")
    ax.annotate("They attack this way", xy=(LENGTH * 0.62, WIDTH + 2.2),
                xytext=(LENGTH * 0.38, WIDTH + 2.2), color=TEXT_2, fontsize=8,
                va="center", arrowprops={"arrowstyle": "->", "color": TEXT_2})
    return fig, ax


# ---------- heat maps ----------

def heat_map(grid, title, cmap=None, unit="Share of the time"):
    """6x4 zone heat map with the share of frames written in each zone."""
    cmap = cmap or GREENS
    fig, ax = _figure(title)
    total = grid.sum()
    if total == 0:
        _empty(ax)
        return fig
    pct = 100 * grid / total
    ax.imshow(pct, cmap=cmap, extent=(0, LENGTH, WIDTH, 0), alpha=0.9,
              vmin=0, vmax=max(pct.max(), 1), zorder=0)
    zw, zh = LENGTH / 6, WIDTH / 4
    for row in range(4):
        for col in range(6):
            value = pct[row, col]
            dark = value > pct.max() * 0.55
            ax.text((col + 0.5) * zw, (row + 0.5) * zh, f"{value:.0f}%",
                    ha="center", va="center", fontsize=9,
                    color=ON_STRONG if dark else TEXT_2)
    draw_pitch(ax)   # redraw lines on top of the colors
    ax.text(0, -1.5, unit, color=TEXT_2, fontsize=8)
    return fig


def count_map(events, title, cmap=None):
    """Heat map of where events happened (e.g. turnovers), by zone count."""
    cmap = cmap or ORANGES
    grid = np.zeros((4, 6))
    for e in events:
        if e.get("zone"):
            x, y = e["zone"]
            grid[y - 1, x - 1] += 1
    fig = heat_map(grid, title, cmap=cmap, unit=f"{int(grid.sum())} events with a known zone")
    return fig


# ---------- formation ----------

DEF_LABELS = {3: ["CB", "CB", "CB"], 4: ["LB", "CB", "CB", "RB"],
              5: ["LWB", "CB", "CB", "CB", "RWB"]}
MID_LABELS = {1: ["DM"], 2: ["CM", "CM"], 3: ["CM", "CM", "CM"],
              4: ["LM", "CM", "CM", "RM"], 5: ["LM", "CM", "CM", "CM", "RM"]}
FWD_LABELS = {1: ["ST"], 2: ["ST", "ST"], 3: ["LW", "ST", "RW"]}
BLOCK_SHIFT = {"low": -10, "mid": 0, "high": 10, None: 0}
LINE_SPREAD = {1: 0, 2: 34, 3: 56, 4: 72, 5: 80}   # how wide each line is, 0-100


def parse_shape(shape):
    """"4-2-3-1 high press" -> [4, 2, 3, 1]; None if no outfield numbers add to 10."""
    if not shape:
        return None
    lines = [int(n) for n in re.findall(r"\d", shape.split()[0])]
    return lines if sum(lines) == 10 and len(lines) >= 2 else None


def line_labels(count, index, n_lines):
    """Position labels for one line of the formation."""
    if index == 0:
        return DEF_LABELS.get(count, ["D"] * count)
    if index == n_lines - 1:
        return FWD_LABELS.get(count, ["F"] * count)
    if n_lines >= 4 and index == 1:
        return ["DM"] * count
    if n_lines >= 4 and index == n_lines - 2 and count == 3:
        return ["LW", "AM", "RW"]
    return MID_LABELS.get(count, ["M"] * count)


def formation_positions(shape, block=None):
    """[(x, y, label)] in 0-100 coordinates for a shape like "4-3-3"."""
    lines = parse_shape(shape)
    if not lines:
        return []
    shift = BLOCK_SHIFT.get(block, 0)
    spots = [(6, 50, "GK")]
    for i, count in enumerate(lines):
        x = 22 + i * (56 / (len(lines) - 1)) + shift
        labels = line_labels(count, i, len(lines))
        spread = LINE_SPREAD.get(count, 80)
        if "LW" in labels:
            spread = 68     # wingers stay wide
        for j in range(count):
            y = 50 if count == 1 else 50 - spread / 2 + j * spread / (count - 1)
            spots.append((x, y, labels[j]))
    return spots


MIN_OBSERVED_SPOTS = 6     # fewer observed positions than this -> fall back to the template


def formation_spots(shape, block=None, observed=None):
    """Spots to draw and where they came from.

    Uses the average logged player positions when there are enough of them
    (`observed` = [(x, y, label, frames)] from aggregate.average_positions);
    otherwise places dots from a template of the logged shape string.
    Returns ([(x, y, label)], "observed" | "template" | None).
    """
    if observed and len(observed) >= MIN_OBSERVED_SPOTS:
        return [(x, y, label) for x, y, label, _ in observed], "observed"
    spots = formation_positions(shape, block)
    return spots, ("template" if spots else None)


def formation_map(shape, block, title, observed=None):
    """Dots for each position: real average spots if logged, else a template."""
    fig, ax = _figure(title)
    spots, source = formation_spots(shape, block, observed)
    if not spots:
        _empty(ax, "No clear formation logged yet")
        return fig
    for x, y, label in spots:
        px, py = to_pitch(x, y)
        ax.add_patch(Circle((px, py), 3.4, facecolor=GREEN, edgecolor=SURFACE,
                            linewidth=1.5, zorder=3))
        ax.text(px, py, label, ha="center", va="center", fontsize=8.5,
                color="white", fontweight="bold", zorder=4)
    caption = (shape or "No textbook shape") + (f", {block} block" if block else "")
    if source == "observed":
        frames = max(f for *_, f in observed)
        caption += f". Average spots from {frames} moments"
    else:
        caption += ". Drawn from the shape, not from player spots"
    ax.text(0, -1.5, caption, color=TEXT_2, fontsize=9)
    return fig


# ---------- shots ----------

POSITION_GROUPS = {"FWD": ("Forward", GREEN), "MID": ("Midfielder", ORANGE),
                   "DEF": ("Defender", LIME)}
FORWARDS = {"ST", "CF", "F", "LW", "RW", "SS", "LS", "RS"}
DEFENDERS = {"CB", "LCB", "RCB", "LB", "RB", "LWB", "RWB", "D", "GK"}


def position_group(position):
    """Map a position label to Forward / Midfielder / Defender / None."""
    p = (position or "").upper()
    if p in FORWARDS:
        return "FWD"
    if p in DEFENDERS:
        return "DEF"
    if p and p != "UNKNOWN":
        return "MID"
    return None


FLOW_UP, FLOW_DOWN = "#00673F", "#E8743B"      # checked: told apart by color-blind readers


def flow_chart(bars, goals, ours, theirs):
    """Which end the game was played at, five minutes a bar (see story.flow)."""
    if len(bars) < 3:
        return None
    fig, ax = plt.subplots(figsize=(10, 2.5))
    gap = [0.6 if b["half"] == 2 else 0 for b in bars]
    peak = max(0.25, max(abs(b["value"]) for b in bars))
    for i, b in enumerate(bars):
        ax.bar(i + gap[i], b["value"] / peak, width=0.88,
               color=FLOW_UP if b["value"] >= 0 else FLOW_DOWN)
    last = {}
    for g in goals:
        i = next((i for i, b in enumerate(bars) if b["from"] <= g["video_seconds"] < b["to"]), None)
        if i is None:
            continue
        side = 1 if g["ours"] else -1
        x = i + gap[i] - 0.5 + (g["video_seconds"] - bars[i]["from"]) / (bars[i]["to"] - bars[i]["from"])
        x = last[side] = max(x, last.get(side, -9) + 0.8)        # two quick goals: side by side
        ax.plot([x, x], [0, side * 1.25], color="#12211B", lw=1, ls=":")
        ax.plot(x, side * 1.3, "o", ms=9, mfc="white", mec="#12211B", mew=2.5)
        ax.text(x, side * 1.72, "{}\u2013{}".format(*g["running"]), ha="center", va="center",
                fontsize=10, color="#12211B")
    ax.axhline(0, color="#51605A", lw=1)
    half = next((i for i, b in enumerate(bars) if b["half"] == 2), None)
    if half:
        ax.text(half - 0.2, 0.08, "HT", ha="center", fontsize=9, color="#51605A")
    ax.text(-0.5, 2.25, f"{ours} attacking", fontsize=10, color="#12211B", fontweight="bold")
    ax.text(-0.5, -2.1, f"{theirs} attacking", fontsize=10, color="#12211B", fontweight="bold")
    ax.set_ylim(-2.15, 2.5)
    ax.set_xlim(-0.7, len(bars) + 0.5)
    ax.axis("off")
    return fig


def shot_map(shots, title, against=False):
    """Shots by spot. Color = shooter's position group, shape = outcome."""
    fig, ax = _figure(title)
    placed = [s for s in shots if s.get("xy")]
    if not shots:
        _empty(ax, "No shots logged")
        return fig
    for s in placed:
        px, py = to_pitch(*s["xy"])
        group = position_group(s.get("position"))
        color = GRAY if against or group is None else POSITION_GROUPS[group][1]
        if s.get("outcome") == "goal":
            ax.scatter(px, py, marker="*", s=320, color=color, edgecolor=SURFACE,
                       linewidth=1.5, zorder=4)
        elif s.get("outcome") == "on_target":
            ax.scatter(px, py, s=90, color=color, edgecolor=SURFACE, linewidth=2, zorder=3)
        else:
            ax.scatter(px, py, s=90, facecolor="none", edgecolor=color, linewidth=2, zorder=3)
    _shot_legend(ax, against)
    missing = len(shots) - len(placed)
    note = f"{len(shots)} shots, {sum(s.get('outcome') == 'goal' for s in shots)} goals"
    if missing:
        note += f" ({missing} without a known spot)"
    ax.text(0, -1.5, note, color=TEXT_2, fontsize=8)
    return fig


def _shot_legend(ax, against):
    handles = [plt.scatter([], [], marker="*", s=160, color=TEXT_2, label="Goal"),
               plt.scatter([], [], s=50, color=TEXT_2, label="On target"),
               plt.scatter([], [], s=50, facecolor="none", edgecolor=TEXT_2, label="Off target / blocked")]
    if not against:
        handles += [plt.scatter([], [], s=50, color=c, label=name)
                    for name, c in POSITION_GROUPS.values()]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.02), ncol=3,
              frameon=False, fontsize=8, labelcolor=TEXT_2)


# ---------- simple bar charts ----------

def bar_chart(counts, title, xlabel, color=GREEN, as_percent=False):
    """Horizontal bars, biggest first, value written at the end of each bar."""
    items = [(k, v) for k, v in counts.items() if k]
    fig, ax = plt.subplots(figsize=(6, max(1.6, 0.5 * len(items) + 0.8)))
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    ax.set_title(title, color=TEXT, fontsize=12, loc="left")
    if not items:
        _empty(ax, "Nothing logged yet")
        ax.axis("off")
        return fig
    items.sort(key=lambda kv: kv[1])
    labels, values = zip(*items)
    ax.barh(labels, values, color=color, height=0.6, edgecolor=SURFACE, linewidth=2)
    for i, v in enumerate(values):
        ax.text(v, i, f" {v:.0f}%" if as_percent else f" {v}", va="center",
                fontsize=9, color=TEXT_2)
    ax.set_xlabel(xlabel, color=TEXT_2, fontsize=9)
    ax.tick_params(colors=TEXT_2, labelsize=9, length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_xlim(0, max(max(values), 1) * 1.18)
    ax.xaxis.set_visible(False)
    fig.tight_layout()
    return fig


def side_chart(counter, title):
    """Left / center / right share as bars."""
    pct = {side.capitalize(): share(counter, side) for side in ("left", "center", "right")}
    return bar_chart(pct, title, "% of frames", as_percent=True)


def possession_chart(profile):
    """One bar split between the team and their opponent."""
    pct = profile.get("possession_pct")
    fig, ax = plt.subplots(figsize=(6, 1.3))
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    ax.axis("off")
    ax.set_title("Possession", color=TEXT, fontsize=12, loc="left")
    if pct is None:
        _empty(ax, "Nothing logged yet")
        return fig
    ax.barh([0], [pct], color=GREEN, height=0.5, edgecolor=SURFACE, linewidth=2)
    ax.barh([0], [100 - pct], left=[pct], color=GRAY, height=0.5, edgecolor=SURFACE, linewidth=2)
    ax.text(1, 0, f"{profile['team']}  {pct:.0f}%", va="center", color="white", fontsize=9)
    ax.text(99, 0, f"Opponents  {100 - pct:.0f}%", va="center", ha="right", color=TEXT, fontsize=9)
    ax.set_xlim(0, 100)
    fig.tight_layout()
    return fig


def _empty(ax, message="Nothing logged yet"):
    ax.text(0.5, 0.5, message, transform=ax.transAxes, ha="center", va="center",
            color=TEXT_2, fontsize=11)


# ---------- everything for one team ----------

def team_figures(p):
    """All figures for a team profile, keyed by a short name."""
    name = p["team"]
    return {
        "formation_in": formation_map(p["formation_in"], None, f"{name}: shape with the ball",
                                      observed=p.get("positions_in")),
        "formation_out": formation_map(p["formation_out"], p["block_out_main"],
                                       f"{name}: shape without the ball",
                                       observed=p.get("positions_out")),
        "heat_all": heat_map(p["heat_all"], f"{name}: where the ball is (all frames)"),
        "heat_in": heat_map(p["heat_in"], f"{name}: ball location when they have it"),
        "heat_out": heat_map(p["heat_out"], f"{name}: ball location when opponents have it",
                             cmap=ORANGES),
        "shots_for": shot_map(p["shots_for"], f"{name}: shots taken"),
        "shots_against": shot_map(p["shots_against"], f"{name}: shots conceded", against=True),
        "turnovers": count_map(p["turnovers"], f"{name}: where they lose the ball"),
        "goals_by_position": bar_chart(p["goals_by_position"], f"{name}: goals by position", "goals"),
        "attack_side": side_chart(p["attack_side"], f"{name}: final-third attacks by side"),
        "possession": possession_chart(p),
    }


def save_all(p, out_dir):
    """Write every figure for a team as PNG. Returns {name: path}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify(p["team"])
    paths = {}
    was_dark = DARK_MODE
    use_theme(False)                 # printed reports are always light
    try:
        for key, fig in team_figures(p).items():
            path = out_dir / f"{slug}_{key}.png"
            fig.savefig(path, dpi=130, bbox_inches="tight", facecolor=SURFACE)
            plt.close(fig)
            paths[key] = path
    finally:
        use_theme(was_dark)
    return paths


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
