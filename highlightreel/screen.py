"""Grab a small screen region as RGB, with dxcam (Desktop Duplication, fast) or mss as fallback.

Screens can come and go while we run (switched off, unplugged, resolution change). The grabber
notices, reopens the capture, and returns None until it can see again instead of raising."""

from __future__ import annotations

import ctypes
import logging
import time
from typing import Callable

import numpy as np

LAYOUT_CHECK_S = 1.0    # how often to look for screens added, removed or resized
RETRY_S = 1.0           # wait between attempts to reopen the capture


class ScreenLost(Exception):
    """The screen we were reading changed or went away."""


def screen_layout() -> tuple:
    """The rectangles of all active screens. Changes when one is added, removed, moved or resized."""
    from ctypes import wintypes
    rects = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                               ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def add(_mon, _dc, rect, _data):
        r = rect.contents
        rects.append((r.left, r.top, r.right, r.bottom))
        return True

    ctypes.windll.user32.EnumDisplayMonitors(None, None, proto(add), 0)
    return tuple(sorted(rects))


def _fresh_dxcam_factory():
    """dxcam lists the screens once, at import, and never again. Make it list them anew."""
    import dxcam
    logging.getLogger("dxcam").setLevel(logging.ERROR)    # we report screen changes ourselves
    dxcam.Singleton._instances.pop(dxcam.DXFactory, None)
    factory = dxcam.DXFactory()
    setattr(dxcam, "__factory", factory)
    return factory


def _raise_lost():
    raise ScreenLost("the screen changed")


class Grabber:
    def __init__(self, region: list[int], monitor: int = 0, backend: str = "auto",
                 say: Callable[[str], None] = print):
        self.region = tuple(int(v) for v in region)   # left, top, right, bottom
        self.monitor = monitor          # the one asked for
        self.active_monitor = monitor   # the one being read: 0 while the one asked for is missing
        self.backend = None
        self.errors = []
        self._say = say
        self._cam = self._sct = self._last = None
        self._open = False
        self.problem: str | None = None    # why the screen can't be read right now
        self._retry_at = 0.0
        if backend in ("auto", "dxcam"):
            try:
                self._start("dxcam")
            except Exception as e:  # noqa: BLE001 - fall back to mss on any dxcam failure
                self.errors.append(f"dxcam: {e}")
                self.close()
        if self.backend is None and backend != "dxcam":
            try:
                self._start("mss")
            except Exception as e:  # noqa: BLE001
                self.errors.append(f"mss: {e}")
                self.close()
        if self.backend is None:           # no screen at all yet: grab() keeps trying
            self.backend = "mss" if backend == "mss" else "dxcam"
            self.problem = self.errors[-1]

    def _start(self, backend: str):
        self._layout = screen_layout()    # before opening, so a change during it is still noticed
        self._next_check = time.monotonic() + LAYOUT_CHECK_S
        was = self.active_monitor
        (self._open_dxcam if backend == "dxcam" else self._open_mss)()
        self.backend = backend
        self._open = True
        if self.active_monitor != was and self.active_monitor != self.monitor:
            self._say(f"monitor {self.monitor} isn't there, reading monitor {self.active_monitor} instead")
        elif self.active_monitor != was:
            self._say(f"back on monitor {self.active_monitor}")

    def _pick(self, count: int) -> int:
        if count == 0:
            raise ScreenLost("no active screen")
        self.active_monitor = self.monitor if self.monitor < count else 0
        return self.active_monitor

    def _open_dxcam(self):
        factory = _fresh_dxcam_factory()
        idx = self._pick(len(factory.outputs[0]) if factory.outputs else 0)
        cam = factory.create(output_idx=idx, output_color="BGRA")
        # dxcam's own recovery works from its old list of screens: it raises, or retries forever.
        cam._recover_output = _raise_lost
        self._cam = cam

    def _open_mss(self):
        import mss
        self._sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        # Number monitors like dxcam does: primary first, then the rest left to right.
        mons = sorted(self._sct.monitors[1:], key=lambda m: (not m.get("is_primary", False), m["left"], m["top"]))
        mon = mons[self._pick(len(mons))]
        left, top, right, bottom = self.region
        self._box = {"left": mon["left"] + left, "top": mon["top"] + top,
                     "width": right - left, "height": bottom - top}

    def grab(self) -> np.ndarray | None:
        """H x W x 3 RGB uint8, or None while there's nothing to read (a screen change in progress)."""
        now = time.monotonic()
        if self._open and now >= self._next_check:
            self._next_check = now + LAYOUT_CHECK_S
            if screen_layout() != self._layout:
                self._say("screens changed, reconnecting")
                self.close()
        if not self._open:
            if now < self._retry_at:
                return None
            try:
                self._start(self.backend)
            except Exception as e:  # noqa: BLE001 - keep trying: the screen may be back in a moment
                self.close()
                self._retry_at = now + RETRY_S
                self.problem = str(e)
                return None
            self.problem = None
        try:
            return self._read()
        except Exception:  # noqa: BLE001 - reopened on the next call, which reports if that fails too
            self.close()
            return None

    def _read(self) -> np.ndarray | None:
        if self.backend == "dxcam":
            # dxcam returns None when the screen hasn't changed; reuse the last frame.
            frame = self._cam.grab(region=self.region)
            if frame is not None:
                self._last = frame[:, :, 2::-1]   # BGRA -> RGB
            return self._last
        shot = self._sct.grab(self._box)
        return np.asarray(shot)[:, :, 2::-1]   # BGRA -> RGB

    def close(self):
        cam, sct = self._cam, self._sct
        self._cam = self._sct = self._last = None
        self._open = False
        try:
            if cam is not None:
                cam.release()
            if sct is not None:
                sct.close()
        except Exception:  # noqa: BLE001 - the screen it belonged to may be gone
            pass
