"""The coach packet: one PDF to print, email or drop in the team group chat.

Pages (US Letter, always light so it prints cleanly):
  1. Summary: the 3 takeaways and the drill (same picks as the Summary tab).
  2. Game plan: exploit, counter, fix, set pieces, first 15 minutes.
  3. Opponent scouting page: key numbers, two field drawings, strengths/weaknesses.
  4. Our team page: the same, for our own film.

Built only with matplotlib (already used for the charts), so there is nothing
new to install. Usage:
    python -m src.coach_pdf --sample      # writes sample/reports/coach_packet.pdf
    python -m src.coach_pdf               # real games -> reports/coach_packet.pdf
"""
import argparse
import io
import textwrap
from datetime import date

import matplotlib
matplotlib.use("Agg")
import matplotlib.image as mpimg
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import FancyBboxPatch

from src import coach_summary, config, sample_data
from src import visualize as viz
from src.aggregate import team_profile
from src.insights import game_plan, strengths, weaknesses

PAGE_W, PAGE_H = 8.5, 11          # inches
MARGIN = 0.6
INK, INK_2, RULE = "#0b0b0b", "#52514e", "#c9c8c2"
ACCENT = viz.BLUE
KIND_COLOR = {"use": viz.BLUE, "watch": viz.ORANGE, "fix": "#5b5a55"}
WRAP = 112                        # characters per line of body text at 10 pt
BOTTOM = PAGE_H - 0.75            # text below this moves to a new page


FOOTER = ("Made with Sportive Scout from logged game film. 'Seen once' means check the film "
          "before acting on it. Film times are video times.")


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

    def text(self, s, size=10, color=INK, weight="normal", x=MARGIN, gap=0.06, wrap=None, style="normal"):
        """Write wrapped text and move the cursor below it."""
        width = wrap or int(WRAP * 10 / size)
        lines = []
        for para in str(s).split("\n"):
            lines += textwrap.wrap(para, width) or [""]
        line_h = size * 1.45 / 72
        for line in lines:
            if self.y + line_h > BOTTOM:
                self._continue()
            self.fig.text(*self._xy(x, self.y + line_h * 0.8), line, fontsize=size,
                          color=color, weight=weight, style=style, va="baseline")
            self.y += line_h
        self.y += gap

    def rule(self, gap=0.12):
        self.fig.add_artist(plt.Line2D([MARGIN / PAGE_W, 1 - MARGIN / PAGE_W],
                                       [1 - self.y / PAGE_H] * 2, color=RULE, lw=0.8))
        self.y += gap

    def box(self, top, bottom, color):
        """A thin colored bar on the left of a block, like a card edge."""
        x0, y0 = self._xy(MARGIN, bottom)
        self.fig.add_artist(FancyBboxPatch((x0, y0), 0.045 / PAGE_W, (bottom - top) / PAGE_H,
                                           boxstyle="square,pad=0", color=color,
                                           transform=self.fig.transFigure))

    def image(self, fig, x, w):
        """Place a matplotlib figure (rendered to PNG) at the cursor, w inches wide.
        Returns its height so two images can sit side by side."""
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        buf.seek(0)
        img = mpimg.imread(buf)
        h = w * img.shape[0] / img.shape[1]
        ax = self.fig.add_axes([x / PAGE_W, 1 - (self.y + h) / PAGE_H, w / PAGE_W, h / PAGE_H])
        ax.imshow(img)
        ax.axis("off")
        return h

    def _header(self, title, subtitle):
        self.fig.text(*self._xy(MARGIN, self.y + 0.12), "SPORTIVE SCOUT", fontsize=8,
                      color=ACCENT, weight="bold")
        self.fig.text(*self._xy(PAGE_W - MARGIN, self.y + 0.12), date.today().strftime("%b %d, %Y"),
                      fontsize=8, color=INK_2, ha="right")
        self.y += 0.25
        self.text(title, size=20, weight="bold", gap=0.02)
        if subtitle:
            self.text(subtitle, size=10, color=INK_2, gap=0.05)
        self.rule()

    def _save(self):
        self.fig.text(*self._xy(MARGIN, PAGE_H - 0.4), FOOTER, fontsize=7, color=INK_2)
        self.pdf.savefig(self.fig)
        plt.close(self.fig)

    def finish(self):
        self._save()




