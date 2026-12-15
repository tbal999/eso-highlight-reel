"""Real screen test: draw the strip in a window on the desktop, capture it, and run the watcher.

Needs an unlocked Windows desktop. Skipped elsewhere."""

import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="needs the Windows desktop")

from highlightreel.config import Config            # noqa: E402
from highlightreel.screen import Grabber            # noqa: E402
from highlightreel.strip import StripDecoder        # noqa: E402
from highlightreel.app import SessionLog, Watcher   # noqa: E402
from tests.helpers import strip_colors              # noqa: E402

X, Y, CELL = 40, 30, 9   # where the test window draws the strip, on the primary monitor
REGION = [30, 20, 230, 120]   # leaves out the corner, where a running ESO draws the real strip


@pytest.fixture(scope="module")
def strip_window():
    # One Tk for the whole module: the Store build of Python can't start Tk twice in a process.
    import tkinter as tk
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{CELL * 4}x{CELL}+{X}+{Y}")
    canvas = tk.Canvas(root, width=CELL * 4, height=CELL, highlightthickness=0, bd=0)
    canvas.pack()

    def show(seq, event):
        canvas.delete("all")
        for i, rgb in enumerate(strip_colors(seq, event)):
            color = "#%02x%02x%02x" % tuple(c * 255 for c in rgb)
            canvas.create_rectangle(i * CELL, 0, (i + 1) * CELL, CELL, fill=color, outline=color)
        root.update()
        time.sleep(0.15)          # let the compositor present it
        root.update()

    yield show
    root.destroy()


def _read(grabber, decoder, tries=20):
    for _ in range(tries):
        r = decoder.read(grabber.grab())
        if r:
            return r
        time.sleep(0.05)
    return None


@pytest.mark.parametrize("backend", ["dxcam", "mss"])
def test_capture_and_decode(strip_window, backend):
    g = Grabber(REGION, monitor=0, backend=backend)
    d = StripDecoder()
    try:
        for seq, event in [(0, "idle"), (1, "kill"), (2, "death"), (7, "test")]:
            strip_window(seq, event)
            r = _read(g, d)
            assert r is not None, f"strip not seen with {backend}"
            assert (r.seq, r.event) == (seq, event)
            assert abs(r.x - (X - REGION[0])) <= 1 and abs(r.cell - CELL) <= 1
    finally:
        g.close()


def test_screen_to_streak(strip_window, tmp_path):
    """Three kills drawn on screen become a 3x streak in the watcher (no OBS)."""
    cfg = Config(logs_dir=tmp_path)
    cfg.streak.window_s = 1.5
    log = SessionLog(tmp_path)
    w = Watcher(cfg, None, log)
    g = Grabber(REGION, monitor=0, backend="dxcam")
    d = StripDecoder()
    finished = []
    w._finished = lambda s: s and finished.append(s)   # capture instead of clipping
    try:
        seq = 0
        strip_window(seq, "idle")
        events = ["kill", "kill", "kill"]
        r = _read(g, d)
        w.on_reading(r.seq, r.event, time.time())
        for ev in events:
            seq = (seq + 1) % 8
            strip_window(seq, ev)
            r = _read(g, d)
            w.on_reading(r.seq, r.event, time.time())
        deadline = time.time() + 3
        while not finished and time.time() < deadline:
            w.tick(time.time())
            time.sleep(0.05)
    finally:
        g.close()
    assert len(finished) == 1 and finished[0].tier == 3


@pytest.mark.parametrize("backend", ["dxcam", "mss"])
def test_recovers_after_screen_change(strip_window, backend, monkeypatch):
    """The real capture is reopened after Windows takes it away, and after the screens change."""
    from highlightreel import screen
    said = []
    g = Grabber(REGION, monitor=0, backend=backend, say=said.append)
    d = StripDecoder()
    try:
        strip_window(1, "kill")
        assert _read(g, d)
        if backend == "dxcam":      # what dxcam sees when a screen is switched off
            old = g._cam
            monkeypatch.setattr(old._duplicator, "update_frame", lambda **_: False)
            assert g.grab() is None
            strip_window(2, "kill")
            assert _read(g, d).seq == 2
            assert g._cam is not old
        g._layout, g._next_check = ("other",), 0.0
        strip_window(3, "death")
        assert _read(g, d).seq == 3
        assert g._layout == screen.screen_layout() != ()
        assert "screens changed, reconnecting" in said
    finally:
        g.close()
