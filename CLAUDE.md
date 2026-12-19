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
  ctypes/COM, no package; the target is the owner of the filmed window), **32-bit float** -> `lolrec/soundfix.py` -> a second
  ffmpeg -> `audio.mka`. Every piece is put where Windows' own time stamp says (the same clock as `time.monotonic()`), so a
  piece read late, lost, or after a reopening keeps its place; silence Windows does not send is filled in by the clock,
  `SOUND_FILL_BEHIND` (0.25 s) behind it. The reading thread runs at time-critical priority: at normal priority a busy PC (a
  full test run) made it read up to 0.2 s late, and the sound ended up to 0.17 s out of step with holes (Dec 2026,
  `test_mend.py` reproduces it). Each reopening leaves ~40 ms (switch + ~30 ms of silence a new capture starts with); tried and
  no help: reading the old capture after Stop, starting the new one before the old is released (Windows refuses). No fallback to the speakers: if it
  fails, `Capture.audio_problem` says why, the game is saved without sound and the viewer shows a warning.
  **Windows' per-program capture breaks up once it has been open a while** (found Dec 2026, reproduced with a test tone, no game):
  Windows hands the sound over on the PC's clock, the program produces it on the playback device's. When the two have drifted
  apart by the capture's slack (~30 ms), ~10% of the 10 ms pieces come as silence or as the sound of 200 ms before (the capture
  is a ring of 20 pieces, whatever buffer is asked for), and from then on the sound is 200 ms late. The owner's Corsair USB headset
  (105 ppm off): after 4-10 min, in every game; their onboard speakers (4 ppm): hardly ever - **a game recorded through the
  speakers proves nothing**. As 16-bit it was full-scale noise; OBS (whole headset) never had it. Tried and no help: another
  buffer size, polling, reading later (unread sound is dropped), reading the ring's memory again later (reused within 100 ms).
  So `ProcessSound` opens the capture anew every `RENEW_AFTER` (20 s: it then takes a device 10x as far off as that headset to
  break it). Only one per program can be started, so Windows is asked for the new one first (the old one records on), then old
  closed + new started with a short `sys.setswitchinterval` - without those two the gap is 0.1-0.2 s under load instead of
  ~0.01 s. `soundfix.Mender` smooths over that and any other gap of up to 100 ms (the sound goes to ffmpeg 250 ms late), and a
  gap where the capture was being opened anew (`ProcessSound.reopened`) up to 250 ms: with the processor 90% busy, Windows now
  and then starts the new capture ~70 ms late (Dec 2026; it refuses to get one ready while the old one runs). If gaps
  still pile up (`BREAKUP_GAPS` in `BREAKUP_SECONDS`), it is opened anew at once and the log says "breaking up". The log's sound
  line counts the renewals and the gaps. A reopening costs ~0.5 ms of processor time, but **Windows leaks 2 handles every time a
  capture is started** (any flags, any thread; asking for one without starting it is clean): `app.py` restarts itself while idle
  once `HANDLE_LIMIT` have piled up. On stop both are joined into
  `video.mp4` with `-c copy` (audio shifted by `audio_t0 - rec_start`) **while the game is on** (`lolrec/livejoin.py`, Dec 2026):
  30 s in (`LIVE_JOIN_AFTER`) a third ffmpeg starts reading both growing files through two Windows pipes that lolrec fills
  (overlapped `_winapi` pipes; the pipe wait must be started by the thread that waits, Windows cancels a thread's I/O when it
  ends) and writes `joining.mp4`; on stop the pipes close and it is ready in ~0.2 s (~0.5% of a core, no GPU). The raw files
  stay the safety net: if the picture was restarted, the sound started/stopped, the joiner failed, or `rec_start` moved by more
  than `LIVE_SHIFT_TOLERANCE` (15 ms; early in the game the join simply starts over), it is joined at the end as before (a copy,
  ~5 s per GB on the owner's X: = SMR hard disk), in one pass: room for the index is kept at the front (`-moov_size`;
  `+faststart`, the fallback, writes the file twice). `rec_start` ignores ffmpeg's last progress report (after `q` the
  B-frames are flushed and out_time jumps: before Dec 2026 that put sound and markers ~2 frames late).
  **Picture size** = the game window's own size (the owner's choice, Dec 2026: whoever plays at a lower resolution
  needs those resources), never enlarged; `video_height` (0 by default) only scales a taller window down; never wider
  than `MAX_WIDTH` 4096 (H.264 hardware limit). The `video_bitrate_mbps` ceiling is for 1080p and grows with the pixel count.
  **Cost and size** (measured Dec 2026, RTX 3070, 144 Hz, at 1080p): 30 fps (`video_fps`), NVENC p4 constant quality (`video_quality` 30,
  `video_bitrate_mbps` is the ceiling) with B-frames + temporal AQ (`h264_nvenc_basic` without them for old cards). **Not p6 +
  spatial AQ**: at 1440p with the card busy that made recordings choppy (12% repeats; each alone was fine) - check a change here
  under load: a full-screen WebGL page that keeps the card at ~75 fps and shows its frame number, recorded
  like the app, then count the frame-number steps (an idle-card benchmark says nothing). Same test at 1440p: 30 fps
  0% repeats, 50 fps 2-3%, 60 fps 10% (choppy; the pacing patch's hold mode is off above 33 fps) - the owner records at 50 - about 750 MB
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
  ffmpeg's `-progress` reports. Files live in `<library>/.recording/<stamp>/` meanwhile. ffmpeg runs at normal priority (it uses ~4% of one core at 1440p50 with NVENC, and below normal it can be late when the game
  kept the processor busy; libx264 stays below normal) and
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
- `lolrec/clientresult.py` - Win/Lose from the League client's local API (its `lockfile`; match history) - **only** when the
  game closed without `GameEnd` (the owner's rule; clicking Continue early closes it within a fraction of a second). Unofficial
  Riot API: declare it when registering for release. The "Game saved" notification waits for the answer (and comes anyway
  without one). At start, games without a result are looked up once (`resultAsked` in the record: never again; not set if
  the client never answered or another account is signed in) - the owner's rules. Never log the lockfile's password. Tests: `LOLREC_TEST_LOCKFILE`.
- `lolrec/analyzers.py` - turns events into timeline markers (`kill`, `death`, `assist`, `multikill`, `*_other`). Adding a marker
  type = one `@analyzer` function; **bump `ANALYSIS_VERSION` whenever analyzer output changes** (games are re-analyzed on start).
  Multikills come from the game's own `Multikill` events (fake games in tests must send them), never from kill timing.
- `lolrec/names.py` - readable names for monsters/turrets/minions (`SRU_Red.8.1` -> Red Brambleback), and which of the game's
  pictures shows them (`GAME_PICTURES`, `picture()`: turrets/minions blue = your team's, red = the enemy's, as the game
  does; the red side's last ARAM turret `Turret_TChaos_L1_P0...` is purple for both teams, as in the game).
- `lolrec/storage.py` - library listing/summaries, retention (one rule: keep everything / latest N games / at most N GB; oldest
  first; the newest game and clips are never deleted), delete, usage.
  Deleting **by hand** moves the video to the Recycle Bin (`winsys.recycle`) and keeps the record, marked `deleted`, so a
  restored file brings it back; automatic clean-up deletes for good. **The user's folders hold only videos**
  (`<games>/<id>.mp4`, `<clips>/<name>.mp4`); records and thumbnails are in `config.DATA/library/{games,clips}`. A record is
  shown only while its video is in the current folder (found by name, else by size = renamed). `adopt_old_games` /
  `clips.adopt_old_clips` move the pre-Dec-2026 layout (`<id>/game.json` + `video.mp4`; clip `.json`/`.jpg` beside the video).
- `lolrec/move.py` - a new games/clips folder in Settings **moves lolrec's own videos there** (never other files). Same drive:
  rename; another drive: copy all (`*.lolrec-move` until complete), then switch config.json, then delete the originals; a
  failure (or a crash: journal `cache/moving.json`, `recover()` at start) undoes it before the switch. Checks room first
  (+1 GB), waits while a game is recorded or a clip made, rescans afterwards; deleting/renaming/new clips are refused while
  `storage.MOVING` is set. A game that ends after the switch is saved in the new folder (`Session._store_video`).
- `lolrec/version.py` - the version is `0.<number of commits>` (`+` = uncommitted changes), from git when run from source,
  from `version.json` that `build.py` puts into the exe. Shown in the Settings corner, the tray menu, `/api/status`, the log's first line.
- Low disk space: `Watcher.check_space` notifies (tray) when the games drive has < 20 GB / < 3 GB free, at the recorder's start
  and after each saved game (never mid-game), once per level; the same marks as the Settings drive note.
- `lolrec/clips.py`, `ffmpegutil.py` - frame-accurate clip export (ffmpeg bundled via imageio-ffmpeg). Balanced/Best are CRF with a
  bitrate ceiling taken from that stretch of the recording; "fit under N MB" is a limit, not a goal (two-pass only if needed).
  `run_ffmpeg` runs at below normal priority (a clip can be made while a game is played) and in lolrec's job (it ends with lolrec).
  "Show in folder" is `explorer /select,"<path>"` with the path always in quotes (unquoted, a comma ends it: This PC opened).
  Not `SHOpenFolderAndSelectItems`: the owner uses File Pilot for folders, and it then opens File Pilot without selecting the
  file and gives up after 20 s (E_ABORT).
- `lolrec/filedrag.py` - dragging a clip out of the window as a real file drag (the page cancels its own `dragstart` and
  posts `/api/clips/<id>/drag`; `SHDoDragDrop` on a thread whose input is joined to the window's, while the button is held).
  Copy only, never move. Tests only log it; the real thing needs the real mouse (checked by hand).
- `lolrec/icons.py` - champion icons from Riot Data Dragon, and turret/minion/monster pictures from Community Dragon (fan-run
  copy of the game's files; Data Dragon has none), cached in `cache/` by the server (the browser never contacts Riot).
  A picture on disk is served without waiting; a download waits only for one of the same picture (one slow download used to
  hold up every icon, also those on disk).
  Nothing of Riot's is kept in the repo. `py tests/check_cdragon.py` (by hand, needs the internet) checks the paths still exist.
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
- `PLAN-native-app.md` - what is done and what is left on the way to an app that just works (tray app, own capture, own window are done; an installer is the main open item). User docs, **update them with every
  user-visible change**: `README.md` is the GitHub front page for first-time visitors (what it is, pictures, features, install,
  basics, FAQ) - keep it short; the details go in `docs/guide.md` (the full user guide) and developer matters (config-only knobs,
  analyzers, tests, building) in `docs/developing.md`. The pictures are in `docs/screenshots/` (public on GitHub): taken from real
  games, with **every summoner name and the chat blurred** (the owner's too; names also show above the health bars); keep it that
  way when retaking them.

## Key facts
- Video time = game time + `video.offset` (median of poll clock time minus gameTime, minus the video's `rec_start`). Recording starts on the
  loading screen, so the timeline domain starts at game second 0.
- Opening lolrec (tray, notification) always reuses an open window (`winsys._focus_viewer_window`; Windows refuses a
  background program the foreground, so `_bring_to_front` joins the front window's input). A game that was just saved opens
  in the viewer by itself (without bringing the window up), and so does clicking its "Game saved" notification:
  `status.request_show` -> `show` in the status -> app.js `useStatus`. The page hears of every status change at once: it keeps
  the event stream `/api/status/events` open (`status.wait_change`; the browser reconnects by itself after a restart), and
  `loadStatus()` looks once (on window focus; tests call it too). There is no polling of the status any more.
- The page's frame loop (`tick` in app.js: playhead, highlighted event, clock) runs at every frame only while the video plays,
  seeks or is dragged, else every 250 ms; `wake()` starts frames. (At every frame always, the window cost ~1.5% of a core just
  being on screen.) The History list is rebuilt only when its rows changed (rebuilt every 10 s, it ate clicks).
- The window behaves like an app: `app.js` blocks the browser's right-click menu, shortcuts (except copy/paste/select/undo, zoom,
  F5), dragging (except clips) and drops; `winsys.prepare_window_profile` turns off Edge's selection pop-up in the window's profile.
- The viewer has no native video controls (own Play/Mute/volume). Volume never affects exports.
- The shortcuts are not on screen: the keyboard button at the right of the player controls (or `?`) opens `#dlgKeys`.
- Row actions (Delete, Copy file on game/clip rows) are 24px icon-only buttons (`iconBtn` in app.js, bin/copy symbols in
  index.html) with the name as tooltip; header and dialog buttons keep their words.
- Buttons (owner's choices): two heights, 28px and 24px (`.sm`); every label sits in `<span class="t">` (app.js `label()`) so
  capitals are centred at every zoom (`tests/test_buttons.py` measures pixels). Measure zoom only with a really zoomed Edge
  (`--force-device-scale-factor`, same pixels as Ctrl +); Playwright's `device_scale_factor` places text differently and has
  passed buttons that were a pixel off. No hover on filter toggles or History/Clips
  tabs, no pressed look; disabled buttons never react to hover; Delete turns red only on hover, except in the confirm box.
- Spacing and wording (keep new UI to these; `test_layout.py` checks several): 16px margin around the main area, and the
  sidebar footer's bottom lines up with it; 8px between parts and between action buttons (6px inside a cluster: filters, zoom,
  field + Browse); boxes (timeline, Events, clip panel) 10px inside; sidebar rows 12px at the sides, their hover buttons ending
  where the text does; dialogs 14px, every title bar 45px with words only (no icons); selected row = 3px gold bar; small controls have 3px corners, boxes
  none. Text: parts of a line are joined with " · ", dates to the minute, "events" (not "markers"). Controls with nothing to act
  on are greyed out (no video: the player; no game: zoom, and the filters are not shown).
- Layout of the main area: a top part with the video (Play/Mute row under it) on the left and Events as a tall column on the
  right; below it, across the whole width, the Show filters, the timeline and the clip panel. Left column and Events column are
  resizable (widths in the viewer's prefs, one Events width for the whole app); both minimums are *measured* (the left column from
  its widest row; Events from a stand-in row: square, time, icons, the start of the text, a whole Clip button - `measureEv` in
  app.js); the video takes what is left of the width (never under 320px while Events can give way) and the top part what is left
  of the height; the window must never show a scrollbar. A row's text runs to the right edge and only there is cut with "..." (full text = tooltip); the Clip button (on hover / the highlighted row) floats over the end of the text, and there is always room for all of it.
  The three scrolling lists (History, Clips, Events) fade at an edge with more rows beyond it (`.fades`, `updateFades`).
  No gold multikill number in the Events list (the text says it); the timeline markers keep it.
  Events is a framed box like the timeline's (panel colour, border, heading inside) whose edges line up with the video's top,
  the Play row's bottom and the timeline's right edge (`test_layout.py` checks it, and how many rows show). Its starting width
  fits a one-victim row; a Penta Kill row may end in "..." there - the owner's choice (Dec 2026), keep it.
  Tall windows (the owner has a 1440x2560 portrait screen; narrow windows): `pickLayout` in app.js puts Events under the timeline
  instead (`#main.below`: `#top` becomes `display: contents`, CSS `order`), the video exactly as tall as its picture (`--ar` =
  the video's shape) and Events take the rest (at least 6 rows, no handle). It picks whichever way the video is bigger (beside
  wins up to 10%), from the window, left column, timeline and video shape only - never the dragged Events width or the clip
  panel, so the list does not jump while the user does something.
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

    py tests/run_all.py            # everything, ~45 s and ~130 processor-seconds - REQUIRED before a change counts as done
    py tests/run_all.py --changed  # only what your change can have broken: while working
    py tests/run_all.py ui layout  # just some (see --list)
    py tests/run_all.py --fresh    # really everything, also the two heavy suites below even if nothing they depend on changed

**A change is not done until a full run has passed** (the owner's rule, Dec 2026). `--changed` and named suites are quick
looks while working: the skipping can miss things (the `package` rule is hand-written; a Windows, Edge or GPU driver update
reruns nothing; a suite that only sometimes fails stays "passed").
**A normal run reuses two suites** (`reuse=True` in `SUITES`): `buttons` (~70 processor-seconds: real Edge, every button measured in
pixels at five zoom steps) and `package` (~25: builds the exe), when everything they depend on is as it was when they last passed
- the viewer's files and the library for `buttons`, `exe_inputs()` for `package`, plus the versions of Python, the packages,
Windows (build), Edge and the graphics driver (`environment()`). Both are then said to be "not run again". `--fresh` runs them.
**What `--changed` leaves out**: a suite whose files have not changed since it last passed. Which files it used is noted
while it runs
(`tests/trace/sitecustomize.py` -> `tests/.work/passed.json`), so there is no list to maintain; browser suites depend on the
viewer's files and on what is *in* the fake library, `package` (builds and runs the exe) on its own rule (`exe_inputs` in
`run_all.py`: startup/ffmpeg/recorder files and import lines, not the page or the library code).
Suites run side by side, each suite (or part of one, `SUITES` in `run_all.py`) in its own "slot": a throw-away copy of the
app in `tests/.work/proj<N>` with its own viewer and port (`LOLREC_TEST_SLOT`, see `tests/common.py`). The browser suites' fake
games are made in a second by `tests/fixture.py` (the real `Session` and storage code on a fast clock, plus a test video);
recording for real from the loading screen is `test_loading.py`. Because that video is a stand-in, two checks play what the
recorder itself makes (keep them): `test_capture.py` in Edge (the real graphics-card encoder) and `test_app2.py` in the viewer
page (a recording the app just saved). A fake Data Dragon serves icons. A passing suite prints one line, a failing one
everything it printed (also `tests/.work/logs`; `-v` prints all).
**Keep it cheap** (measured in processor-seconds of everything the suites start, not in seconds on the clock - a Windows job object
adds that up exactly; the PC's own busy-ness, Defender scanning the files the tests create and so on are not in it). The runner starts the
next suite only while the whole PC is under what it does without us plus a third (never pinned, the PC stays usable). Running more
at once is no help and no priority tricks are used: **a test that fails because the PC is busy is a wrong test** (it asserts how
fast the PC is) - fix it so it waits for the thing, never give it more of the PC. Where the processor goes: starting programs
(Chromium ~3, Playwright's node ~1, the viewer ~1, per browser suite), real recordings, `buttons`' Edge. ffmpeg is the usual
suspect: measure a change to how the fake picture is made with `psutil` on the ffmpeg process (a "fix" once made it 50 times dearer):
- Never wait a fixed time where you can wait for the thing. In the viewer: `tests/web.py` (`watch(page)` before `goto`,
  `settle(page)` after doing something, `until(page, js)` for one condition); elsewhere poll for the condition.
- A fake game costs real seconds: make it only as long as the check needs.
- A long suite: cut it into parts (the script gets the part's name as argument).
- Never read every process's command line in a loop (psutil: about 1 s each time), and use a short connect time-out when
  asking whether something is up (Windows takes 2 s to refuse a connection).
- A suite with a fake League listens on its own port; the test config points at one where nothing listens.
- A fake game ends when the recorder has been *shown* its end, not at a fixed time (`common.Ending`): a game that closes
  one second after GameEnd fails whenever the recorder was a second late, which says nothing about lolrec. A game starts when
  the recorder first asks about it (`test_package.py`) or once the first picture exists (`test_loading.py`, `test_session.py`).
- Every wait is for the thing, with a generous limit (nothing is lost by it when the thing happens): `until()` defaults to 20 s,
  a first picture 90 s. A speed limit in a check is only for telling "quick" from "waited out a 20 s / 60 s time-out".
- Judge a recorder against what the test itself managed (the test window's own redraw rate in `test_capture.py`), not against a
  number that only holds on an idle PC.
- A test only ever ends processes it can show are its own (`apphelp.ours`): Windows reuses an ended program's number at
  once, so a number from a log can be anybody's program by now.
**Screenshots land in `tests/.work/shots` - open the relevant ones (Read tool) and look at them** after any visual change; a green
test does not prove it looks right. When you fix or add something: add a check to the matching `tests/test_*.py` (or a new suite
in `SUITES` in `run_all.py`; cut a suite that grows much past ~10 s into parts), reproduce the bug first when you can. Use `BASE` / `PROJ`
from `common.py`, never a fixed port or path. Do not run two copies at once (viewers on ports 29901 and up, mocks 29990-29996;
run_all refuses to start if one is busy). A test script run by hand (`py tests/test_x.py`) uses slot 0: `tests/.work/proj`, port 8799.
The owner's real lolrec may be running (port 8765) while you test; it restarts itself when you edit files - that is fine.
Never start the real app from a test copy or a worktree without the test variables below (it would point the Windows
start-up entry at that copy, and its config/cache/log would land in the real `%LOCALAPPDATA%\lolrec`): `common.py` sets `LOLREC_DATA` (= the slot's throw-away copy), `LOLREC_TEST_DESKTOP_LOG` (desktop actions ->
a log file, no tray) and `LOLREC_TEST_NO_PROC` (never look at the real League processes) and `LOLREC_TEST_CAPTURE=fake` (the recorder films a generated
picture, never this PC's screen) for everything tests start. Two suites open small real windows for a few seconds on purpose:
`capture` (films plain Win32 test windows with the real encoder and checks the video clock with a white flash; also plays two
-60 dB tones (inaudible) for ~2 s - one from the test process = "the game", one from an unrelated process - and checks that only the
first is recorded, in step with the picture) and `window` (lolrec's app window and Windows' folder window).
**Test windows must never get in the owner's way** (they type while tests run): `window` opens its windows on a desktop of its own
that is never shown (`tests/hidden_desktop.py`); `capture` must film on the real screen (WGC does not draw other desktops), so its
windows open at the bottom of the stack without activation - not Tk (it always takes the keyboard), not WS_EX_TOOLWINDOW or
WS_EX_NOACTIVATE (WGC refuses those). Muting a test sound in the mixer mutes it for the recorder too (and Windows remembers
python.exe's volume: never call `waveOutSetVolume` in a test).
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
