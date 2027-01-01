"""The coach packet: one PDF to print, email or drop in the team group chat.

Pages (US Letter, always light so it prints cleanly):
  1. Summary: the 3 takeaways and the drill (same picks as the Summary page).
  2. The game, for each film: score, goals one by one, which way it went, numbers, and
     every chance and set piece someone marked.
  3. Game plan: attack, defend, fix, set pieces, first 15 minutes. With a lot to say,
     the bench checklist moves to a page of its own.
  4. Opponent scouting page: key numbers, two field drawings, strengths/weaknesses.
  5. Our team page: the same, for our own film.

Built only with matplotlib (already used for the charts), so there is nothing
new to install. Usage:
    python -m src.coach_pdf --sample      # writes sample/reports/coach_packet.pdf
    python -m src.coach_pdf               # real games -> reports/coach_packet.pdf
"""
import argparse
import io
from datetime import date

import matplotlib
matplotlib.use("Agg")
import matplotlib.image as mpimg
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Circle, FancyBboxPatch
from matplotlib.textpath import text_to_path

from src import coach_summary, config, sample_data, story
from src import visualize as viz
from src.aggregate import team_profile
from src.insights import game_plan, strengths, weaknesses

PAGE_W, PAGE_H = 8.5, 11          # inches
MARGIN = 0.6
TEXT_W = PAGE_W - 2 * MARGIN
INK, INK_2, RULE = "#12211B", "#51605A", "#D5DDD7"        # the website's colors
GREEN = "#1F5D43"
KIND_COLOR = {"use": GREEN, "watch": viz.ORANGE, "fix": INK}
BOTTOM = PAGE_H - 0.65            # text below this moves to a new page

FOOTER = ("Made with Sportive Scout. \u201cSeen once\u201d means watch it before you act on it. "
          "Times are film times.")

# The website's fonts, as files matplotlib can read (src/fonts).
FONTS = {name: font_manager.FontProperties(fname=str(config.ROOT / "src" / "fonts" / file))
         for name, file in (("wide", "wide-bold.ttf"), ("bold", "text-bold.ttf"),
                            ("normal", "text-regular.ttf"))}


def _font(weight, size):
    font = FONTS[weight].copy()
    font.set_size(size)
    return font


def wrap_lines(text, width, size, weight="normal"):
    """Break text into lines at most `width` inches wide, measured with the real font."""
    font, lines = _font(weight, size), []
    for para in str(text).split("\n"):
        line = ""
        for word in para.split():
            longer = f"{line} {word}".strip()
            if line and text_to_path.get_text_width_height_descent(longer, font, False)[0] > width * 72:
                lines.append(line)
                line = word
            else:
                line = longer
        lines.append(line)
    return lines


