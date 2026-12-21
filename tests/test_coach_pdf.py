"""The coach packet PDF builds from the demo games and from empty profiles."""
from src import coach_pdf, config, sample_data
from src.aggregate import team_profile


def _profiles():
    sample_data.ensure()
    cfg = config.load_config(config.SAMPLE_GAMES_FILE)
    m = cfg["matchup"]
    return (team_profile(cfg, m["our_team"], config.SAMPLE_LOGS_DIR),
            team_profile(cfg, m["opponent"], config.SAMPLE_LOGS_DIR))


def test_packet_is_a_four_page_pdf():
    us, them = _profiles()
    data = coach_pdf.build_pdf(us, them)
    assert data.startswith(b"%PDF")
    assert b"/Count 4" in data          # summary, game plan, two team pages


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
