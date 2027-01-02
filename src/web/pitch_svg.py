"""Pitch diagrams as SVG, drawn straight into the page: sharp at any size, readable
by screen readers, and easy to print. Every pitch shows the team attacking left to
right, its left touchline at the top. (src/visualize.py draws the PNGs for the PDF.)
"""
from markupsafe import Markup, escape

from src import config
from src.visualize import LENGTH, WIDTH, formation_spots

PAD = 2.5


def _pitch(inner, label, caption="", cls=""):
    """Grass, lines, then `inner` on top."""
    stripes = "".join(f'<rect class="stripe" x="{i * 17.5}" y="0" width="8.75" height="{WIDTH}"/>'
                      for i in range(6))
    lines = (f'<g class="lines"><rect x="0" y="0" width="{LENGTH}" height="{WIDTH}"/>'
             f'<path d="M52.5 0V{WIDTH}"/><circle cx="52.5" cy="34" r="9.15"/>'
             '<rect x="0" y="13.84" width="16.5" height="40.32"/>'
             '<rect x="0" y="24.84" width="5.5" height="18.32"/>'
             '<rect x="88.5" y="13.84" width="16.5" height="40.32"/>'
             '<rect x="99.5" y="24.84" width="5.5" height="18.32"/>'
             '<path d="M16.5 26.7a9.15 9.15 0 0 1 0 14.6M88.5 26.7a9.15 9.15 0 0 0 0 14.6"/></g>')
    svg = (f'<svg class="pitch {cls}" viewBox="{-PAD} {-PAD} {LENGTH + 2 * PAD} {WIDTH + 2 * PAD}" '
           f'role="img" aria-label="{escape(label)}"><rect class="grass" x="{-PAD}" y="{-PAD}" '
           f'width="{LENGTH + 2 * PAD}" height="{WIDTH + 2 * PAD}"/>{stripes}{inner}{lines}</svg>')
    svg = svg.replace(f"{inner}{lines}", f"{lines}{inner}") if 'class="over"' in inner else svg
    cap = f"<figcaption>{caption}</figcaption>" if caption else ""
    return Markup(f'<figure class="pitch-fig">{svg}{cap}</figure>')


def empty(message):
    return Markup(f'<div class="pitch-empty"><p>{escape(message)}</p></div>')


def heat(grid, label, who="us"):
    """6 x 4 zones, brighter = more of the time, with the share written in."""
    total = float(grid.sum())
    if not total:
        return empty("Not enough film with the ball in sight yet.")
    peak = float(grid.max())
    zw, zh = LENGTH / 6, WIDTH / 4
    cells = []
    for row in range(4):
        for col in range(6):
            v = float(grid[row, col])
            share = 100 * v / total
            strong = v > 0.55 * peak
            cells.append(f'<rect class="heat {who}" x="{col * zw:.2f}" y="{row * zh:.2f}" '
                         f'width="{zw:.2f}" height="{zh:.2f}" opacity="{0.92 * v / peak:.2f}"/>')
            if share >= 1:
                cells.append(f'<text class="pct{" strong" if strong else ""}" '
                             f'x="{(col + .5) * zw:.2f}" y="{(row + .5) * zh + 1.2:.2f}">'
                             f'{share:.0f}%</text>')
    r, c = divmod(int(grid.argmax()), 6)
    where = ("their own end", "their own half", "just inside their own half",
             "just past halfway", "the attacking third", "right by the goal")[c]
    side = ("left", "left of center", "right of center", "right")[r]
    return _pitch("".join(cells), f"{label}. Busiest zone: {where}, {side}, "
                  f"{100 * peak / total:.0f}% of the time.")


def dots(events, label, unit, who="us"):
    """One mark per event, spread out a little inside its zone."""
    placed = [e for e in events if e.get("zone") or e.get("xy")]
    if not placed:
        return empty(f"No {unit} seen yet.")
    marks, used = [], {}
    for e in placed:
        if e.get("xy"):
            x, y = e["xy"][0] * LENGTH / 100, e["xy"][1] * WIDTH / 100
        else:
            col, row = e["zone"]
            n = used.get((col, row), 0)
            used[(col, row)] = n + 1
            x = (col - 0.5) * LENGTH / 6 + ((n * 5) % 15 - 7) * 0.95
            y = (row - 0.5) * WIDTH / 4 + ((n * 7) % 13 - 6) * 1.05
        marks.append(f'<circle class="mark {who}" cx="{x:.1f}" cy="{y:.1f}" r="1.5"/>')
    return _pitch('<g class="over">' + "".join(marks) + "</g>",
                  f"{label}: {len(placed)} {unit}.")