class Page:
    """One PDF page with a cursor that moves down as text is added.
    Positions are in inches from the top-left corner."""

    def __init__(self, pdf, title, subtitle=""):
        self.pdf, self.title = pdf, title
        self._start(title, subtitle)

    def _start(self, title, subtitle=""):
        self.fig = plt.figure(figsize=(PAGE_W, PAGE_H))
        self.fig.patch.set_facecolor("white")
        self.y = MARGIN
        self._header(title, subtitle)

    def _continue(self):
        """The text ran past the bottom: finish this page, start a follow-on one."""
        self._save()
        self._start(f"{self.title} (continued)")

    def _xy(self, x, y):
        return x / PAGE_W, 1 - y / PAGE_H

    def text(self, s, size=10, color=INK, weight="normal", x=MARGIN, gap=0.06, width=None):
        """Write wrapped text and move the cursor below it. weight: normal, bold or wide."""
        line_h = size * (1.2 if weight == "wide" else 1.42) / 72
        for line in wrap_lines(s, width or PAGE_W - MARGIN - x, size, weight):
            if self.y + line_h > BOTTOM:
                self._continue()
            self.fig.text(*self._xy(x, self.y + line_h * 0.8), line, color=color,
                          fontproperties=_font(weight, size), va="baseline")
            self.y += line_h
        self.y += gap

    def rule(self, gap=0.12):
        self.fig.add_artist(plt.Line2D([MARGIN / PAGE_W, 1 - MARGIN / PAGE_W],
                                       [1 - self.y / PAGE_H] * 2, color=RULE, lw=0.8))
        self.y += gap

    def dot(self, color, x, y):
        """The small colored dot in front of "Use this" and "Watch out"."""
        ax = self.fig.add_axes([x / PAGE_W, 1 - (y + 0.11) / PAGE_H, 0.11 / PAGE_W, 0.11 / PAGE_H])
        ax.add_patch(Circle((0.5, 0.5), 0.5, color=color))
        ax.axis("off")

    def checkbox(self, s):
        """A square to tick with a pen, and what to check."""
        _room(self, 0.5)
        x0, y0 = self._xy(MARGIN, self.y + 0.17)
        self.fig.add_artist(FancyBboxPatch((x0, y0), 0.14 / PAGE_W, 0.14 / PAGE_H, fill=False,
                                           boxstyle="square,pad=0", edgecolor=INK_2, lw=0.9,
                                           transform=self.fig.transFigure))
        self.text(s, size=10.5, x=MARGIN + 0.28, gap=0.09)

    def image(self, fig, x, w):
        """Place a matplotlib figure (rendered to PNG) at the cursor, w inches wide.
        Returns its height so two images can sit side by side."""
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=220, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        buf.seek(0)
        img = mpimg.imread(buf)
        h = w * img.shape[0] / img.shape[1]
        ax = self.fig.add_axes([x / PAGE_W, 1 - (self.y + h) / PAGE_H, w / PAGE_W, h / PAGE_H])
        ax.imshow(img)
        ax.axis("off")
        return h

    def _header(self, title, subtitle):
        base = self.y + 0.12
        self.fig.text(*self._xy(MARGIN, base), "Sportive Scout", color=GREEN,
                      fontproperties=_font("wide", 9))
        self.fig.text(*self._xy(PAGE_W - MARGIN, base), f"{date.today():%B} {date.today().day}, "
                      f"{date.today().year}", color=INK_2, ha="right",
                      fontproperties=_font("normal", 9))
        self.y += 0.38
        self.text(title, size=24, weight="wide", gap=0.05)
        if subtitle:
            self.text(subtitle, size=11, color=INK_2, gap=0.12)
        self.rule(0.24)

    def _save(self):
        self.fig.text(*self._xy(MARGIN, PAGE_H - 0.42), FOOTER, color=INK_2,
                      fontproperties=_font("normal", 8))
        self.pdf.savefig(self.fig)
        plt.close(self.fig)

    def finish(self):
        self._save()




# ---------- page 1: summary ----------

def summary_page(pdf, us, them):
    summary = coach_summary.build(us, them)
    found = summary["takeaways"]
    pg = Page(pdf, f"{us['team']} vs {them['team']}",
              "Three things for this week, and a drill." if len(found) == 3
              else "What stood out on film.")
    if not found:
        pg.text("Too little was seen clearly to say anything you could trust. "
                "Watch more film of both teams.", size=11)
    for t in found:
        pg.dot(KIND_COLOR[t["kind"]], MARGIN, pg.y + 0.045)
        pg.text(f"{t['label']}: {t['team']}", size=10, weight="bold", x=MARGIN + 0.2, gap=0.03)
        pg.text(t["title"], size=17, weight="wide", gap=0.07)
        pg.text(t["action"], size=11.5, gap=0.05)
        film = f". On film: {', '.join(t['timestamps'])}" if t["timestamps"] else ""
        pg.text(coach_summary.times_seen(t) + film, size=9.5, color=INK_2, gap=0.2)
        pg.rule(0.24)
    d = summary["drill"]
    if d:
        pg.text(f"Drill, {d['minutes']} minutes", size=10, weight="bold", color=GREEN, gap=0.03)
        pg.text(d["name"], size=17, weight="wide", gap=0.05)
        pg.text(d["why"], size=9.5, color=INK_2, gap=0.12)
        for label, key in (("Set up", "setup"), ("How it works", "how"), ("Say this", "point")):
            top = pg.y
            pg.text(label, size=10.5, weight="bold", gap=0)
            pg.y = top
            pg.text(d[key], size=10.5, x=MARGIN + 1.15, gap=0.08)
    pg.finish()


