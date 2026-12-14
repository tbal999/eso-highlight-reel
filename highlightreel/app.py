"""The watcher: read the addon's strip, track kill streaks, save clips through OBS."""

from __future__ import annotations

import json
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

from . import clip
from .config import Config
from .obs import Obs, ObsError
from .screen import Grabber
from .streak import Streak, StreakTracker
from .strip import StripDecoder


def say(msg: str) -> None:
    print(f"{datetime.now():%H:%M:%S}  {msg}", flush=True)


class SessionLog:
    """One JSON object per line, logs/YYYY-MM-DD.jsonl; `replay` re-runs the tracker over it."""

    def __init__(self, logs_dir: Path):
        logs_dir.mkdir(parents=True, exist_ok=True)
        self.path = logs_dir / f"{datetime.now():%Y-%m-%d}.jsonl"
        self._lock = threading.Lock()

    def write(self, kind: str, **fields) -> None:
        rec = {"t": round(time.time(), 3), "type": kind, **fields}
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")


class ClipWorker(threading.Thread):
    """Saves clips one after another so the watcher never stalls on OBS or ffmpeg."""

    def __init__(self, cfg: Config, obs: Obs, clips_dir: Path, log: SessionLog):
        super().__init__(daemon=True)
        self.cfg, self.obs, self.clips_dir, self.log = cfg, obs, clips_dir, log
        self.jobs: queue.Queue[clip.Moment | None] = queue.Queue()
        self.saved: list[Path] = []

    def submit(self, m: clip.Moment) -> None:
        self.jobs.put(m)

    def finish(self) -> None:
        self.jobs.put(None)
        self.join()

    def run(self) -> None:
        while (m := self.jobs.get()) is not None:
            try:
                self.saved.append(self.save(m))
            except Exception as e:  # noqa: BLE001 - report and keep watching
                say(f"!! clip for {m.label} failed: {e}")
                self.log.write("clip_failed", label=m.label, error=str(e))

    def save(self, m: clip.Moment) -> Path:
        # Footage must reach past the moment's end (last kill / duel end + post-roll) before we save.
        wait = m.end - time.time()
        if wait > 0:
            time.sleep(wait)
        self.obs.ensure_buffer(self.cfg.obs.start_buffer)
        src, end = self.obs.save()
        length = clip.duration(src)
        start, dur = clip.window(m, end, length)
        if m.start < end - length:
            say(f"   {m.label} is longer than the {length:.0f} s replay buffer; clip starts at the buffer's start")
        dst = clip.out_path(self.clips_dir, m)
        clip.trim(src, dst, start, dur)
        if not self.cfg.clips.keep_full_replay:
            src.unlink(missing_ok=True)
        say(f">> saved {dst.name}  ({dur:.1f} s, from {start:.1f} s into a {length:.1f} s replay)")
        self.log.write("clip", label=m.label, path=str(dst), start=round(start, 2), length=round(dur, 2),
                       replay_len=round(length, 2), test=m.test)
        return dst


def connect_obs(cfg: Config) -> tuple[Obs, Path]:
    obs = Obs(cfg.obs.host, cfg.obs.port, cfg.obs.password)
    obs.ensure_buffer(cfg.obs.start_buffer)
    if cfg.clips.dir:
        clips_dir = Path(cfg.clips.dir)
    else:
        clips_dir = Path(obs.cl.get_record_directory().record_directory) / "highlightreel"
    clips_dir.mkdir(parents=True, exist_ok=True)
    return obs, clips_dir