# ---------- page 1: summary ----------

def summary_page(pdf, us, them):
    pg = Page(pdf, f"{us['team']} vs {them['team']}",
              "Coach summary: the three things that matter most from the film, and one drill.")
    summary = coach_summary.build(us, them)
    if not summary["takeaways"]:
        pg.text("Nothing clear enough to call yet. Analyze more film of both teams.", size=11)
    for i, t in enumerate(summary["takeaways"], start=1):
        top = pg.y
        pg.text(t["label"].upper(), size=8, color=KIND_COLOR[t["kind"]], weight="bold",
                x=MARGIN + 0.2, gap=0.0)
        pg.text(f"{i}. {t['title']}", size=14, weight="bold", x=MARGIN + 0.2, gap=0.02, wrap=62)
        pg.text(t["action"], size=10.5, x=MARGIN + 0.2, gap=0.02)
        film = f". Check on film at {', '.join(t['timestamps'])}" if t["timestamps"] else ""
        pg.text(coach_summary.times_seen(t) + film, size=8.5, color=INK_2, x=MARGIN + 0.2,
                style="italic", gap=0.0)
        pg.box(top, pg.y, KIND_COLOR[t["kind"]])
        pg.y += 0.3
    d = summary["drill"]
    if d:
        pg.rule()
        top = pg.y
        pg.text(f"DRILL THIS WEEK  ·  {d['minutes']} MIN", size=8, color=viz.AQUA,
                weight="bold", x=MARGIN + 0.2, gap=0.0)
        pg.text(d["name"], size=14, weight="bold", x=MARGIN + 0.2, gap=0.0)
        pg.text(d["why"], size=8.5, color=INK_2, style="italic", x=MARGIN + 0.2, gap=0.08)
        for label, key in (("Set up", "setup"), ("How it works", "how"),
                           ("Coaching point", "point")):
            pg.text(f"{label}: {d[key]}", size=10, x=MARGIN + 0.2, gap=0.04)
        pg.box(top, pg.y, viz.AQUA)
    pg.finish()


# ---------- page 2: game plan ----------

def plan_page(pdf, us, them):
    plan = game_plan(us, them)
    pg = Page(pdf, "Game plan", f"How {us['team']} should play {them['team']}.")
    for note in plan["context"]:
        pg.text(note, size=9, color=INK_2, style="italic", gap=0.02)

    def section(title, matches, match_label):
        pg.y += 0.08
        pg.text(title, size=12, weight="bold", gap=0.04)
        if not matches:
            pg.text("Nothing clear yet; analyze more film.", size=9.5, color=INK_2)
        for m in matches[:3]:
            item = m["item"]
            pg.text(f"•  {item['title']} ({item['evidence']}): {item['action']}", size=9.5,
                    x=MARGIN + 0.1, gap=0.02)
            if m["matches"]:
                pg.text(f"{match_label}: {'; '.join(m['matches'])}", size=8.5, color=INK_2,
                        style="italic", x=MARGIN + 0.3, gap=0.02)

    section("Exploit their weaknesses", plan["exploit"], "Fits our strength")
    section("Counter their strengths", plan["counter"], "Danger, hits our weakness")
    if plan["fix"]:
        pg.y += 0.08
        pg.text("Our weaknesses they could target", size=12, weight="bold", gap=0.04)
        for w in plan["fix"][:3]:
            pg.text(f"•  {w['title']}: fix this in training this week.", size=9.5,
                    x=MARGIN + 0.1, gap=0.02)
    pg.y += 0.08
    pg.text("Set pieces", size=12, weight="bold", gap=0.04)
    for n in plan["set_pieces"]:
        pg.text(f"•  {n}", size=9.5, x=MARGIN + 0.1, gap=0.02)
    pg.y += 0.08
    pg.text("First 10-15 minutes checklist", size=12, weight="bold", gap=0.04)
    for c in plan["first_15"]:
        pg.text(f"☐  {c}", size=9.5, x=MARGIN + 0.1, gap=0.02)
    pg.finish()


# ---------- pages 3-4: team pages ----------