# ---------- page 2: the story of each game ----------

def goals_warning(s):
    """What a reader has to know before trusting the goals on this page, or None."""
    if s["missing"]:
        return (f"Not complete: the final score has {s['missing']} more "
                f"{'goal' if s['missing'] == 1 else 'goals'} than were found on film.")
    if s["extra"]:
        return "Not checked: more goals were found on film than the final score has."
    if not s["score_typed"]:
        return "Not checked against a final score, so goals may be missing."
    return None


def game_page(pdf, s):
    """One film told in order. Long games run on to a second page."""
    ours, theirs = s["names"]["analyzed_team"], s["names"]["other_team"]
    score = f"{s['final'][0]}\u2013{s['final'][1]}" if s["final"] else "vs"
    pg = Page(pdf, f"{ours} {score} {theirs}", s["headline"])
    if goals_warning(s):
        pg.text(goals_warning(s), size=10.5, weight="bold", gap=0.15)
    if s["goals"]:
        pg.text("Goal by goal", size=14, weight="wide", gap=0.08)
    for g in s["goals"]:
        how = f", {g['how'].lower()}" if g["how"] else ""
        check = " (found by the app, not checked)" if g.get("likely") else ""
        _timed(pg, g["timestamp"], f"{g['running'][0]}\u2013{g['running'][1]}  {g['name']}{how}{check}",
               g.get("note"))
    figure = viz.flow_chart(s["flow"], s["goals"], ours, theirs)
    if figure:
        pg.y += 0.12
        _room(pg, 2.7)
        pg.text("Which way it went", size=14, weight="wide", gap=0.02)
        pg.text("Five film minutes a bar. A tall bar means it was played near the goal that team "
                "attacks.", size=9.5, color=INK_2, gap=0.06)
        pg.y += pg.image(figure, MARGIN, TEXT_W) + 0.2
    _room(pg, 0.5 + 0.26 * len(s["numbers"]))
    pg.text("In numbers", size=14, weight="wide", gap=0.06)
    _row(pg, "", ("First half", "Second half", "Game"), "bold")
    for label, pairs in s["numbers"]:
        _row(pg, label, [f"{a} to {b}" for a, b in pairs])
    pg.text(f"{ours} first, then {theirs}.", size=9, color=INK_2, gap=0.2)
    if s["shots_counted"] and s["shots"]:
        _room(pg, 1.2)
        pg.text("Every chance", size=14, weight="wide", gap=0.08)
        for c in s["shots"]:
            how = story.moments.HOW.get(c.get("build_up"))
            _timed(pg, c["timestamp"], f"{s['names'][c['team']]}, {story.outcome_words(c).lower()}"
                   + (f", {how.lower()}" if how else ""), None if c.get("outcome") == "goal" else c.get("note"))
    _set_pieces(pg, s)
    pg.finish()


def _set_pieces(pg, s):
    """Both teams' corners, free kicks and penalties, side by side."""
    sides = [(name, [e for e in s["set_pieces"] if e["team"] == team])
             for team, name in s["names"].items()]
    longest = max(len(items) for _, items in sides)
    if not longest:
        return
    pg.y += 0.1
    _room(pg, min(8, 0.8 + 0.24 * longest))
    pg.text("Corners, free kicks and penalties", size=14, weight="wide", gap=0.08)
    top = pg.y
    for i, (name, items) in enumerate(sides):
        x, pg.y = MARGIN + i * TEXT_W / 2, top
        pg.text(name, size=10.5, weight="bold", x=x, gap=0.05)
        for e in items[:30]:                     # one page's worth; the website has them all
            line = pg.y
            pg.text(e["timestamp"], size=10, weight="bold", color=GREEN, x=x, gap=0)
            pg.y = line
            side = {"left": ", left", "right": ", right", "center": ", middle"}.get(e.get("side"), "")
            pg.text(e["label"] + side + (f": {e['result']}" if e["result"] else ""),
                    size=10, x=x + 0.7, gap=0.04)


def _room(pg, inches):
    """Start a new page when what comes next would be cut in two."""
    if pg.y + inches > BOTTOM:
        pg._continue()