class Watcher:
    def __init__(self, cfg: Config, worker: ClipWorker | None, log: SessionLog):
        self.cfg, self.worker, self.log = cfg, worker, log
        self.tracker = StreakTracker(cfg.streak.window_s)
        self.last_seq: int | None = None
        self.duel_start: float | None = None

    def kill(self, t: float, test: bool = False) -> None:
        self._finished(self.tracker.on_kill(t, test))
        n = self.tracker.current.tier
        say(f"{'test kill' if test else 'KILL'}  -> streak {n}x")
        self.log.write("kill", test=test, streak=n)

    def death(self, t: float) -> None:
        say("died")
        self.log.write("death")
        self._finished(self.tracker.on_death(t))

    def tick(self, t: float) -> None:
        self._finished(self.tracker.tick(t))

    def _finished(self, s: Streak | None) -> None:
        if not s:
            return
        big = s.tier >= self.cfg.streak.min_tier
        action = ("  -> saving clip" if self.worker else "  -> would clip (no OBS)") if big else ""
        say(f"streak over: {s.tier}x ({s.end_reason}){action}")
        self.log.write("streak", tier=s.tier, end=s.end_reason, kills=[round(k, 3) for k in s.kills],
                       test=s.test, clipped=big and self.worker is not None)
        if big and self.worker:
            st = self.cfg.streak
            self.worker.submit(clip.Moment.from_streak(s, st.pre_roll_s, st.post_roll_s))

    def duel_started(self, t: float) -> None:
        self.duel_start = t
        say("duel started")
        self.log.write("duel_start")

    def duel_finished(self, t: float, won: bool, test: bool = False) -> None:
        dc = self.cfg.duel
        result = "won" if won else "lost"
        start, self.duel_start = self.duel_start, None
        took = f"{t - start:.0f} s" if start else "start not seen"
        want = dc.clip == "all" or (dc.clip == "won" and won)
        action = ("  -> saving clip" if self.worker else "  -> would clip (no OBS)") if want else ""
        say(f"duel {result.upper()} ({took}){action}")
        self.log.write("duel_end", won=won, started=round(start, 3) if start else None)
        if want and self.worker:
            # Whole duel: from its start minus pre-roll. If the start was missed (watcher started
            # mid-duel), take as much as the replay buffer holds.
            begin = start - dc.pre_roll_s if start else 0.0
            self.worker.submit(clip.Moment(begin, t + dc.post_roll_s, f"duel-{result}", start or t, test))

    def on_reading(self, seq: int, event: str, t: float) -> None:
        if self.last_seq is None:
            self.last_seq = seq          # first sight of the strip: baseline, not an event...
            if event == "duel_start":    # ...except a duel start: outside battlegrounds the strip
                self.duel_started(t)     # only appears when a duel begins
            return
        if seq == self.last_seq:
            return
        prev, self.last_seq = self.last_seq, seq
        if event == "idle":              # addon reloaded (/reloadui, zoning): counter restarted
            say("addon restarted (reload or loading screen)")
            return
        missed = (seq - prev) % 8 - 1
        if missed:
            say(f"!! missed {missed} event(s) on the strip (reader too slow or strip covered)")
            self.log.write("missed", count=missed)
        if event in ("kill", "test"):
            self.kill(t, test=event == "test")
        elif event == "death":
            self.death(t)
        elif event == "duel_start":
            self.duel_started(t)
        elif event in ("duel_won", "duel_lost"):
            self.duel_finished(t, won=event == "duel_won")


def run(cfg: Config, use_obs: bool = True) -> None:
    log = SessionLog(cfg.logs_dir)
    worker = None
    if use_obs:
        obs, clips_dir = connect_obs(cfg)
        info = obs.info()
        say(f"OBS {info.get('obs')} connected, replay buffer running, clips go to {clips_dir}")
        worker = ClipWorker(cfg, obs, clips_dir, log)
        worker.start()
    else:
        say("running without OBS: streaks are logged, no clips saved")
    grab = Grabber(cfg.screen.region, cfg.screen.monitor, cfg.screen.backend)
    say(f"reading screen region {cfg.screen.region} on monitor {cfg.screen.monitor} with {grab.backend}"
        + (f" ({'; '.join(grab.errors)})" if grab.errors else ""))
    say(f"log: {log.path}")
    say("waiting for the HighlightReel strip (it shows in battlegrounds, duels, or after /hr test). Ctrl+C to stop.")
    log.write("start", region=cfg.screen.region, backend=grab.backend)

    decoder = StripDecoder()
    w = Watcher(cfg, worker, log)
    period = 1.0 / max(1, cfg.screen.fps)
    seen = lost_said = False
    lost_since: float | None = None
    try:
        while True:
            t0 = time.time()
            r = decoder.read(grab.grab())
            if r:
                if not seen:
                    say(f"strip found at x={r.x} y={r.y}, cell {r.cell:.1f}px (seq {r.seq}, {r.event})")
                    log.write("strip_found", x=r.x, y=r.y, cell=r.cell)
                elif lost_said:
                    say("strip back")
                seen, lost_said, lost_since = True, False, None
                w.on_reading(r.seq, r.event, t0)
            elif seen:
                if lost_since is None:
                    lost_since = t0
                elif not lost_said and t0 - lost_since > 2:
                    say("strip not visible (left the battleground, duel over, menu open, or alt-tabbed)")
                    log.write("strip_lost")
                    lost_said = True
            w.tick(t0)
            time.sleep(max(0.0, period - (time.time() - t0)))
    except KeyboardInterrupt:
        say("stopping")
    finally:
        grab.close()
        s = w.tracker.stop()
        if s and s.tier >= cfg.streak.min_tier and worker:
            say(f"saving the {s.tier}x streak in progress first")
            worker.submit(clip.Moment.from_streak(s, cfg.streak.pre_roll_s, cfg.streak.post_roll_s))
        if worker:
            worker.finish()
        log.write("stop")