def formation(shape, block, observed, label, who="us"):
    """Where each position stands: real averages when seen often enough."""
    spots, source = formation_spots(shape, block, observed)
    if not spots:
        return empty("The shape isn't clear yet. It needs moments with 8 or more of the "
                     "team in view.")
    marks = []
    for x, y, name in spots:
        px, py = x * LENGTH / 100, y * WIDTH / 100
        marks.append(f'<g transform="translate({px:.1f} {py:.1f})"><circle class="player {who}" '
                     f'r="3.4"/><text class="pos{" long" if len(name) > 2 else ""}" y="1">{escape(name)}</text></g>')
    shape_words = shape or "No single shape stood out"
    note = ("Average spots from the film" if source == "observed"
            else "Textbook spots for this shape")
    return _pitch('<g class="over">' + "".join(marks) + "</g>", f"{label}: {shape_words}.",
                  (f"<b>{escape(shape)}</b> " if shape else "No textbook shape. ") + note + (f", {block} block" if block else ""))


def shots(items, label, who="us"):
    """Filled star = goal, filled dot = on target, ring = off target or blocked."""
    placed = [s for s in items if s.get("xy")]
    if not placed:
        return None
    marks = []
    for s in placed:
        x, y = s["xy"][0] * LENGTH / 100, s["xy"][1] * WIDTH / 100
        if s.get("outcome") == "goal":
            marks.append(f'<path class="goal {who}" transform="translate({x:.1f} {y:.1f})" '
                         'd="M0-3 .9-1h2.1L1.3.5 1.9 2.7 0 1.4-1.9 2.7-1.3.5-3-1h2.1z"/>')
        else:
            kind = "mark" if s.get("outcome") == "on_target" else "ring"
            marks.append(f'<circle class="{kind} {who}" cx="{x:.1f}" cy="{y:.1f}" r="1.4"/>')
    goals = sum(s.get("outcome") == "goal" for s in items)
    return _pitch('<g class="over">' + "".join(marks) + "</g>",
                  f"{label}: {len(items)} shots, {goals} goals.")


def blank():
    """An empty pitch to press a spot on."""
    return _pitch("", "Pitch, attacking left to right")


def spot(shot, who):
    """A small pitch with one goal on it, the scoring team attacking left to right."""
    x, y = shot["xy"] if shot["team"] == "analyzed_team" else (100 - v for v in shot["xy"])
    star = (f'<path class="goal {who}" transform="translate({x * LENGTH / 100:.1f} '
            f'{y * WIDTH / 100:.1f}) scale(1.9)" d="M0-3 .9-1h2.1L1.3.5 1.9 2.7 0 1.4-1.9 2.7-1.3.5-3-1h2.1z"/>')
    return _pitch('<g class="over">' + star + "</g>", "Where it was scored from", cls="small")


FLOW_W, FLOW_H, FLOW_MID, FLOW_GAP = 1000, 300, 150, 46


