"""Keeps the connection to OBS alive in the background, through OBS being closed, loading or restarted."""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from .config import Config
from .obs import Obs, ObsBufferOff, ObsClosed, ObsError, ObsLoading, ObsPassword
from .state import State, Status

POLL_S = 2.0
START_RETRY_S = 30.0    # after a failed start: OBS may show an error window on every attempt


class ObsLink(threading.Thread):
    def __init__(self, cfg: Config, say: Callable[[str], None], poll: float = POLL_S):
        super().__init__(daemon=True)
        self.cfg, self.poll, self._say = cfg, poll, say
        self.state: State | None = None      # None until the first look
        self.obs: Obs | None = None
        self.clips_dir: Path | None = None
        self.epoch = 0       # goes up whenever recording (re)starts: footage from an earlier epoch is gone
        self._start_at = 0.0
        self._lock = threading.Lock()        # one request at a time: the clip worker uses OBS too

    @property
    def ready(self) -> bool:
        return self.state is State.WAITING_STRIP

    def run(self) -> None:
        while True:
            self.step()
            time.sleep(self.poll)

    def step(self) -> State:
        """Look at OBS once, do what's needed to get it ready, and return the state it's in."""
        with self._lock:
            was_ready = self.ready
            try:
                self.state = self._advance()
            except ObsClosed:
                self.obs, self.state = None, State.OBS_CLOSED
            except ObsPassword:
                self.obs, self.state = None, State.OBS_PASSWORD
            except ObsBufferOff:
                self.state = State.OBS_BUFFER_OFF
            except ObsLoading:
                self.state = State.OBS_LOADING
            except OSError:
                self.state = State.OBS_NO_FOLDER
            except Exception as e:  # noqa: BLE001 - this thread must survive, or the state would freeze
                if self.state is not State.OBS_LOADING:
                    self._say(f"!! unexpected answer from OBS, reconnecting: {e!r}")
                self.obs, self.state = None, State.OBS_LOADING
            if self.ready and not was_ready:
                self.epoch += 1
                self._say(f"OBS connected, replay buffer running, clips go to {self.clips_dir}")
            return self.state

    def _advance(self) -> State:
        o = self.cfg.obs
        if self.obs is None:
            self.obs = Obs(o.host, o.port, o.password)
        if not self.obs.buffer_running():
            if not o.start_buffer:
                return State.OBS_BUFFER_STOPPED
            if time.monotonic() < self._start_at:
                return State.OBS_BUFFER_STOPPED
            self.state = State.OBS_BUFFER_STARTING     # seen by the watcher while we wait
            self.epoch += 1
            try:
                self.obs.start_buffer()
            except (ObsClosed, ObsLoading, ObsBufferOff):
                raise
            except ObsError as e:
                self._say(f"!! {e}")
                self._start_at = time.monotonic() + START_RETRY_S
                return State.OBS_BUFFER_STOPPED
        base = self.cfg.clips.dir
        self.clips_dir = Path(base) if base else self.obs.record_dir() / "highlightreel"
        self.clips_dir.mkdir(parents=True, exist_ok=True)
        return State.WAITING_STRIP       # nothing left to do on the OBS side

    def wait_ready(self) -> None:
        """Block until OBS is ready, announcing each state on the way. For commands that only need OBS."""
        status = Status(self._say)
        while not self.ready:
            if self.state:
                status.set(self.state)
            time.sleep(0.1)

    @contextmanager
    def use(self, epoch: int | None = None):
        """The connection, for saving a clip. Raises ObsError if OBS isn't ready, or if recording
        restarted since `epoch`."""
        with self._lock:
            if not self.ready:
                raise ObsError(f"no footage to save: {self.state.title.lower() if self.state else 'no OBS yet'}")
            if epoch is not None and epoch != self.epoch:
                raise ObsError("no footage to save: the replay buffer restarted")
            yield self.obs, self.clips_dir
