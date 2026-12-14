"""Cut the saved replay down to the streak and give it a name."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import imageio_ffmpeg

from .streak import Streak

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def duration(path: Path) -> float:
    """Length of a video in seconds, from ffmpeg's header dump."""
    p = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                       creationflags=_NO_WINDOW)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    if not m:
        raise RuntimeError(f"couldn't read the length of {path}:\n{p.stderr[-800:]}")
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(s)


@dataclass
class Moment:
    """Something worth a clip: footage wanted from `start` to `end` (wall-clock seconds)."""
    start: float
    end: float
    label: str            # goes in the file name, e.g. "3x-kill" or "duel-won"
    stamp: float          # time shown in the file name (first kill, duel start)
    test: bool = False

    @classmethod
    def from_streak(cls, s: Streak, pre: float, post: float) -> "Moment":
        return cls(s.first - pre, s.last + post, f"{s.tier}x-kill", s.first, s.test)


def window(m: Moment, file_end: float, file_len: float) -> tuple[float, float]:
    """(start offset in the file, length) covering m.start .. m.end, clamped to the footage.

    file_end is the wall-clock time the replay was saved (the end of its footage)."""
    file_start = file_end - file_len
    want_start = max(m.start, file_start)
    want_end = min(m.end, file_end)
    return want_start - file_start, max(0.5, want_end - want_start)


def clip_name(m: Moment) -> str:
    stamp = datetime.fromtimestamp(m.stamp).strftime("%H-%M-%S")
    return f"{stamp}_{m.label}" + ("_test" if m.test else "")


def out_path(clips_dir: Path, m: Moment, ext: str = ".mp4") -> Path:
    day = clips_dir / datetime.fromtimestamp(m.stamp).strftime("%Y-%m-%d")
    day.mkdir(parents=True, exist_ok=True)
    base = clip_name(m)
    p = day / f"{base}{ext}"
    n = 2
    while p.exists():
        p = day / f"{base}_{n}{ext}"
        n += 1
    return p


def trim(src: Path, dst: Path, start: float, length: float) -> None:
    """Stream copy (no re-encode). Seeking before -i snaps to the keyframe at or before `start`,
    so the clip may begin up to one keyframe interval early; it never cuts the first kill."""
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
           "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{length:.3f}",
           "-map", "0", "-c", "copy", "-avoid_negative_ts", "make_zero"]
    if dst.suffix.lower() == ".mp4":
        cmd += ["-movflags", "+faststart"]
    cmd.append(str(dst))
    p = subprocess.run(cmd, capture_output=True, text=True, creationflags=_NO_WINDOW)
    if p.returncode != 0 or not dst.exists():
        raise RuntimeError(f"ffmpeg trim failed ({p.returncode}): {p.stderr[-800:]}")
