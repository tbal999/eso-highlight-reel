"""Find and decode the HighlightReel addon's colour strip in a screen grab.

Strip, left to right, one square cell each:
    [magenta] [cyan]   marker
    [sequence]         one of 8 colours, counter 0-7, bumped on every event
    [event]            blue idle, green kill, red death, yellow test kill,
                       white duel started, cyan duel won, magenta duel lost

Colours are corners of the RGB cube, so each channel is just "low" or "high"; anything in
between (blur, a menu drawn over it, a different screen) reads as "no strip".
Keep these tables in step with addon/HighlightReel/HighlightReel.lua.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

LOW = 70     # a channel at or below this is "off"
HIGH = 185   # at or above this is "on"

SEQ_COLORS = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1),
              (1, 1, 0), (0, 1, 1), (1, 0, 1), (1, 1, 1)]
EVENT_COLORS = {(0, 0, 1): "idle", (0, 1, 0): "kill", (1, 0, 0): "death", (1, 1, 0): "test",
                (1, 1, 1): "duel_start", (0, 1, 1): "duel_won", (1, 0, 1): "duel_lost"}
MAGENTA = (1, 0, 1)
CYAN = (0, 1, 1)


@dataclass(frozen=True)
class Reading:
    seq: int
    event: str          # idle | kill | death | test | duel_start | duel_won | duel_lost
    x: int              # left edge of the marker, in the grabbed image
    y: int              # vertical centre of the strip
    cell: float         # cell width in pixels (fractional when the UI is scaled)


def classify(px) -> tuple[int, int, int] | None:
    """Map one RGB pixel to an RGB-cube corner, or None if any channel is in between."""
    out = []
    for c in px[:3]:
        c = int(c)
        if c <= LOW:
            out.append(0)
        elif c >= HIGH:
            out.append(1)
        else:
            return None
    return tuple(out)


def _mask(img: np.ndarray, color: tuple[int, int, int]) -> np.ndarray:
    m = np.ones(img.shape[:2], dtype=bool)
    for ch, on in enumerate(color):
        m &= (img[:, :, ch] >= HIGH) if on else (img[:, :, ch] <= LOW)
    return m


def _runs(row: np.ndarray):
    """Yield (start, end) of each run of True in a 1-D bool array."""
    padded = np.concatenate(([False], row, [False]))
    d = np.diff(padded.astype(np.int8))
    starts = np.flatnonzero(d == 1)
    ends = np.flatnonzero(d == -1)
    return zip(starts, ends)


class StripDecoder:
    """Finds the strip once, then re-reads it at the same place while it stays valid."""

    def __init__(self):
        self._pos: tuple[int, int, float] | None = None   # x, y, cell

    def read(self, img: np.ndarray) -> Reading | None:
        """img: H x W x 3 RGB uint8."""
        if img is None:
            return None
        if self._pos:
            r = self._read_at(img, *self._pos)
            if r:
                return r
            self._pos = None
        r = self._search(img)
        if r:
            self._pos = (r.x, r.y, r.cell)
        return r

    def _read_at(self, img, x, y, cell) -> Reading | None:
        h, w = img.shape[:2]
        centres = [x + int(cell * (k + 0.5)) for k in range(4)]
        if cell < 2:
            return None
        if y < 0 or y >= h or centres[-1] >= w:
            return None
        cols = [classify(img[y, cx]) for cx in centres]
        if cols[0] != MAGENTA or cols[1] != CYAN:
            return None
        if cols[2] is None or cols[3] not in EVENT_COLORS:
            return None
        return Reading(SEQ_COLORS.index(cols[2]), EVENT_COLORS[cols[3]], x, y, cell)

    def _search(self, img) -> Reading | None:
        mag = _mask(img, MAGENTA)
        if not mag.any():
            return None
        cyan = _mask(img, CYAN)
        w = img.shape[1]
        for yy in np.flatnonzero(mag.any(axis=1)):
            for x0, x1 in _runs(mag[yy]):
                x0, x1 = int(x0), int(x1)
                if x1 - x0 < 2:
                    continue
                # The cyan cell starts right after the magenta one; up to 2 blended pixels
                # (scaled UI) may sit between them.
                cy_start = next((x for x in range(x1, min(x1 + 3, w)) if cyan[yy, x]), None)
                if cy_start is None:
                    continue
                cy_len = 0
                while cy_start + cy_len < w and cyan[yy, cy_start + cy_len]:
                    cy_len += 1
                # Cell pitch = magenta start to cyan start (blended edges make run lengths short).
                # The cyan run may be longer than one cell when the sequence colour is cyan too.
                cell = float(cy_start - x0)
                if cy_len < cell - max(2, cell / 4):
                    continue
                # vertical extent of the magenta cell, measured down its middle column
                col = mag[:, x0 + (x1 - x0) // 2]
                bottom = int(yy)
                while bottom + 1 < len(col) and col[bottom + 1]:
                    bottom += 1
                r = self._read_at(img, x0, (int(yy) + bottom) // 2, cell)
                if r:
                    return r
        return None
