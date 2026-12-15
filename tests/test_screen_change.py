"""Screens switched off or on while we run, with a fake capture (the real one is in test_screen_live)."""

import numpy as np
import pytest

from highlightreel import screen


class Fake:
    """Stands in for Windows: how many screens there are, and whether opening a capture works."""

    def __init__(self):
        self.screens, self.broken, self.now, self.opened = 2, False, 0.0, []


@pytest.fixture
def desk(monkeypatch):
    d = Fake()

    def open_dxcam(grabber):
        if d.broken:
            raise OSError("Unspecified error")
        idx = grabber._pick(d.screens)
        d.opened.append(idx)

        class Cam:
            def grab(self, region):
                if idx >= d.screens or d.broken:
                    raise screen.ScreenLost("gone")
                return np.full((2, 2, 4), idx, np.uint8)

            def release(self):
                pass
        grabber._cam = Cam()

    monkeypatch.setattr(screen, "screen_layout", lambda: tuple(range(d.screens)))
    monkeypatch.setattr(screen.Grabber, "_open_dxcam", open_dxcam)
    monkeypatch.setattr(screen.time, "monotonic", lambda: d.now)
    return d


def test_falls_back_then_returns_to_chosen_monitor(desk):
    said = []
    g = screen.Grabber([0, 0, 2, 2], monitor=1, backend="dxcam", say=said.append)
    assert g.grab()[0, 0, 0] == 1
    desk.screens = 1                       # ESO's screen switched off
    assert g.grab() is None                # lost, no exception
    assert g.grab()[0, 0, 0] == 0          # reading the one that's left
    assert any("monitor 1 isn't there" in s for s in said)
    desk.screens, desk.now = 2, 5.0        # switched back on
    assert g.grab()[0, 0, 0] == 1
    assert desk.opened == [1, 0, 1]
    assert said[-1] == "back on monitor 1"


def test_keeps_retrying_while_nothing_can_be_read(desk):
    g = screen.Grabber([0, 0, 2, 2], backend="dxcam")
    desk.broken = True
    for desk.now in (0.1, 0.2, 0.3, 1.5, 3.0, 4.5):
        assert g.grab() is None
    assert g.problem == "Unspecified error"
    desk.broken, desk.now = False, 6.0
    assert g.grab() is not None
    assert g.problem is None


def test_starts_with_no_screen(desk):
    desk.broken = True
    g = screen.Grabber([0, 0, 2, 2], backend="dxcam")
    assert g.grab() is None and g.problem
    desk.broken, desk.now = False, 5.0
    assert g.grab() is not None
