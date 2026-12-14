"""Talk to OBS over obs-websocket 5: keep the replay buffer running and save it on demand."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import obsws_python as obsws

# obsws-python logs every failed request at ERROR level; we handle those ourselves.
logging.getLogger("obsws_python").setLevel(logging.CRITICAL)


class ObsError(RuntimeError):
    pass


class Obs:
    def __init__(self, host: str, port: int, password: str = "", timeout: float = 5.0):
        if host in ("", "0.0.0.0", "::"):   # listen-on-everything addresses; connect locally
            host = "localhost"
        try:
            self.cl = obsws.ReqClient(host=host, port=port, password=password or None, timeout=timeout)
        except ConnectionRefusedError as e:
            raise ObsError(
                f"can't reach OBS at {host}:{port}. Is OBS running, with Tools > WebSocket Server "
                "Settings > Enable WebSocket server ticked?") from e
        except Exception as e:  # noqa: BLE001 - auth failures etc. come as various types
            raise ObsError(f"OBS connection failed: {e!r}. Check the port and password.") from e

    def info(self) -> dict:
        v = self.cl.get_version()
        out = {"obs": v.obs_version, "websocket": v.obs_web_socket_version,
               "record_dir": self.cl.get_record_directory().record_directory}
        try:
            out["buffer_running"] = self.buffer_running()
        except ObsError:
            out["buffer_running"] = "NOT ENABLED (Settings > Output > Replay Buffer > Enable Replay Buffer)"
        try:
            mode = self.cl.get_profile_parameter("Output", "Mode").parameter_value or "Simple"
            section = "SimpleOutput" if mode == "Simple" else "AdvOut"
            out["output_mode"] = mode
            out["buffer_seconds"] = self.cl.get_profile_parameter(section, "RecRBTime").parameter_value
            out["encoder"] = self.cl.get_profile_parameter(
                section, "RecEncoder" if mode == "Simple" else "RecEncoder").parameter_value
            out["format"] = self.cl.get_profile_parameter(section, "RecFormat2").parameter_value
        except Exception:  # noqa: BLE001 - informational only
            pass
        try:
            out["scene"] = self.cl.get_current_program_scene().current_program_scene_name
        except Exception:  # noqa: BLE001
            pass
        return out

    def buffer_running(self) -> bool:
        try:
            return bool(self.cl.get_replay_buffer_status().output_active)
        except Exception as e:  # noqa: BLE001
            raise ObsError(f"replay buffer unavailable: {e!r}. Enable it in Settings > Output > Replay Buffer.") from e

    def ensure_buffer(self, start: bool = True, wait: float = 10.0) -> None:
        if self.buffer_running():
            return
        if not start:
            raise ObsError("the OBS replay buffer is not running (start it in OBS, or set start_buffer = true)")
        self.cl.start_replay_buffer()
        deadline = time.time() + wait
        while time.time() < deadline:
            if self.buffer_running():
                return
            time.sleep(0.2)
        raise ObsError("asked OBS to start the replay buffer but it didn't start")

    def _last_replay(self) -> str | None:
        try:
            return self.cl.get_last_replay_buffer_replay().saved_replay_path
        except Exception:  # noqa: BLE001 - errors until the first save of this OBS session
            return None

    def save(self, timeout: float = 30.0) -> tuple[Path, float]:
        """Save the replay buffer. Returns (file, time.time() of the save request = end of the footage)."""
        before = self._last_replay()
        t = time.time()
        self.cl.save_replay_buffer()
        deadline = time.time() + timeout
        path = None
        while time.time() < deadline:
            p = self._last_replay()
            if p and p != before:
                path = Path(p)
                break
            time.sleep(0.2)
        if path is None:
            raise ObsError("OBS didn't report a saved replay within %.0f s" % timeout)
        _wait_until_written(path, deadline)
        return path, t


def _wait_until_written(path: Path, deadline: float) -> None:
    """OBS reports the path once the file is finalised, but be safe: wait for a stable size."""
    last = -1
    while time.time() < deadline:
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            size = -1
        if size > 0 and size == last:
            return
        last = size
        time.sleep(0.4)
    raise ObsError(f"replay file never settled: {path}")
