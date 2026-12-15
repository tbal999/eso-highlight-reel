"""What the watcher is doing right now, in one state, said out loud whenever it changes."""

from __future__ import annotations

from enum import Enum
from typing import Callable


class State(Enum):
    # Listed by priority: OBS first (no clips without it), then the screen, then the strip.
    OBS_CLOSED = ("WAITING FOR OBS", "Start OBS. If it's open, enable Tools > WebSocket Server Settings.")
    OBS_LOADING = ("OBS STARTING", "Waiting for it to load. Stuck? Check the OBS window for a question.")
    OBS_PASSWORD = ("OBS PASSWORD", "OBS refused it. Fix [obs] password in config.toml, then restart this.")
    OBS_BUFFER_OFF = ("REPLAY BUFFER OFF", "Enable it in OBS: Settings > Output > Replay Buffer.")
    OBS_BUFFER_STARTING = ("STARTING REPLAY BUFFER", "Waiting for OBS to start it.")
    OBS_BUFFER_STOPPED = ("REPLAY BUFFER STOPPED", "Press Start Replay Buffer in OBS.")
    OBS_NO_FOLDER = ("NO CLIPS FOLDER", "Can't create it. Is the drive connected? See [clips] dir in config.toml.")
    NO_SCREEN = ("NO SCREEN", "Can't read the screen, retrying.")
    WAITING_STRIP = ("READY", "Waiting for a battleground, a duel or /hr test.")
    WATCHING = ("WATCHING", "Looking for kills and duels.")

    def __init__(self, title: str, text: str):
        self.title, self.text = title, text


class Status:
    """Holds the current state and announces it once per change."""

    def __init__(self, say: Callable[[str], None], log=None):
        self.state: State | None = None
        self._say, self._log = say, log

    def set(self, state: State) -> None:
        if state is self.state:
            return
        self.state = state
        idle = " Not watching yet." if state.name.startswith("OBS_") else ""
        self._say(f"[{state.title}] {state.text}{idle}")
        if self._log:
            self._log.write("state", state=state.name)