def _timed(pg, time, head, note=None):
    """A film time on the left, what happened on the right."""
    lines = len(wrap_lines(note, TEXT_W - 0.75, 9.5)) if note else 0
    _room(pg, (10.5 + 9.5 * lines) * 1.42 / 72)
    top = pg.y
    pg.text(time, size=10.5, color=GREEN, weight="bold", gap=0)
    pg.y = top
    pg.text(head, size=10.5, weight="bold", x=MARGIN + 0.75, gap=0)
    if note:
        pg.text(note, size=9.5, color=INK_2, x=MARGIN + 0.75, gap=0)
    pg.y += 0.07


def _row(pg, label, cells, weight="normal"):
    top = pg.y
    pg.text(label, size=10.5, gap=0, width=3)
    for i, cell in enumerate(cells):
        pg.y = top
        pg.text(cell, size=10.5, weight=weight, x=MARGIN + 3.1 + i * 1.4, gap=0.05)


# ---------- page 3: game plan ----------

def plan_page(pdf, us, them):
    plan = game_plan(us, them)
    pg = Page(pdf, f"How to play {them['team']}")
    for note in plan["context"]:
        pg.text(note[:1].upper() + note[1:], size=9.5, color=INK_2, gap=0.04)
    pg.y += 0.14 if plan["context"] else 0

    def section(title, matches, match_label):
        pg.text(title, size=14, weight="wide", gap=0.08)
        if not matches:
            pg.text("Nothing clear enough to trust yet.", size=10.5, color=INK_2)
        for m in matches[:3]:
            item = m["item"]
            pg.text(item["action"], size=11, weight="bold", gap=0.02)
            pg.text(f"{item['title']} ({item['evidence']}).", size=10, color=INK_2, gap=0.02)
            if m["matches"]:
                pg.text(f"{match_label}: {'; '.join(m['matches'])}", size=10, color=GREEN, gap=0)
            pg.y += 0.12
        pg.y += 0.14

    section("When we attack", plan["exploit"], "This suits us")
    section("When we defend", plan["counter"], "Careful, this hits a weak spot of ours")
    if plan["fix"]:
        pg.text("Fix before the game", size=14, weight="wide", gap=0.08)
        for w in plan["fix"][:3]:
            pg.text(w["title"], size=11, gap=0.05)
        pg.y += 0.2
    pg.text("Set pieces", size=14, weight="wide", gap=0.08)
    for n in plan["set_pieces"]:
        pg.text(n, size=10.5, gap=0.04)
    pg.y += 0.2
    _room(pg, 1.5)
    pg.text("First 15 minutes", size=14, weight="wide", gap=0.04)
    pg.text("Tick these off from the bench. If one is wrong, change the plan.", size=10,
            color=INK_2, gap=0.1)
    for c in plan["first_15"]:
        pg.checkbox(c)
    pg.finish()


# ---------- last pages: both teams ----------

def _shots_known(p):
    return p.get("shots_counted", True) or p.get("close_looks")


def _stat_row(pg, p):
    """The big numbers. Only what was really seen: no "0 shots" when nobody counted."""
    poss = p["possession_pct"]
    presses = sum(e["type"] == "press" for e in p["events_for"])
    stats = [("with the ball", f"{poss:.0f}%" if poss is not None else None),
             ("shots", str(len(p["shots_for"])) if _shots_known(p) else None),
             ("times they pressed high", str(presses) if presses else None),
             ("goals, for and against", f"{len(p['goals_for'])}\u2013{len(p['goals_against'])}"),
             ("minutes watched", f"{p['minutes_covered']:.0f}")]
    stats = [s for s in stats if s[1] is not None]
    for i, (label, value) in enumerate(stats):
        x = MARGIN + i * TEXT_W / len(stats)
        pg.fig.text(*pg._xy(x, pg.y + 0.26), value, color=INK, fontproperties=_font("wide", 21))
        pg.fig.text(*pg._xy(x, pg.y + 0.46), label, color=INK_2, fontproperties=_font("normal", 9))
    pg.y += 0.68


