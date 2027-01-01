"""Formation drawing: shape strings, template spots, and observed positions."""
import matplotlib.pyplot as plt

from src import visualize as viz


def test_parse_shape():
    assert viz.parse_shape("4-2-3-1 high press") == [4, 2, 3, 1]
    assert viz.parse_shape("4-4-3") is None        # 11 outfield players: not a real shape
    assert viz.parse_shape(None) is None


def test_template_has_eleven_players_with_labels():
    spots = viz.formation_positions("4-3-3")
    labels = [label for *_, label in spots]
    assert len(spots) == 11
    assert labels.count("GK") == 1 and {"LB", "RB", "LW", "ST", "RW"} <= set(labels)


def test_block_moves_the_template():
    mid = viz.formation_positions("4-4-2", "mid")
    high = viz.formation_positions("4-4-2", "high")
    assert high[1][0] > mid[1][0]          # back line further up the field


def observed(n):
    return [(10 + i * 8, 50, f"P{i}", 5) for i in range(n)]


def test_observed_positions_used_when_enough():
    spots, source = viz.formation_spots("4-3-3", None, observed(8))
    assert source == "observed" and len(spots) == 8
    assert spots[0] == (10, 50, "P0")


def test_falls_back_to_template_when_few_observed():
    spots, source = viz.formation_spots("4-3-3", None, observed(3))
    assert source == "template" and len(spots) == 11


def test_nothing_to_draw():
    assert viz.formation_spots(None, None, []) == ([], None)


def test_formation_map_caption_says_where_dots_came_from():
    fig = viz.formation_map("4-3-3", None, "t", observed=observed(8))
    texts = [t.get_text() for t in fig.axes[0].texts]
    assert any("Average spots" in t for t in texts)
    plt.close(fig)
    fig = viz.formation_map("4-3-3", None, "t")
    assert any("not from player spots" in t.get_text() for t in fig.axes[0].texts)
    plt.close(fig)


def test_position_groups():
    assert viz.position_group("st") == "FWD"
    assert viz.position_group("RB") == "DEF"
    assert viz.position_group("AM") == "MID"
    assert viz.position_group("unknown") is None