def _shots_known(p):
    return p.get("shots_counted", True) or p.get("close_looks")


def _stat_row(pg, p):
    poss = p["possession_pct"]
    stats = [("Possession", f"{poss:.0f}%" if poss is not None else "–"),
             # The free analysis doesn't see shots, so a 0 would be untrue.
             ("Shots", str(len(p["shots_for"])) if _shots_known(p) else "–"), ("Goals", str(len(p["goals_for"]))),
             ("Conceded", str(len(p["goals_against"]))),
             ("Minutes watched", f"{p['minutes_covered']:.0f}")]
    col = (PAGE_W - 2 * MARGIN) / len(stats)
    for i, (label, value) in enumerate(stats):
        x = MARGIN + i * col
        pg.fig.text(*pg._xy(x, pg.y + 0.32), value, fontsize=20, weight="bold", color=INK)
        pg.fig.text(*pg._xy(x, pg.y + 0.52), label.upper(), fontsize=7, color=INK_2)
    pg.y += 0.72


def _height(text, size, width_chars, gap):
    """How tall Page.text would make this block, in inches."""
    return len(textwrap.wrap(text, width_chars) or [""]) * size * 1.45 / 72 + gap


def _findings(pg, title, items, action_label, x, width_chars):
    """A column of findings. Columns sit side by side, so instead of running onto
    a new page, findings that don't fit are left out (the app has the full list)."""
    start = pg.y
    pg.text(title, size=11, weight="bold", x=x, gap=0.03)
    if not items:
        pg.text("Nothing clear enough to call yet.", size=9, color=INK_2, x=x, wrap=width_chars)
    for f in items[:3]:
        need = (_height(f"•  {f['title']} ({f['evidence']})", 9, width_chars, 0)
                + _height(f"{action_label}: {f['action']}", 8.5, width_chars, 0.06))
        if pg.y + need > BOTTOM:
            break
        pg.text(f"•  {f['title']} ({f['evidence']})", size=9, weight="bold", x=x,
                wrap=width_chars, gap=0.0)
        pg.text(f"{action_label}: {f['action']}", size=8.5, color=INK_2, x=x + 0.15,
                wrap=width_chars, gap=0.06)
    return pg.y - start


def team_page(pdf, p, role):
    pg = Page(pdf, f"{p['team']} ({role})",
              f"Scouting page from {p['minutes_covered']:.0f} minutes of film.")
    _stat_row(pg, p)
    viz.use_theme(False)
    half = (PAGE_W - 2 * MARGIN - 0.2) / 2
    img_w = 3.0                       # a bit under half, so the findings fit below
    lx, rx = MARGIN + (half - img_w) / 2, MARGIN + half + 0.2 + (half - img_w) / 2
    form = viz.formation_map(p["formation_out"], p["block_out_main"], "Shape without the ball",
                             observed=p.get("positions_out"))
    heat = viz.heat_map(p["heat_in"], "Where the ball is when they have it")
    h = max(pg.image(form, lx, img_w), pg.image(heat, rx, img_w))
    pg.y += h + 0.1
    turn = viz.count_map(p["turnovers"], "Where they lose the ball")
    shots = (viz.shot_map(p["shots_for"], "Shots taken") if _shots_known(p)
             else viz.heat_map(p["heat_out"], "Where the ball is when the others have it"))
    h = max(pg.image(turn, lx, img_w), pg.image(shots, rx, img_w))
    pg.y += h + 0.15
    top = pg.y
    _findings(pg, "Strengths", strengths(p), "How to stop it", MARGIN, 64)
    left_end = pg.y
    pg.y = top
    _findings(pg, "Weaknesses", weaknesses(p), "How to use it", MARGIN + half + 0.2, 64)
    pg.y = max(pg.y, left_end)
    pg.finish()


# ---------- the whole packet ----------

def build_pdf(us, them):
    """The packet as PDF bytes (for a download button or a file)."""
    was_dark = viz.DARK_MODE
    viz.use_theme(False)
    buf = io.BytesIO()
    try:
        with PdfPages(buf) as pdf:
            summary_page(pdf, us, them)
            plan_page(pdf, us, them)
            team_page(pdf, them, "opponent")
            team_page(pdf, us, "your team")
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
