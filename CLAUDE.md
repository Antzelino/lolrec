# lolrec - notes for Claude Code

lolrec is a **local League of Legends game recorder and replay viewer** for Windows. It is developed and tested on the owner's
**Windows 10** PC (who mostly plays ARAM Mayhem); it may be shared with other players later, so keep it general.
It records every game by itself (no OBS: ffmpeg films the game window), logs events from League's Live Client Data API, and serves a local web viewer - all in one
background app with a tray icon that starts with Windows.
The owner is not a programmer: explain outcomes in plain words, keep replies short, and when a UX question has a standard,
obviously-best answer, implement it; if not, do the simplest thing and say so. They give feedback in rounds and like it when
every point is answered (fixed, or explained why not).

## Layout
- **Where things live**: code in `C:\Users\j-one\lolrec` (development; the exe's folder when packaged = `config.ROOT`); everything lolrec
  creates while running is in the **data folder** `config.DATA` = `%LOCALAPPDATA%\lolrec` (`config.json`, `cache/`, `logs/`), the
  standard Windows place; env `LOLREC_DATA` moves it (the tests set it to their throw-away copy). The same data folder serves
  the dev app and the exe (one copy only, one lock). The games/clips folders are wherever Settings says (the owner: `X:\lolrec\games`);
  the default for a new user is `Videos\lolrec`; relative paths in config.json are relative to the data folder. No Start-menu entry
  is made on purpose (that is for the installer, later); the start-up (Run key) entry is.
- **Running it**: `Start lolrec.bat` -> `app.pyw` -> `lolrec/launcher.py` (stdlib only): one copy only (lock file in `cache/`),
  installs requirements.txt when it changed (stamp `cache/packages.ok`), then supervises the app process `lolrec/app.py`
  (recorder thread + viewer server + tray in one process). The app restarts itself (exit code 75) ~3 s after any
  `lolrec/*.py` / `app.pyw` / `requirements.txt` change, **only while idle** (no game, no clip export); a change to
  `launcher.py`/`app.pyw` makes the launcher replace itself (76). Crashes are restarted with back-off. Log: `logs/lolrec.log`.
  So after editing code there is nothing to restart by hand; `web/` is served fresh (F5).
- `lolrec/tray.py` (ctypes Shell_NotifyIcon, no packages), `lolrec/icon.py` (icon drawn in code: tray, exe icon, favicon),
  `lolrec/winsys.py` (Run key `HKCU\...\Run\lolrec`, message boxes, lolrec's own window = Edge/Chrome `--app` with a profile in `cache/window` of the data folder),
  `lolrec/status.py` (recorder state -> tray + `/api/status` + the viewer's bottom-left line + notifications).
- **Logs are how other people's problems get debugged** (`util.log`, `lolrec/diag.py`: PC description, crash hooks, the support zip).
  Anything that waits, gives up, retries or swallows an error must say so in the log (on change, or every so often - not on every
  poll). Never log summoner names or the game's command line.
- `lolrec/capture.py` - the built-in recorder (replaced OBS). Video: ffmpeg `gfxcapture` (Windows Graphics Capture) of the League
  window (found by process name with ctypes) -> hardware H.264 (NVENC -> AMF -> QSV -> libx264; the one that worked is
  remembered in `cache/encoder.txt`) -> `video.mkv`. Sound: only the game's own - Windows 10 2004+ "process loopback" of League's process tree (`lolrec/procaudio.py`,
  ctypes/COM, no package; the target is the owner of the filmed window) -> a second
  ffmpeg -> `audio.mka`, padded with silence by the clock (Windows sends nothing while it is silent). No fallback to the speakers: if it
  fails, `Capture.audio_problem` says why, the game is saved without sound and the viewer shows a warning. On stop both are joined into
  `video.mp4` with `-c copy` (audio shifted by `audio_t0 - rec_start`).
  **Cost and size** (measured Dec 2026, RTX 3070, 144 Hz): 30 fps (`video_fps`), NVENC p4 constant quality (`video_quality` 30,
  `video_bitrate_mbps` is the ceiling) with B-frames + temporal AQ (`h264_nvenc_basic` without them for old cards) - about 750 MB
  per 20 min against 1.5 GB before, same look. Windows 10 hands a capture one picture per screen refresh: our ffmpeg is patched
  (`tools/ffmpeg-build/gfxcapture-pacing.patch`) to take only what is needed; unpatched ffmpeg (running from source with imageio's)
  costs a little more. What is left is Windows itself compositing a captured game (~6% fps when the card is flat out and the game
  was presenting straight to the screen, ~1% when it was composited anyway, 0 with a frame cap and headroom). Tried and not
  better: Desktop Duplication (same cost), GPU priority, HEVC (4% smaller than this H.264, less compatible). The monitor must be
  awake when measuring (asleep, Windows composes at 64 Hz and the numbers flatter). ffmpeg's `out_time` counts in decoding order,
  so with B-frames `rec_start` is corrected by `REORDER_FRAMES`. Every ffmpeg/PowerShell the app starts needs its own
  `stdin` (`DEVNULL`/`PIPE`): under the launcher lolrec's stdin is a pipe it is reading, and an ffmpeg that inherits it
  freezes (games stuck at "Saving..."). If the video ffmpeg ends while the game is on, a new part (`video.1.mkv`) is started
  and the parts are joined with the concat demuxer. Recordings are never deleted on failure (game folder, or
  `<library>/unfinished/<id>/`). `rec_start` (monotonic time of video second 0) comes from
  ffmpeg's `-progress` reports. Files live in `<library>/.recording/<stamp>/` meanwhile. ffmpeg runs below-normal priority and
  inside a Windows job object, so it dies with lolrec. Facts learnt the hard way: `scale_d3d11` fails on this PC (so scaling is
  done by gfxcapture's own `width/height`); NVENC from BGRA converts with BT.601 *limited* range but ffmpeg tags the stream as RGB,
  which browsers cannot read -> `setparams` re-tags it; off-screen windows and minimised windows cannot be captured.
  Test modes (env `LOLREC_TEST_CAPTURE`): `fake` = a generated picture + silence (set by `tests/common.py`), `none` = no window.
- `recorder.py` / `lolrec/watcher.py` - waits for a game (League process on the loading screen, or the API), starts a `Capture`,
  runs a `Session` (`lolrec/session.py`), stops when the game is **left** (end screen closed), prunes old games.
  Replays are recognised by the `.rofl` file on the game process's command line (`proc.watching_replay`, confirmed on a real
  replay); League's `/replay/playback` answers only with `EnableReplayApi=1` in game.cfg (off by default). **Never ask for
  more than `PROCESS_QUERY_LIMITED_INFORMATION` on the game** (anti-cheat; the README promises no memory is read): psutil's
  `cmdline()` asks to read memory, so it is not used.
- `lolrec/analyzers.py` - turns events into timeline markers (`kill`, `death`, `assist`, `multikill`, `*_other`). Adding a marker
  type = one `@analyzer` function; **bump `ANALYSIS_VERSION` whenever analyzer output changes** (games are re-analyzed on start).
  Multikills come from the game's own `Multikill` events (fake games in tests must send them), never from kill timing.
- `lolrec/names.py` - readable names for monsters/turrets/minions (`SRU_Red.8.1` -> Red Brambleback).
- `lolrec/storage.py` - library listing/summaries, retention (one rule: keep everything / latest N games / at most N GB; oldest
  first; the newest game and clips are never deleted), delete, usage.
  Deleting **by hand** moves the video to the Recycle Bin (`winsys.recycle`) and keeps the record, marked `deleted`, so a
  restored file brings it back; automatic clean-up deletes for good. **The user's folders hold only videos**
  (`<games>/<id>.mp4`, `<clips>/<name>.mp4`); records and thumbnails are in `config.DATA/library/{games,clips}`. A record is
  shown only while its video is in the current folder (found by name, else by size = renamed). `adopt_old_games` /
  `clips.adopt_old_clips` move the pre-Dec-2026 layout (`<id>/game.json` + `video.mp4`; clip `.json`/`.jpg` beside the video).
- `lolrec/clips.py`, `ffmpegutil.py` - frame-accurate clip export (ffmpeg bundled via imageio-ffmpeg). Balanced/Best are CRF with a
  bitrate ceiling taken from that stretch of the recording; "fit under N MB" is a limit, not a goal (two-pass only if needed).
- `lolrec/icons.py` - champion icons from Riot Data Dragon, cached in `cache/` by the server (the browser never contacts Riot).
- `lolrec/config.py` - defaults + migration (`CONFIG_VERSION`). `config.json` (in the data folder) is the user's file: never commit or overwrite it.
  It holds only what differs from `DEFAULTS` (plus `library_dir`), so changed defaults reach everyone; an empty `clips_dir`
  means "inside the games folder".
- `lolrec/server.py` + `web/` (`index.html`, `style.css`, `app.js`, vanilla JS, no build step) - the viewer on
  http://127.0.0.1:8765 (`viewer.py` runs it alone, for development/tests).
  Security: Host must be localhost, mutating requests need header `X-LolRec: 1` and a matching Origin, paths go through
  `safe_game_dir`.
- `tools/ffmpeg-build/` - builds our own slim ffmpeg (~11 MB instead of 105 MB: only the filters/codecs/formats lolrec uses; MSYS2,
  see its README) into `build/ffmpeg/ffmpeg.exe`; `build.py` prefers it. If lolrec starts using a new ffmpeg feature, switch it on in
  `build.sh` and rebuild (symptom: "no such filter/decoder"). Env `LOLREC_FFMPEG=<exe>` makes the app and the tests use a particular
  ffmpeg. The measuring tests (signalstats) use the complete imageio one.
- `Build lolrec.bat` - the owner's double-click build (asks to quit a running lolrec, runs `build.py`, starts the exe).
- `build.py` - builds the portable one-file `dist/lolrec.exe` (PyInstaller `--onefile --noconsole`; Python, packages, `web/`,
  `ffmpeg.exe` and a `lolrec.marker` inside; `requirements-build.txt`). Packaged, `config.FROZEN` is true: `ROOT` is the exe's folder (nothing is written there), `BUNDLE` (= `sys._MEIPASS`) holds `web/` and `ffmpeg.exe`; no pip step; nothing watches
  files. The launcher's child is `lolrec.exe --run-app` (dev: `app.pyw --run-app`; `winsys.launch_command` builds every such command:
  start-up entry, child). Detached copies are started with `PYINSTALLER_RESET_ENVIRONMENT=1` (else they would
  share the unpack folder of a parent that exits). A killed exe leaves a `_MEI*` folder (~35 MB) in Temp; the launcher removes the
  leftovers that contain `lolrec.marker` and are not in use. Never run a built exe on the real desktop from tests/scratch without
  the `LOLREC_TEST_*` variables (it would register itself in Windows start-up and use the real data folder). Also: Windows calls the null device
  a console, so start the exe with a pipe (not DEVNULL) to test the double-click path.
- `TODO.md` - things agreed with the owner but not done yet; remove an item when it is done.
- `PLAN-native-app.md` - what is done and what is left on the way to an app that just works (tray app, own capture, own window are done; an installer is the main open item). `README.md` - user-facing docs: **update it with every
  user-visible change**. Its pictures are in `docs/screenshots/` (public on GitHub): taken from real games, with **every summoner
  name and the chat blurred** (the owner's too); keep it that way when retaking them.

## Key facts
- Video time = game time + `video.offset` (median of poll clock time minus gameTime, minus the video's `rec_start`). Recording starts on the
  loading screen, so the timeline domain starts at game second 0.
- The window behaves like an app: `app.js` blocks the browser's right-click menu, shortcuts (except copy/paste/select/undo, zoom,
  F5), dragging (except clips) and drops; `winsys.prepare_window_profile` turns off Edge's selection pop-up in the window's profile.
- The viewer has no native video controls (own Play/Mute/volume). Volume never affects exports.
- Buttons (owner's choices): two heights, 28px and 24px (`.sm`); every label sits in `<span class="t">` (app.js `label()`) so
  capitals are centred at every zoom (`tests/test_buttons.py` measures pixels). Measure zoom only with a really zoomed Edge
  (`--force-device-scale-factor`, same pixels as Ctrl +); Playwright's `device_scale_factor` places text differently and has
  passed buttons that were a pixel off. No hover on filter toggles or History/Clips
  tabs, no pressed look; disabled buttons never react to hover; Delete turns red only on hover, except in the confirm box.
- Left column and Events list are resizable; the left column's minimum is *measured* from its widest row; the window must never
  show a scrollbar (video takes the leftover height). Events minimum = exactly 3 rows (`--row-h`).
- Event rows always read: killer icon, arrow, victim icon(s), then text ("You killed Ahri", "Zed killed you", "Kai'Sa: Penta Kill").
- Removed on purpose (do not bring back unasked): Keep, Moments tab, "multikills at least" filter, Download/Drag buttons,
  the Settings "Recording" section (always records from the loading screen; always records every game mode),
  recorder.bat / viewer.bat / setup.bat (replaced by Start lolrec.bat and the automatic package install), OBS and
  every OBS setting (replaced by `lolrec/capture.py`; the quality knobs are config-only: `video_fps`, `video_height`, `video_quality`, `video_bitrate_mbps`, `record_audio`),
  a "Pause recording" option (the whole game is always recorded so the timeline stays game time + offset), and any
  fallback capture of the whole monitor (a recording failure must be found and fixed, not hidden).
- Packaging goal: a single small portable `lolrec.exe` with Python bundled (File Pilot is the size/simplicity example), a
  minimal installer later; see `PLAN-native-app.md`.
- The recorder looks for League's processes every 2 s (0.5 s while the client is open): a scan costs ~5 ms CPU, and the app
  runs all day. Never pop up windows during a game (message boxes only after the user acts, or for repeated crashes).
- Settings > Viewer shows times in **ms**; config.json still stores seconds (`seek_lead_seconds`, `clip_*_seconds`).

## Testing - do this for every change, before saying it is done
Everything runs on the owner's **Windows 10 PC** (not a Linux sandbox). Always use `py`, the Python that `Start lolrec.bat`
starts (3.15 here); plain `python` on this PC is a different install (Microsoft Store 3.13).
One-time setup: `py -m pip install -r requirements.txt -r requirements-dev.txt` then `py -m playwright install chromium`.

    py tests/run_all.py            # all suites, ~25 s (~50 s right after a change in lolrec/; `package` builds the exe: ~45 s)
    py tests/run_all.py ui layout  # just some (see --list)

Note, before the next paragraph: `package` (builds and runs the exe) runs alone after the others (`LATE` in run_all.py).
All suites run at the same time, each in its own "slot": a throw-away copy of the app in `tests/.work/proj<N>` with its own copy
of the fake games, its own viewer and port (`LOLREC_TEST_SLOT`, see `tests/common.py`). The fake games are recorded by
`make_library.py` (the real recorder, filming a generated picture, against a mock League API); the last good library is kept in
`tests/.work/library` and reused while `lolrec/*.py` is unchanged (make_library still runs as a test). A fake Data Dragon server
serves icons. Suites drive the viewer with Playwright; each suite's output is printed when it finishes (also `tests/.work/logs`).
Suites run under load, so never assert right after an async UI action: wait for the condition (`wait_for_function`).
**Screenshots land in `tests/.work/shots` - open the relevant ones (Read tool) and look at them** after any visual change; a green
test does not prove it looks right. When you fix or add something: add a check to the matching `tests/test_*.py` (or a new suite
in `SUITES` in `run_all.py`; split a suite that grows much past ~15 s), reproduce the bug first when you can. Use `BASE` / `PROJ`
from `common.py`, never a fixed port or path. Do not run two copies at once (viewers on ports 29901 and up, mocks 29990-29996;
run_all refuses to start if one is busy). A test script run by hand (`py tests/test_x.py`) uses slot 0: `tests/.work/proj`, port 8799.
The owner's real lolrec may be running (port 8765) while you test; it restarts itself when you edit files - that is fine.
Never start the real app from a test copy or a worktree without the test variables below (it would point the Windows
start-up entry at that copy, and its config/cache/log would land in the real `%LOCALAPPDATA%\lolrec`): `common.py` sets `LOLREC_DATA` (= the slot's throw-away copy), `LOLREC_TEST_DESKTOP_LOG` (desktop actions ->
a log file, no tray) and `LOLREC_TEST_NO_PROC` (never look at the real League processes) and `LOLREC_TEST_CAPTURE=fake` (the recorder films a generated
picture, never this PC's screen) for everything tests start. Two suites open a small real window for a few seconds on purpose:
`capture` (films a Tk test window with the real encoder and checks the video clock with a white flash; also plays two very quiet
tones for ~3 s - one from the test process = "the game", one from an unrelated process - and checks that only the first is recorded,
in step with the picture) and `window`
(lolrec's app window, off to the side).
Tests must never touch the owner's real desktop or data: no paths outside `tests/.work` (on Windows `/proc/x` is just `C:\proc\x`),
no recording of the real screen or game, and "Show in folder" / "Copy file" only write to `tests/.work/desktop<N>.log`
while `LOLREC_TEST_DESKTOP_LOG` is set (run_all sets it for each test viewer).

Things the automated tests can NOT prove (check by hand): filming the real League window (the `capture` suite films a test
window; League's own window could behave differently, e.g. exclusive fullscreen), League's real sound (process loopback of the real game; the test uses a stand-in process), loudness, AMD/Intel encoders (only NVENC
is on this PC), the real League process/API, Copy file and Show in folder (Windows clipboard / Explorer), real champion icons from Riot, audio loudness, the
tray icon/menu/notifications, the real Start-menu entry and start-up entry, how the app window looks on the taskbar.

## Conventions
- Python 3, minimal dependencies (requests, flask, psutil, imageio-ffmpeg). `.bat` files use CRLF.
- Keep `web/app.js` dependency-free; check syntax with `node --check web/app.js` after editing.
- Don't add features the owner did not ask for; ask or note ideas at the end of a reply instead.
- Release: zip the `lolrec` folder without `tests/.work/`, `__pycache__`, `.git`.
