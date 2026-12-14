import numpy as np
import pytest

from highlightreel.strip import StripDecoder, classify
from tests.helpers import busy_background, draw_strip, scaled


@pytest.mark.parametrize("seq", range(8))
@pytest.mark.parametrize("event", ["idle", "kill", "death", "test", "duel_start", "duel_won", "duel_lost"])
def test_every_seq_and_event(seq, event):
    img = draw_strip(np.zeros((40, 100, 3), np.uint8), 0, 0, 8, seq, event)
    r = StripDecoder().read(img)
    assert (r.seq, r.event, r.x, r.cell) == (seq, event, 0, 8)


def test_found_on_busy_background_at_offset():
    img = draw_strip(busy_background(), 37, 50, 10, 5, "kill")
    r = StripDecoder().read(img)
    assert (r.seq, r.event, r.x, r.cell) == (5, "kill", 37, 10)
    assert 50 <= r.y < 60


@pytest.mark.parametrize("factor", [0.8, 1.0, 1.25, 1.33, 1.5, 2.0])
def test_ui_scaling_and_soft_edges(factor):
    img = draw_strip(busy_background(), 20, 30, 8, 6, "death")
    r = StripDecoder().read(scaled(img, factor))
    assert r is not None, f"not found at scale {factor}"
    assert (r.seq, r.event) == (6, "death")


def test_dimmed_colours_still_read():
    # e.g. gamma or a slightly darker display: 'on' channels at ~200 instead of 255
    img = draw_strip(np.full((40, 100, 3), 30, np.uint8), 4, 4, 8, 4, "test", level=200)
    r = StripDecoder().read(img)
    assert (r.seq, r.event) == (4, "test")


def test_no_strip():
    assert StripDecoder().read(busy_background()) is None
    assert StripDecoder().read(None) is None


def test_covered_strip_is_rejected():
    img = draw_strip(np.zeros((40, 100, 3), np.uint8), 0, 0, 8, 1, "kill")
    img[:, 24:32] = 128          # a semi-transparent menu over the event cell
    assert StripDecoder().read(img) is None


def test_tracks_changes_and_moves():
    d = StripDecoder()
    a = draw_strip(np.zeros((60, 200, 3), np.uint8), 0, 0, 8, 1, "kill")
    assert d.read(a).seq == 1
    b = draw_strip(np.zeros((60, 200, 3), np.uint8), 0, 0, 8, 2, "death")
    assert (d.read(b).seq, d.read(b).event) == (2, "death")
    moved = draw_strip(np.zeros((60, 200, 3), np.uint8), 90, 30, 12, 3, "kill")
    r = d.read(moved)
    assert (r.seq, r.x, r.cell) == (3, 90, 12)


def test_classify():
    assert classify((250, 10, 240)) == (1, 0, 1)
    assert classify((128, 0, 0)) is None
