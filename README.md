# highlightreel (eso-highlight-reel)

*because MEDAL doesn't care about ESO*

Clips your kill streaks in Elder Scrolls Online battlegrounds, like Medal: 2x, 3x, 4x, 5x…
One clip per streak, from just before the first kill to just after the last, named
`21-04-55_5x-kill.mp4`.

How it works: the **HighlightReel** addon shows your killing blows and deaths as a tiny strip
of coloured squares in the top-left corner. This app reads those pixels from the screen,
counts the streak, and when it ends asks OBS to save its replay buffer, then trims that
replay down to the streak. The addon only draws; the app only reads the screen. No input
automation, nothing that touches the game.

A kill is a **killing blow** by you (or your pet). A streak continues while each kill comes
within 20 s of the previous one; it ends after 20 s without a kill, or when you die
(battleground fights have lulls; change `window_s` in config.toml).
Real kills count only in battlegrounds (`/hr where` changes that).

**Duels** are clipped whole, wherever you duel: from 5 s before the duel starts to 4 s after
it's decided, named `21-04-55_duel-won.mp4` or `..._duel-lost.mp4`. `[duel] clip` in
`config.toml` picks `all`, `won` or `off`. A duel longer than the replay buffer (minus ~10 s)
loses its opening; 180 s covers duels up to about 2 min 50 s.

## One-time setup

1. **Addon**: copy `addon/HighlightReel` to
   `Documents\Elder Scrolls Online\live\AddOns\`, then `/reloadui` in game.
2. **OBS** (30.x):
   - Tools → WebSocket Server Settings → tick *Enable WebSocket server*. Port 4455. If you keep
     authentication on, put the password in `config.toml` (`[obs] password`) or in the
     `HIGHLIGHTREEL_OBS_PASSWORD` environment variable.
   - Settings → Output → Output Mode **Advanced** (Simple mode can't cap the bitrate: its
     constant-quality setting reached 49 Mb/s in fights, and its 8 s keyframes made clips start late).
     - Recording tab: format mp4, NVIDIA NVENC H.264, Rate Control **CBR 10000 Kbps**,
       Keyframe Interval **1 s**, preset P4/P5. About 1.3 MB per second of clip; a 2x is ~20 MB.
     - Replay Buffer tab: enabled, maximum time **180 s** (covers long streaks with a 20 s window).
   - A scene with ESO in it (Game Capture or Display Capture).
3. **Python** (Windows, 3.11+), in this folder:
   ```powershell
   py -3.13 -m venv .venv
   .venv\Scripts\python.exe -m pip install -e .[dev]
   copy config.example.toml config.toml
   ```
4. Check: `.venv\Scripts\python.exe -m highlightreel check-obs` and
   `.venv\Scripts\python.exe -m highlightreel monitors` (pick the screen ESO is on).

## Make (WSL or Windows)

From WSL or Windows, `make` runs the Windows Python in `.venv`, so the app always runs on Windows:
`make setup` (first time), `make run`, `make watch` (no OBS), `make monitors`,
`make run MONITOR=1`, `make check-obs`, `make fake KILLS=5`, `make snap`, `make addon`,
`make replay LOG=logs/2026-12-13.jsonl`, `make test`.

## Use

Start OBS, then:
```powershell
.venv\Scripts\python.exe -m highlightreel run
```
Every kill, death and streak is printed, and logged to `logs\YYYY-MM-DD.jsonl`. Clips go to
`<OBS recording folder>\highlightreel\YYYY-MM-DD\`. Ctrl+C stops (a streak in progress is
saved first).

## Commands

| | |
|---|---|
| `run [--no-obs]` | watch and clip (`--no-obs`: only print and log) |
| `monitors` | list screens; choose with `--monitor N` or `[screen] monitor` |
| `snap` | grab the strip region to `logs\snap-*.png` and say what was read |
| `check-obs` | OBS version, replay buffer state and length |
| `fake [N] [--gap S]` | no game: fake an N-kill streak and save a real clip through OBS |
| `fake --duel S` | no game: fake an S-second duel and save it (`make fake DUEL=60`) |
| `replay logs\X.jsonl` | re-run the streak rules over a session log (try other settings) |

`run` can be started before OBS or ESO. It waits for whatever is missing and prints its state when
that changes: `[WAITING FOR OBS]`, `[OBS STARTING]`, `[REPLAY BUFFER OFF]`, `[NO SCREEN]`, `[READY]`
(no battleground or duel yet), `[WATCHING]`. Closing OBS or switching a screen off doesn't stop it.
Kills and duels only count while OBS is recording; one in progress when that stops is dropped.

In game: `/hr` status and help, `/hr test 3` three fake kills (the strip shows for 60 s),
`/hr test death`, `/hr test duel [win|lose] [seconds]` (a fake duel, default a win after 8 s),
`/hr debug` prints every killing blow and death the addon sees,
`/hr where bg|pvp|all`, `/hr size N`, `/hr pos X Y`.

## Testing in game

1. ESO in front on the chosen screen; run `python -m highlightreel run`.
2. In a city: `/hr test 3`. The app should print three `test kill` lines, then
   `streak over: 3x` and `saved ..._3x-kill_test.mp4` about 10 s later. Check the clip.
3. Battleground with `/hr debug` on. Each kill should print a `killing blow` line in chat and a
   `KILL -> streak Nx` line in the app. Afterwards check the clips and `logs\*.jsonl`.

If the app never prints `strip found`: run `snap` with ESO in front and look at the PNG; the
strip must be inside `[screen] region` on the right monitor.

## Notes

- The strip is 4 squares of 8 UI units in the top-left; OBS records it too. If it bothers
  you, `/hr size 4` makes it smaller (the app reads down to ~3 px cells).
- Clips are cut without re-encoding, so they start on the keyframe at or before the pre-roll
  point (within ~1 s with a 1 s keyframe interval; up to ~8 s with Simple mode).

## Tests

`.venv\Scripts\python.exe -m pytest` — decoder (scaled and blurred strips), streak rules, a
real ffmpeg trim, and a live test that draws the strip on the desktop and captures it with
dxcam and mss.
