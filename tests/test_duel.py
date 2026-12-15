"""Duels through the watcher: start/end events become one whole-duel clip."""

import pytest

from highlightreel.app import SessionLog, Watcher
from highlightreel.config import Config


class FakeWorker:
    def __init__(self):
        self.moments = []

    def submit(self, m):
        self.moments.append(m)


def watcher(tmp_path, clip="all"):
    cfg = Config(logs_dir=tmp_path)
    cfg.duel.clip = clip
    w = Watcher(cfg, FakeWorker(), SessionLog(tmp_path))
    w.on_reading(0, "idle", 0.0)           # baseline
    return w


def test_won_duel_clips_whole_duel(tmp_path):
    w = watcher(tmp_path)
    w.on_reading(1, "duel_start", 100.0)
    w.on_reading(2, "duel_won", 190.0)     # a 90 s duel
    (m,) = w.worker.moments
    assert (m.start, m.end, m.label, m.stamp) == (95.0, 194.0, "duel-won", 100.0)


def test_lost_duel_and_won_only_setting(tmp_path):
    w = watcher(tmp_path)
    w.on_reading(1, "duel_start", 0.0)
    w.on_reading(2, "duel_lost", 60.0)
    assert [m.label for m in w.worker.moments] == ["duel-lost"]
    w = watcher(tmp_path, clip="won")
    w.on_reading(1, "duel_start", 0.0)
    w.on_reading(2, "duel_lost", 60.0)
    assert w.worker.moments == []


def test_duel_start_counts_on_first_sight(tmp_path):
    """Out in the world the strip first appears when the duel starts."""
    cfg = Config(logs_dir=tmp_path)
    w = Watcher(cfg, FakeWorker(), SessionLog(tmp_path))
    w.on_reading(3, "duel_start", 50.0)
    w.on_reading(4, "duel_won", 120.0)
    assert w.worker.moments[0].start == pytest.approx(45.0)


def test_duel_end_without_start_takes_whole_buffer(tmp_path):
    w = watcher(tmp_path)
    w.on_reading(1, "duel_won", 300.0)
    (m,) = w.worker.moments
    assert m.start == 0.0 and m.end == 304.0   # window() clamps to what the buffer holds


def test_kills_during_duel_still_streak(tmp_path):
    w = watcher(tmp_path)
    w.on_reading(1, "duel_start", 0.0)
    w.on_reading(2, "kill", 5.0)
    w.on_reading(3, "kill", 8.0)
    w.on_reading(4, "duel_won", 10.0)
    w.tick(40.0)
    assert sorted(m.label for m in w.worker.moments) == ["2x-kill", "duel-won"]


def test_nothing_is_watched_while_obs_is_away(tmp_path, capsys):
    w = watcher(tmp_path)
    for seq in (1, 2, 3):                  # a duel comes and goes without OBS
        w.skip(seq)
    assert w.worker.moments == [] and "duel" not in capsys.readouterr().out
    w.on_reading(4, "duel_start", 100.0)   # OBS is back: the next one counts, nothing "missed"
    w.on_reading(5, "duel_won", 160.0)
    assert [m.start for m in w.worker.moments] == [95.0]
    assert "missed" not in capsys.readouterr().out


def test_obs_closing_mid_duel_drops_it(tmp_path, capsys):
    w = watcher(tmp_path)
    w.on_reading(1, "duel_start", 100.0)
    w.skip(1)
    w.skip(None)
    assert capsys.readouterr().out.count("dropped the duel") == 1
    w.on_reading(2, "duel_won", 160.0)     # OBS came back before the end: clip what there is
    assert [m.start for m in w.worker.moments] == [0.0]
