"""Kill-streak tracking, Medal-style: 2x, 3x, 4x, 5x... One clip per streak, at its final tier."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Streak:
    kills: list[float] = field(default_factory=list)   # timestamps (time.time())
    test: bool = False                                  # made of /hr test kills
    end_reason: str = ""                                # "timeout" | "death" | "stop"

    @property
    def tier(self) -> int:
        return len(self.kills)

    @property
    def first(self) -> float:
        return self.kills[0]

    @property
    def last(self) -> float:
        return self.kills[-1]


class StreakTracker:
    """A kill within `window` seconds of the previous kill extends the streak.

    The streak ends when `window` seconds pass with no kill, or when you die. The finished
    streak is returned once, whatever its tier; the caller decides whether it's worth a clip.
    """

    def __init__(self, window: float = 10.0):
        self.window = window
        self.current: Streak | None = None

    def on_kill(self, t: float, test: bool = False) -> Streak | None:
        """Record a kill. Returns a streak that this kill closed (too late to extend it)."""
        closed = self.tick(t)
        if self.current is None:
            self.current = Streak(test=test)
        self.current.kills.append(t)
        self.current.test = self.current.test or test
        return closed

    def on_death(self, t: float) -> Streak | None:
        closed = self.tick(t)
        if closed:
            return closed
        return self._end("death")

    def tick(self, t: float) -> Streak | None:
        if self.current and t - self.current.last > self.window:
            return self._end("timeout")
        return None

    def stop(self) -> Streak | None:
        return self._end("stop")

    def _end(self, reason: str) -> Streak | None:
        s, self.current = self.current, None
        if s:
            s.end_reason = reason
        return s
