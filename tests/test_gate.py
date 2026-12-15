"""Nothing is watched unless the whole chain is in place, whichever link breaks."""

import time

import pytest

from highlightreel.app import ClipWorker, Gate, SessionLog, Watcher
from highlightreel.clip import Moment
from highlightreel.config import Config
from highlightreel.link import ObsLink
from highlightreel.obs import ObsClosed, ObsError
from highlightreel.state import State, Status
from highlightreel.strip import Reading
from tests.fake_obs import FakeObs


class Worker:
    def __init__(self):
        self.moments = []

    def submit(self, m):
        self.moments.append(m)


class Link:
    state, epoch = State.WAITING_STRIP, 1

    @property
    def ready(self):
        return self.state is State.WAITING_STRIP


def gate(tmp_path, link):
    w = Watcher(Config(logs_dir=tmp_path), Worker(), SessionLog(tmp_path))
    g = Gate(link, w, Status(print))
    g.seq = 0
    g.frame(Reading(0, "idle", 0, 0, 7.0), None, 0.0)

    def event(name, t):
        g.seq = (g.seq + 1) % 8
        g.frame(Reading(g.seq, name, 0, 0, 7.0), None, t)
    return event, w


# None (not looked yet) and every OBS state there is, including ones added later
@pytest.mark.parametrize("state", [None] + [s for s in State if s.name.startswith("OBS_")])
def test_no_obs_state_lets_anything_through(tmp_path, capsys, state):
    link = Link()
    event, w = gate(tmp_path, link)
    event("kill", 10.0)
    link.state = state
    for t, e in enumerate(["kill", "kill", "death", "duel_start", "duel_won", "test", "test"]):
        event(e, 11.0 + t)
    link.state = State.WAITING_STRIP
    event("death", 30.0)
    assert w.worker.moments == []
    assert "missed" not in capsys.readouterr().out
    event("kill", 40.0)
    event("kill", 41.0)
    event("death", 42.0)
    assert [m.label for m in w.worker.moments] == ["2x-kill"]


def test_quick_buffer_restart_drops_the_streak(tmp_path):
    link = Link()
    event, w = gate(tmp_path, link)
    event("kill", 10.0)
    event("kill", 11.0)
    link.epoch += 1                        # stopped and started between two frames
    event("death", 12.0)
    assert w.worker.moments == []


def test_reload_forgets_the_duel(tmp_path):
    event, w = gate(tmp_path, Link())
    event("duel_start", 10.0)
    event("idle", 20.0)
    assert w.duel_start is None


@pytest.fixture
def real(tmp_path):
    cfg = Config(logs_dir=tmp_path)
    obs = FakeObs(tmp_path)
    obs.loading, obs.enabled = False, True
    cfg.obs.host, cfg.obs.port = "127.0.0.1", obs.port
    yield ObsLink(cfg, print), obs, cfg
    obs.close()


def test_clip_is_refused_after_a_buffer_restart(real):
    link, obs, _ = real
    link.step()
    before = link.epoch
    obs.running = False
    link.step()
    assert link.ready and link.epoch > before
    with pytest.raises(ObsError, match="restarted"), link.use(before):
        pass


def test_failed_start_is_not_hammered(real):
    link, obs, _ = real
    obs.start_fails = True
    assert [link.step() for _ in range(4)] == [State.OBS_BUFFER_STOPPED] * 4
    assert obs.starts == 1
    obs.running = True                     # started by hand
    link.step()
    assert link.ready


def test_missing_clips_folder_has_its_own_state(real, tmp_path):
    link, _, cfg = real
    (tmp_path / "file").write_text("in the way")
    cfg.clips.dir = str(tmp_path / "file" / "clips")
    assert link.step() is State.OBS_NO_FOLDER
    cfg.clips.dir = str(tmp_path / "ok")
    link.step()
    assert link.ready


def test_surprise_does_not_freeze_the_state(real, monkeypatch):
    link, _, _ = real
    link.step()
    monkeypatch.setattr(link.obs, "buffer_running", lambda: {}["surprise"])
    assert link.step() is State.OBS_LOADING
    link.step()
    assert link.ready


def test_obs_closing_during_a_save_is_noticed_at_once(real):
    link, obs, _ = real
    link.step()
    obs.hang_up_on_save = True
    t = time.monotonic()
    with pytest.raises(ObsClosed), link.use() as (o, _):
        o.save()
    assert time.monotonic() - t < 3
    assert link.step() is State.OBS_CLOSED


def test_worker_survives_and_reports(real, tmp_path, capsys):
    link, _, cfg = real
    worker = ClipWorker(cfg, link, SessionLog(tmp_path))     # link never connected
    worker.start()
    worker.submit(Moment(0.0, 1.0, "2x-kill", 1.0))
    worker.finish()
    assert worker.saved == [] and "no footage" in capsys.readouterr().out
