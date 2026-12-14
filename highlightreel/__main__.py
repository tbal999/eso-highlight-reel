"""python -m highlightreel [run|monitors|snap|check-obs|fake|replay|install-addon] ..."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from . import config as config_mod
from .app import ClipWorker, SessionLog, Watcher, connect_obs, run, say
from .obs import Obs, ObsError


def cmd_run(cfg, args):
    run(cfg, use_obs=not args.no_obs)


def cmd_install_addon(cfg, args):
    """Copy addon/HighlightReel into ESO's AddOns folder (replacing an older copy)."""
    import os
    import shutil
    src = config_mod.ROOT / "addon" / "HighlightReel"
    docs = Path(os.environ.get("USERPROFILE", Path.home())) / "Documents"
    addons = Path(args.addons) if args.addons else docs / "Elder Scrolls Online" / "live" / "AddOns"
    if not addons.is_dir():
        sys.exit(f"ESO AddOns folder not found: {addons} (pass --addons PATH)")
    dst = addons / "HighlightReel"
    shutil.copytree(src, dst, dirs_exist_ok=True)
    print(f"installed {src.name} -> {dst}  (/reloadui in game)")


def cmd_snap(cfg, args):
    """Grab the strip region once, save it as a PNG and say what the decoder makes of it."""
    from PIL import Image
    from .screen import Grabber
    from .strip import StripDecoder
    region = [0, 0, args.full[0], args.full[1]] if args.full else cfg.screen.region
    g = Grabber(region, cfg.screen.monitor, cfg.screen.backend)
    img = None
    for _ in range(20):            # dxcam's first grabs can be empty
        img = g.grab()
        if img is not None:
            break
        time.sleep(0.05)
    g.close()
    if img is None:
        sys.exit("no frame from the screen")
    cfg.logs_dir.mkdir(parents=True, exist_ok=True)
    out = cfg.logs_dir / f"snap-{datetime.now():%H%M%S}.png"
    Image.fromarray(img).save(out)
    r = StripDecoder().read(img)
    print(f"saved {out} ({img.shape[1]}x{img.shape[0]}, {g.backend})")
    print(f"strip: {r}" if r else "strip: not found in this region")


def cmd_monitors(cfg, args):
    """List screens in the numbering the `monitor` setting uses."""
    import dxcam
    for line in dxcam.output_info().strip().splitlines():
        # "Device[0] Output[1]: Res:(2560, 1080) Rot:0 Primary:False"
        out = line.split("Output[")[1].split("]")[0]
        res = line.split("Res:")[1].split(" Rot")[0]
        primary = "  (primary)" if "Primary:True" in line else ""
        chosen = "  <- current setting" if int(out) == cfg.screen.monitor else ""
        print(f"monitor {out}: {res}{primary}{chosen}")
    print("Pick the one ESO runs on: --monitor N, or [screen] monitor = N in config.toml")


def cmd_check_obs(cfg, args):
    try:
        obs = Obs(cfg.obs.host, cfg.obs.port, cfg.obs.password)
        info = obs.info()
    except ObsError as e:
        sys.exit(f"OBS: {e}")
    for k, v in info.items():
        print(f"{k:15} {v}")
    secs = info.get("buffer_seconds")
    if secs and float(secs) < 90:
        print(f"!! replay buffer is {secs} s; set it to 120 s (Settings > Output > Replay Buffer) so long streaks fit")


def cmd_fake(cfg, args):
    """No game needed: fake a streak of N kills and run the real clip path (OBS save + trim)."""
    log = SessionLog(cfg.logs_dir)
    try:
        obs, clips_dir = connect_obs(cfg)
    except ObsError as e:
        sys.exit(f"OBS: {e}")
    worker = ClipWorker(cfg, obs, clips_dir, log)
    worker.start()
    w = Watcher(cfg, worker, log)
    if args.duel:
        say(f"faking a {args.duel:.0f} s duel you win")
        w.duel_started(time.time())
        time.sleep(args.duel)
        w.duel_finished(time.time(), won=True, test=True)
        worker.finish()
        for p in worker.saved:
            print(p)
        sys.exit(0 if worker.saved else 1)
    say(f"faking {args.kills} kills {args.gap} s apart; clip expected {cfg.streak.window_s:.0f} s after the last")
    for i in range(args.kills):
        if i:
            time.sleep(args.gap)
        w.kill(time.time(), test=True)
    while w.tracker.current:
        time.sleep(0.2)
        w.tick(time.time())
    worker.finish()
    for p in worker.saved:
        print(p)
    if not worker.saved:
        sys.exit(1)


def cmd_replay(cfg, args):
    """Re-run the streak rules over a session log (to try other settings on a real match)."""
    from .streak import StreakTracker
    tr = StreakTracker(cfg.streak.window_s)
    found = []

    def done(s):
        if s:
            found.append(s)
            mark = "CLIP" if s.tier >= cfg.streak.min_tier else "    "
            print(f"{mark} {s.tier}x  {datetime.fromtimestamp(s.first):%H:%M:%S}"
                  f"  {s.last - s.first:5.1f} s  ended by {s.end_reason}")

    for line in Path(args.log).read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        if rec["type"] == "kill":
            done(tr.on_kill(rec["t"], rec.get("test", False)))
        elif rec["type"] == "death":
            done(tr.on_death(rec["t"]))
        elif rec["type"] in ("stop", "start"):
            done(tr.stop())
        else:
            done(tr.tick(rec["t"]))
    done(tr.stop())
    print(f"{sum(s.tier >= cfg.streak.min_tier for s in found)} clip(s) from {len(found)} streak(s)")


def main(argv=None):
    p = argparse.ArgumentParser(prog="highlightreel", description="Clips ESO kill streaks with OBS.")
    p.add_argument("--config", type=Path, help="config file (default: config.toml in the project)")
    p.add_argument("--monitor", type=int, help="screen ESO is on (see `monitors`); overrides config.toml")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="watch the game and save clips (default)")
    r.add_argument("--no-obs", action="store_true", help="only log streaks, don't save clips")
    sub.add_parser("monitors", help="list screens and their numbers")
    ia = sub.add_parser("install-addon", help="copy the addon into ESO's AddOns folder")
    ia.add_argument("--addons", help="AddOns folder (default: Documents\\Elder Scrolls Online\\live\\AddOns)")
    s = sub.add_parser("snap", help="grab the strip region to a PNG and decode it")
    s.add_argument("--full", type=int, nargs=2, metavar=("W", "H"), help="grab W x H from the top-left instead")
    sub.add_parser("check-obs", help="show OBS connection and replay buffer settings")
    f = sub.add_parser("fake", help="fake a streak and save a real clip (no game needed)")
    f.add_argument("kills", type=int, nargs="?", default=3)
    f.add_argument("--gap", type=float, default=2.0, help="seconds between kills")
    f.add_argument("--duel", type=float, metavar="SECONDS", help="fake a duel of this length instead")
    rp = sub.add_parser("replay", help="re-run the streak rules over a session log")
    rp.add_argument("log")
    args = p.parse_args(argv)
    cfg = config_mod.load(args.config)
    if args.monitor is not None:
        cfg.screen.monitor = args.monitor
    handler = {"run": cmd_run, "snap": cmd_snap, "check-obs": cmd_check_obs, "monitors": cmd_monitors,
               "install-addon": cmd_install_addon,
               "fake": cmd_fake, "replay": cmd_replay}.get(args.cmd or "run")
    if args.cmd is None:
        args.no_obs = False
    handler(cfg, args)


if __name__ == "__main__":
    main()