def flow(bars, goals, names):
    """Which end the game was played at: bars up = at the goal the first team attacks,
    down = at the goal it defends. Goals sit on top as balls. One bar = 5 film minutes."""
    if len(bars) < 3:
        return None
    peak = max(0.25, max(abs(b["value"]) for b in bars))
    width = (FLOW_W - FLOW_GAP) / len(bars)
    place, marks, last = {}, [], {}
    for i, b in enumerate(bars):
        x = i * width + (FLOW_GAP if b["half"] == 2 else 0)
        place[i] = x
        h = max(3, abs(b["value"]) / peak * 92)
        up = b["value"] >= 0
        team = names["analyzed_team"] if up else names["other_team"]
        when = f'{config.format_time(b["from"])} to {config.format_time(b["to"])}'
        marks.append(f'<g class="bar"><title>{when}: mostly at the end {escape(team)} attack</title>'
                     f'<rect class="hit" x="{x:.1f}" y="0" width="{width:.1f}" height="{FLOW_H}"/>'
                     f'<rect class="{"us" if up else "them"}" x="{x + 2:.1f}" '
                     f'y="{FLOW_MID - h if up else FLOW_MID:.1f}" width="{width - 4:.1f}" '
                     f'height="{h:.1f}" rx="4"/></g>')
    for g in goals:
        i = next((i for i, b in enumerate(bars) if b["from"] <= g["video_seconds"] < b["to"]), None)
        if i is None:
            continue
        b = bars[i]
        x = place[i] + width * (g["video_seconds"] - b["from"]) / (b["to"] - b["from"])
        # two quick goals would print over each other, so the later one steps aside
        x = min(max(x, 14, last.get(g["ours"], -99) + 44), FLOW_W - 14)
        last[g["ours"]] = x
        y, line = (34, 46) if g["ours"] else (FLOW_H - 34, FLOW_H - 46)
        score = "{}\u2013{}".format(*g["running"])
        marks.append(f'<g class="goalmark {"us" if g["ours"] else "them"}"><title>Goal, '
                     f'{escape(g["name"])}, {escape(g["timestamp"])}</title>'
                     f'<path d="M{x:.1f} {line}V{FLOW_MID}"/><circle cx="{x:.1f}" cy="{y}" r="11"/>'
                     f'<text x="{x:.1f}" y="{y - 17 if g["ours"] else y + 31}">{score}</text></g>')
    half = next((place[i] for i, b in enumerate(bars) if b["half"] == 2), None)
    if half is not None:
        marks.append(f'<text class="half" x="{half - FLOW_GAP / 2:.1f}" y="{FLOW_MID + 6}">HT</text>')
    a, b = escape(names["analyzed_team"]), escape(names["other_team"])
    svg = (f'<svg class="flow" viewBox="0 0 {FLOW_W} {FLOW_H}" role="img" aria-label="Which end the '
           f'game was played at, five minutes at a time. Up: at the goal {a} attack. Down: at the goal '
           f'{b} attack."><path class="mid" d="M0 {FLOW_MID}H{FLOW_W}"/>{"".join(marks)}</svg>')
    return Markup(f'<figure class="flow-fig"><p class="end us"><i></i>{a} attacking</p>'
                  f'<div class="flow-scroll">{svg}</div><p class="end them"><i></i>{b} attacking</p></figure>')


# What a finding is about, as an area of the pitch (x, y, width, height in meters),
# from the attacking team's view.
AREAS = {"attack_left": (52.5, 0, 52.5, 20), "attack_right": (52.5, 48, 52.5, 20),
         "attack_center": (52.5, 20, 52.5, 28), "crosses": (80, 0, 25, 68),
         "shooting": (80, 12, 16, 44), "set_piece": (88.5, 13.84, 16.5, 40.32),
         "long_ball": (62, 6, 30, 56), "counter": (35, 8, 60, 52),
         "possession": (35, 4, 45, 60), "press": (70, 4, 35, 60),
         "few_chances": (80, 12, 25, 44), "solid_defense": (80, 12, 25, 44),
         "fouls": (66, 8, 24, 52), "finishing": (88.5, 13.84, 16.5, 40.32),
         "wasteful": (88.5, 13.84, 16.5, 40.32), "late": (52.5, 0, 52.5, 68)}


def finding_area(tags, who):
    """A small pitch showing where a takeaway happens, or None."""
    area = next((AREAS[t] for t in tags if t in AREAS), None)
    if area is None:
        return None
    x, y, w, h = area
    return _pitch(f'<rect class="area {who}" x="{x}" y="{y}" width="{w}" height="{h}" rx="1"/>',
                  "Where on the pitch this happens", cls="small")


def drill(players, moves=(), label="How it's set up"):
    """A practice drill: who stands where, and arrows for the key passes and runs.
    Spots are 0-100 along and across the pitch."""
    def at(x, y):
        return x * LENGTH / 100, y * WIDTH / 100
    marks = []
    for m in moves:
        (x1, y1), (x2, y2) = at(*m["from"]), at(*m["to"])
        far = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        if far < 1:
            continue
        ux, uy = (x2 - x1) / far, (y2 - y1) / far
        tip = f"M{x2:.1f} {y2:.1f}L{x2 - 2.6 * ux - 1.5 * uy:.1f} {y2 - 2.6 * uy + 1.5 * ux:.1f}" \
              f"L{x2 - 2.6 * ux + 1.5 * uy:.1f} {y2 - 2.6 * uy - 1.5 * ux:.1f}z"
        marks.append(f'<path class="move{" dash" if m["kind"] == "run" else ""}" d="M{x1:.1f} {y1:.1f}L{x2 - 2 * ux:.1f} '
                     f'{y2 - 2 * uy:.1f}"/><path class="tip" d="{tip}"/>')
    for p in players:
        x, y = at(p["x"], p["y"])
        who = {"them": "them", "keeper": "us keeper"}.get(p["team"], "us")
        marks.append(f'<circle class="player {who}" cx="{x:.1f}" cy="{y:.1f}" r="2.3"/>')
    return _pitch('<g class="over">' + "".join(marks) + "</g>", label)
