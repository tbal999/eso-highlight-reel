# highlightreel: plan (v1)

Clips kill streaks in Elder Scrolls Online battlegrounds, like Medal: 2x, 3x, 4x, 5x…
That is all v1 does. Runs on Windows next to the game. Python 3.11+, no WSL.

## How it fits together

```
ESO + Lua addon "HighlightReel"       Python watcher (highlightreel)              OBS
  my kill / my death  ──► coloured ──► screen reader (dxcam, ~30 Hz)
                          pixels in    │ new kill or death, with timestamp
                          a corner     ▼
                                       streak tracker (2x, 3x, 4x, 5x…)
                                       ▼ streak over, 2x or more
                                       clip saver ── obs-websocket ──► SaveReplayBuffer (120 s)
                                       ▼
                                       ffmpeg trim → 2026-12-13/21-04-55_5x-kill.mp4
```

## Parts

1. **Addon (`addon/HighlightReel/`)**, built with the eso-addon-builder skill.
   - Two events only: **I got a kill**, **I died**.
   - Shows them as a small 3-cell strip in a screen corner:
     `[marker] [sequence 0–7] [kill or death]`. The marker colour lets Python find and trust the
     strip; the sequence number makes two kills in a row count as two. Colours are far apart so
     gamma, HDR or scaling can't mix them up.
   - Display only: no input automation, no files written. `/hr test` fakes a few kills so the
     whole chain can be tried in a city.

2. **Screen reader (Python)**: `dxcam` grabs only the corner (cheap), `mss` as fallback. Needs ESO in
   borderless/windowed fullscreen. Each new sequence number becomes one timestamped event.

3. **Streak tracker**: each kill within 10 s of the previous one extends the streak.
   - The streak ends after 10 s with no kill, or when I die. Then, if it reached 2x or more,
     **one** clip is made with the final tier: a 2x that becomes a 5x gives one 5x clip.
   - The clip runs from 5 s before kill 1 to 4 s after the last kill.
   - `config.toml`: streak window (10 s), minimum tier (2x), pre-roll (5 s), post-roll (4 s).

4. **Clip saver**: `obsws-python` checks the OBS replay buffer is running (starts it if not), waits
   the post-roll, calls `SaveReplayBuffer` (the last 120 s), then cuts that file with ffmpeg
   (stream copy, no re-encode, about a second) down to the streak window and saves it as
   `<day>/<time>_<N>x-kill.mp4`. The 120 s file is then deleted.
   OBS settings: replay buffer 120 s, NVENC, keyframe interval 1 s (so cuts land within ~1 s).
   A streak longer than the buffer is clipped from the start of the buffer.

5. **Debug**: console line per kill/death and streak change, plus a JSONL log per session
   (`logs/2026-12-13.jsonl`) that can be replayed through the tracker to check what happened.

## Testing

- **Without the game**: decoder tests on real screenshots of the strip; tracker tests from recorded
  JSONL; a real OBS run where fake kills trigger a real save and trim, and the output file's
  length and name are checked.
- **In game (you)**: enable addon → `/hr test` in a city, see Python print the kills and a clip
  appear → play one battleground → check the clips and the log.

## Done for v1

In a real battleground, real kill streaks produce one clip each, named with time and tier
(`21-04-55_3x-kill.mp4`), covering kill 1 to the last kill; the log shows what Python saw.

## Later (not v1)

Low-health/flag/medal moments, Encounter.log as a second signal, rating or titling clips with a
local vision model, montages.

## To check while building

- Which ESO event reports my own kills most reliably in battlegrounds (`EVENT_BATTLEGROUND_KILL`
  vs. killing blows in `EVENT_COMBAT_EVENT`), and whether a kill means killing blows only or
  assists too. Default: killing blows only, like Medal.
- Whether dxcam reads the corner reliably at your resolution and UI scale (the `/hr test` step).
