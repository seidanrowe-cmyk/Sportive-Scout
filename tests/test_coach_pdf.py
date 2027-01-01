"""The coach packet PDF builds from the demo games and from empty profiles."""
import re

from src import coach_pdf, config, sample_data
from src.aggregate import team_profile


def _profiles():
    sample_data.ensure()
    cfg = config.load_config(config.SAMPLE_GAMES_FILE)
    m = cfg["matchup"]
    return (team_profile(cfg, m["our_team"], config.SAMPLE_LOGS_DIR),
            team_profile(cfg, m["opponent"], config.SAMPLE_LOGS_DIR))


def test_packet_is_a_short_pdf():
    us, them = _profiles()
    data = coach_pdf.build_pdf(us, them)
    assert data.startswith(b"%PDF")
    pages = int(re.search(rb"/Count (\d+)", data).group(1))
    assert 6 <= pages <= 10      # summary, two games (1-3 each), game plan (1-2), two teams


def test_long_text_moves_to_a_new_page(tmp_path):
    from matplotlib.backends.backend_pdf import PdfPages
    with PdfPages(tmp_path / "t.pdf") as pdf:
        pg = coach_pdf.Page(pdf, "Long")
        for _ in range(120):
            pg.text("A line of text that keeps going.")
        pg.finish()
        assert pdf.get_pagecount() >= 2


def test_chart_theme_is_restored():
    from src import visualize as viz
    us, them = _profiles()
    viz.use_theme(True)
    try:
        coach_pdf.build_pdf(us, them)
        assert viz.DARK_MODE is True
    finally:
        viz.use_theme(False)


def test_wrapped_lines_fit_the_page_width():
    lines = coach_pdf.wrap_lines("Move the ball quickly past their first line " * 6, 4, 11)
    font = coach_pdf._font("normal", 11)
    widths = [coach_pdf.text_to_path.get_text_width_height_descent(l, font, False)[0] / 72 for l in lines]
    assert len(lines) > 2 and max(widths) <= 4
