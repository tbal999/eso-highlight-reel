from highlightreel.streak import StreakTracker


def test_kills_within_window_build_one_streak():
    t = StreakTracker(10)
    for at in (0, 4, 9, 18, 27):          # each within 10 s of the previous
        assert t.on_kill(at) is None
    assert t.tick(36) is None
    s = t.tick(37.1)
    assert s.tier == 5 and s.first == 0 and s.last == 27 and s.end_reason == "timeout"
    assert t.current is None


def test_gap_starts_new_streak():
    t = StreakTracker(10)
    t.on_kill(0)
    t.on_kill(5)
    closed = t.on_kill(16)               # 11 s after the last: too late
    assert closed.tier == 2
    assert t.current.tier == 1


def test_death_ends_streak():
    t = StreakTracker(10)
    t.on_kill(0)
    t.on_kill(3)
    t.on_kill(6)
    s = t.on_death(7)
    assert s.tier == 3 and s.end_reason == "death"
    assert t.on_death(8) is None         # dying with no streak is nothing


def test_single_kill_is_a_1x_streak():
    t = StreakTracker(10)
    t.on_kill(0)
    assert t.tick(11).tier == 1          # the app's min_tier (2) keeps it from being clipped


def test_test_flag_and_stop():
    t = StreakTracker(10)
    t.on_kill(0, test=True)
    t.on_kill(1)
    s = t.stop()
    assert s.test and s.tier == 2 and s.end_reason == "stop"
