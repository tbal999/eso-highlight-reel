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
from .link import ObsLink
from .screen import Grabber
from .state import State, Status
from .streak import Streak, StreakTracker
from .strip import Reading, StripDecoder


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

    def __init__(self, cfg: Config, link: ObsLink, log: SessionLog):
        super().__init__(daemon=True)
        self.cfg, self.link, self.log = cfg, link, log
        self.jobs: queue.Queue[tuple[clip.Moment, int] | None] = queue.Queue()
        self.saved: list[Path] = []

    def submit(self, m: clip.Moment) -> None:
        self.jobs.put((m, self.link.epoch))

    def finish(self) -> None:
        self.jobs.put(None)
        self.join()

    def run(self) -> None:
        while (job := self.jobs.get()) is not None:
            m, epoch = job
            try:
                self.saved.append(self.save(m, epoch))
            except Exception as e:  # noqa: BLE001 - report and keep watching
                say(f"!! clip for {m.label} failed: {e}")
                self.log.write("clip_failed", label=m.label, error=str(e))

    def save(self, m: clip.Moment, epoch: int) -> Path:
        # Footage must reach past the moment's end (last kill / duel end + post-roll) before we save.
        wait = m.end - time.time()
        if wait > 0:
            time.sleep(wait)
        with self.link.use(epoch) as (obs, clips_dir):
            src, end = obs.save()
        length = clip.duration(src)
        if m.end <= end - length:
            raise RuntimeError(f"it's older than the {length:.0f} s of footage OBS has (kept {src.name})")
        start, dur = clip.window(m, end, length)
        if m.start < end - length:
            say(f"   {m.label} is longer than the {length:.0f} s replay buffer; clip starts at the buffer's start")
        dst = clip.out_path(clips_dir, m)
        clip.trim(src, dst, start, dur)
        if not self.cfg.clips.keep_full_replay:
            src.unlink(missing_ok=True)
        say(f">> saved {dst.name}  ({dur:.1f} s, from {start:.1f} s into a {length:.1f} s replay)")
        self.log.write("clip", label=m.label, path=str(dst), start=round(start, 2), length=round(dur, 2),
                       replay_len=round(length, 2), test=m.test)
        return dst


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

    def skip(self, seq: int | None) -> None:
        """OBS isn't recording, so there's nothing to clip: ignore the game, but keep up with the
        strip's counter so that what happened meanwhile isn't reported as missed afterwards."""
        s = self.tracker.stop()
        if s or self.duel_start is not None:
            say(f"dropped the {'duel' if self.duel_start is not None else f'{s.tier}x streak'} in progress: "
                "OBS stopped recording")
            self.duel_start = None
            self.log.write("dropped")
        if seq is not None:
            self.last_seq = seq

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
            self.duel_start = None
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


STRIP_GONE_S = 2.0    # the strip flickers when menus open; only call it gone after this long


def run(cfg: Config, use_obs: bool = True) -> None:
    log = SessionLog(cfg.logs_dir)
    link = worker = None
    if use_obs:
        link = ObsLink(cfg, say)
        link.start()
        worker = ClipWorker(cfg, link, log)
        worker.start()
    else:
        say("running without OBS: streaks are logged, no clips saved")
    grab = Grabber(cfg.screen.region, cfg.screen.monitor, cfg.screen.backend, say=say)
    say(f"reading monitor {grab.active_monitor} with {grab.backend}"
        + (f" ({'; '.join(grab.errors)})" if grab.errors else "") + f", log: {log.path}")
    say("Ctrl+C to stop")
    log.write("start", region=cfg.screen.region, backend=grab.backend)

    decoder = StripDecoder()
    w = Watcher(cfg, worker, log)
    status = Status(say, log)
    period = 1.0 / max(1, cfg.screen.fps)
    gate = Gate(link, w, status)
    try:
        while True:
            t0 = time.time()
            r = decoder.read(grab.grab())
            gate.frame(r, grab.problem, t0)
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


class Gate:
    """Runs once per frame: says what state we're in, and lets the watcher see the game only while
    everything needed for a clip is in place."""

    def __init__(self, link: ObsLink | None, watcher: Watcher, status: Status):
        self.link, self.watcher, self.status = link, watcher, status
        self.strip_at = 0.0        # when the strip was last seen
        self.epoch = link.epoch if link else 0

    def frame(self, r: Reading | None, screen_problem: str | None, t: float) -> None:
        if r:
            self.strip_at = t
        state = current_state(self.link, screen_problem, t - self.strip_at <= STRIP_GONE_S)
        if state:
            self.status.set(state)
        if self.link:
            # Compare epochs too: the buffer can stop and start between two frames.
            epoch, ready = self.link.epoch, self.link.ready
            restarted, self.epoch = epoch != self.epoch, epoch
            if restarted or not ready:
                self.watcher.skip(r.seq if r else None)
                return
        if r:
            self.watcher.on_reading(r.seq, r.event, t)
        self.watcher.tick(t)


def current_state(link: ObsLink | None, screen_problem: str | None, strip_visible: bool) -> State | None:
    """The first thing standing in the way, or WATCHING. None while OBS hasn't been looked at yet."""
    if link and not link.ready:
        return link.state
    if strip_visible:
        return State.WATCHING
    return State.NO_SCREEN if screen_problem else State.WAITING_STRIP