def _findings(pg, title, items, action_label, x, width, theirs):
    """A column of findings. Columns sit side by side, so instead of running onto
    a new page, findings that don't fit are left out (the app has the full list)."""
    pg.text(title, size=13, weight="wide", x=x, gap=0.05)
    if not items:
        pg.text("Nothing stood out often enough to trust.", size=9.5, color=INK_2, x=x, width=width)
    for f in items[:3]:
        action = f"{action_label} {f['action']}" if theirs else f"{action_label} \u201c{f['action']}\u201d"
        lines = (len(wrap_lines(f["title"], width, 10.5, "bold")) * 10.5
                 + (len(wrap_lines(action, width, 9.5)) + 1) * 9.5) * 1.42 / 72
        if pg.y + lines > BOTTOM:
            break
        pg.text(f["title"], size=10.5, weight="bold", x=x, width=width, gap=0)
        pg.text(f["evidence"].capitalize(), size=9.5, color=GREEN, x=x, width=width, gap=0)
        pg.text(action, size=9.5, color=INK_2, x=x, width=width, gap=0.1)


def _drawings(p):
    """The four pitch drawings of a team page, leaving out what the film didn't show."""
    out = [viz.formation_map(p["formation_in"], None, "Shape with the ball",
                             observed=p.get("positions_in")),
           viz.formation_map(p["formation_out"], p["block_out_main"], "Shape without the ball",
                             observed=p.get("positions_out")),
           viz.heat_map(p["heat_in"], "Where the ball is when they have it")]
    if _shots_known(p):
        out.append(viz.shot_map(p["shots_for"], "Shots taken"))
    else:
        out.append(viz.heat_map(p["heat_out"], "Where the ball is when the others have it"))
    return out


def team_page(pdf, p, role):
    pg = Page(pdf, p["team"], f"{role}, from {p['minutes_covered']:.0f} minutes of film.")
    _stat_row(pg, p)
    viz.use_theme(False)
    gap, half = 0.3, (TEXT_W - 0.3) / 2
    figures = _drawings(p)
    for left, right in zip(figures[::2], figures[1::2]):
        pg.y += max(pg.image(left, MARGIN, half * 0.93),      # a bit smaller: findings fit below
                    pg.image(right, MARGIN + half + gap, half * 0.93)) + 0.08
    pg.y += 0.08
    top, theirs = pg.y, role == "The opponent"
    _findings(pg, "Strengths", strengths(p), "To stop it:" if theirs else "Opponents will try this:",
              MARGIN, half, theirs)
    left_end, pg.y = pg.y, top
    _findings(pg, "Weaknesses", weaknesses(p), "To use it:" if theirs else "Opponents will try this:",
              MARGIN + half + gap, half, theirs)
    pg.y = max(pg.y, left_end)
    pg.finish()


# ---------- the whole packet ----------

def build_pdf(us, them):
    """The packet as PDF bytes (for a download button or a file)."""
    was_dark = viz.DARK_MODE
    viz.use_theme(False)
    buf = io.BytesIO()
    try:
        with matplotlib.rc_context({"pdf.fonttype": 42}), PdfPages(buf) as pdf:
            summary_page(pdf, us, them)
            for s in story.games(us, them):
                game_page(pdf, s)
            plan_page(pdf, us, them)
            team_page(pdf, them, "The opponent")
            team_page(pdf, us, "Our team")
            info = pdf.infodict()
            info["Title"] = f"{us['team']} vs {them['team']}: coach packet"
            info["Author"] = "Sportive Scout"
    finally:
        viz.use_theme(was_dark)
    return buf.getvalue()


def main():
    parser = argparse.ArgumentParser(description="Write the coach packet PDF.")
    parser.add_argument("--sample", action="store_true", help="use the fake demo games")
    args = parser.parse_args()
    if args.sample:
        sample_data.ensure()
        cfg = config.load_config(config.SAMPLE_GAMES_FILE)
        logs, reports = config.SAMPLE_LOGS_DIR, config.SAMPLE_REPORTS_DIR
    else:
        cfg = config.load_config()
        logs, reports = config.LOGS_DIR, config.REPORTS_DIR
    m = cfg["matchup"]
    us, them = team_profile(cfg, m["our_team"], logs), team_profile(cfg, m["opponent"], logs)
    reports.mkdir(parents=True, exist_ok=True)
    out = reports / "coach_packet.pdf"
    out.write_bytes(build_pdf(us, them))
    print(f"Wrote {out.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
