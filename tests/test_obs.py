"""The OBS side of the state machine, against a small obs-websocket server on a real socket."""

import socket

import pytest

from highlightreel.app import current_state
from highlightreel.config import Config
from highlightreel.link import ObsLink
from highlightreel.obs import ObsError
from highlightreel.state import State, Status
from tests.fake_obs import FakeObs


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def cfg():
    c = Config()
    c.obs.host, c.obs.port, c.obs.password = "127.0.0.1", free_port(), ""
    return c


def test_obs_through_all_its_states(cfg, tmp_path):
    said = []
    link = ObsLink(cfg, said.append)
    assert link.step() is State.OBS_CLOSED          # not started yet: wait, don't crash
    with pytest.raises(ObsError), link.use():
        pass

    obs = FakeObs(tmp_path, cfg.obs.port)
    assert link.step() is State.OBS_LOADING         # code 207
    obs.loading = False
    assert link.step() is State.OBS_BUFFER_OFF
    obs.enabled = True
    link.step()
    assert link.ready and obs.running               # started the buffer itself
    with link.use() as (_, clips_dir):
        assert clips_dir == tmp_path / "highlightreel" and clips_dir.is_dir()

    obs.running = False                             # buffer stopped by hand: started again
    link.step()
    assert link.ready and obs.running

    obs.close()                                     # OBS closed mid-session, then reopened
    assert link.step() is State.OBS_CLOSED
    obs = FakeObs(tmp_path, cfg.obs.port)
    obs.loading, obs.enabled = False, True
    link.step()
    assert link.ready
    assert len([s for s in said if "OBS connected" in s]) == 2
    obs.close()


def test_buffer_left_alone_if_told_to(cfg, tmp_path):
    cfg.obs.start_buffer = False
    obs = FakeObs(tmp_path, cfg.obs.port)
    obs.loading, obs.enabled = False, True
    assert ObsLink(cfg, print).step() is State.OBS_BUFFER_STOPPED
    assert not obs.running
    obs.close()


def test_which_state_wins():
    class Link:
        ready, state = False, State.OBS_LOADING
    link = Link()
    assert current_state(link, None, True) is State.OBS_LOADING
    link.ready = True
    assert current_state(link, None, True) is State.WATCHING
    assert current_state(link, "gone", False) is State.NO_SCREEN
    assert current_state(None, None, False) is State.WAITING_STRIP


def test_each_state_is_said_once():
    said = []
    s = Status(said.append)
    for st in (State.OBS_CLOSED, State.OBS_CLOSED, State.WAITING_STRIP, State.WAITING_STRIP, State.OBS_CLOSED):
        s.set(st)
    assert [m.split("]")[0] for m in said] == ["[WAITING FOR OBS", "[READY", "[WAITING FOR OBS"]
