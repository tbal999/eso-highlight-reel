"""Grab a small screen region as RGB, with dxcam (Desktop Duplication, fast) or mss as fallback."""

from __future__ import annotations

import numpy as np


class Grabber:
    def __init__(self, region: list[int], monitor: int = 0, backend: str = "auto"):
        self.region = tuple(int(v) for v in region)   # left, top, right, bottom
        self.monitor = monitor
        self.backend = None
        self._last = None
        errors = []
        if backend in ("auto", "dxcam"):
            try:
                import dxcam
                self._cam = dxcam.create(output_idx=monitor, output_color="BGRA")
                if self._cam is None:
                    raise RuntimeError("dxcam.create returned None")
                self.backend = "dxcam"
            except Exception as e:  # noqa: BLE001 - fall back to mss on any dxcam failure
                errors.append(f"dxcam: {e}")
                if backend == "dxcam":
                    raise
        if self.backend is None:
            import mss
            self._sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
            # Number monitors like dxcam does: primary first, then the rest left to right.
            mons = sorted(self._sct.monitors[1:], key=lambda m: (not m.get("is_primary", False), m["left"], m["top"]))
            mon = mons[monitor]
            left, top, right, bottom = self.region
            self._box = {"left": mon["left"] + left, "top": mon["top"] + top,
                         "width": right - left, "height": bottom - top}
            self.backend = "mss"
        self.errors = errors

    def grab(self) -> np.ndarray | None:
        """H x W x 3 RGB uint8. dxcam returns None when the screen hasn't changed; reuse the last frame."""
        if self.backend == "dxcam":
            frame = self._cam.grab(region=self.region)
            if frame is not None:
                self._last = frame[:, :, 2::-1]   # BGRA -> RGB
            return self._last
        shot = self._sct.grab(self._box)
        return np.asarray(shot)[:, :, 2::-1]   # BGRA -> RGB

    def close(self):
        if self.backend == "dxcam":
            try:
                self._cam.release()
            except Exception:  # noqa: BLE001
                pass
