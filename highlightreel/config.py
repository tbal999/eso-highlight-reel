"""Settings from config.toml (next to the project), with defaults for anything left out."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "config.toml"


@dataclass
class StreakCfg:
    window_s: float = 20.0     # next kill within this many seconds extends the streak
    min_tier: int = 2          # smallest streak that gets a clip
    pre_roll_s: float = 5.0    # clip starts this long before the first kill
    post_roll_s: float = 4.0   # and ends this long after the last


@dataclass
class DuelCfg:
    clip: str = "all"          # all | won | off
    pre_roll_s: float = 5.0    # clip starts this long before the duel starts
    post_roll_s: float = 4.0   # and ends this long after it's decided


@dataclass
class ScreenCfg:
    monitor: int = 0
    region: list[int] = field(default_factory=lambda: [0, 0, 320, 120])  # left, top, right, bottom
    fps: int = 30
    backend: str = "auto"      # auto | dxcam | mss


@dataclass
class ObsCfg:
    host: str = "localhost"
    port: int = 4455
    password: str = ""         # or set HIGHLIGHTREEL_OBS_PASSWORD
    start_buffer: bool = True  # start the replay buffer if it isn't running


@dataclass
class ClipsCfg:
    dir: str = ""              # empty: <OBS recording folder>\highlightreel
    keep_full_replay: bool = False


@dataclass
class Config:
    streak: StreakCfg = field(default_factory=StreakCfg)
    duel: DuelCfg = field(default_factory=DuelCfg)
    screen: ScreenCfg = field(default_factory=ScreenCfg)
    obs: ObsCfg = field(default_factory=ObsCfg)
    clips: ClipsCfg = field(default_factory=ClipsCfg)
    logs_dir: Path = ROOT / "logs"


def load(path: Path | None = None) -> Config:
    path = path or DEFAULT_PATH
    raw = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg = Config()
    for section in ("streak", "duel", "screen", "obs", "clips"):
        target = getattr(cfg, section)
        for key, value in raw.get(section, {}).items():
            if not hasattr(target, key):
                raise ValueError(f"{path.name}: unknown setting [{section}] {key}")
            setattr(target, key, value)
    if cfg.duel.clip not in ("all", "won", "off"):
        raise ValueError(f"{path.name}: [duel] clip must be all, won or off")
    env_pw = os.environ.get("HIGHLIGHTREEL_OBS_PASSWORD")
    if env_pw:
        cfg.obs.password = env_pw
    return cfg
