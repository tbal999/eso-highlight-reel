import subprocess
from datetime import datetime

import pytest

from highlightreel import clip
from highlightreel.streak import Streak


def test_window_inside_buffer():
    # replay saved at t=1000 holding 120 s (880..1000); kills at 950, 955, 960
    m = clip.Moment.from_streak(Streak(kills=[950, 955, 960]), pre=5, post=4)
    start, length = clip.window(m, 1000, 120)
    assert start == pytest.approx(65)      # 945 - 880
    assert length == pytest.approx(19)     # 945 .. 964


def test_window_streak_longer_than_buffer():
    m = clip.Moment.from_streak(Streak(kills=[850, 990]), pre=5, post=4)
    start, length = clip.window(m, 1000, 120)
    assert start == 0
    assert length == pytest.approx(114)    # 880 .. 994


def test_window_whole_duel():
    # 100 s duel from 850 to 950, pre 5 / post 4; replay of 180 s saved at 960
    m = clip.Moment(850 - 5, 950 + 4, "duel-won", 850)
    start, length = clip.window(m, 960, 180)
    assert start == pytest.approx(65)      # 845 - 780
    assert length == pytest.approx(109)    # 845 .. 954


def test_names():
    first = datetime(2026, 12, 13, 21, 4, 55).timestamp()
    assert clip.clip_name(clip.Moment.from_streak(Streak(kills=[first, first + 3, first + 6]), 5, 4)) == "21-04-55_3x-kill"
    assert clip.clip_name(clip.Moment.from_streak(Streak(kills=[first, first + 1], test=True), 5, 4)) == "21-04-55_2x-kill_test"
    assert clip.clip_name(clip.Moment(first - 5, first + 90, "duel-lost", first)) == "21-04-55_duel-lost"


def test_out_path_never_overwrites(tmp_path):
    t = datetime(2026, 12, 13, 21, 4, 55).timestamp()
    m = clip.Moment.from_streak(Streak(kills=[t, t]), 5, 4)
    a = clip.out_path(tmp_path, m)
    a.write_bytes(b"x")
    b = clip.out_path(tmp_path, m)
    assert a.parent.name == "2026-12-13" and a.name == "21-04-55_2x-kill.mp4"
    assert b.name == "21-04-55_2x-kill_2.mp4"


@pytest.fixture(scope="module")
def video_60s(tmp_path_factory):
    """A real 60 s H.264 + AAC mp4 with 1 s keyframes, like an OBS replay."""
    p = tmp_path_factory.mktemp("v") / "replay.mp4"
    subprocess.run([clip.FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=60",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=60",
                    "-c:v", "libx264", "-preset", "ultrafast", "-g", "30",
                    "-c:a", "aac", "-shortest", str(p)], check=True)
    return p


def test_real_trim(video_60s, tmp_path):
    assert clip.duration(video_60s) == pytest.approx(60, abs=0.2)
    out = tmp_path / "cut.mp4"
    clip.trim(video_60s, out, start=20.0, length=12.0)
    # starts on the keyframe at/before 20 s (keyframes every 1 s here), so ~12 s long
    assert clip.duration(out) == pytest.approx(12, abs=1.1)
