# lolrec - notes for Claude Code

lolrec is a **local League of Legends game recorder and replay viewer** for Windows. It is developed and tested on the owner's
**Windows 10** PC (who mostly plays ARAM Mayhem); it may be shared with other players later, so keep it general.
It records every game with OBS, logs events from League's Live Client Data API, and serves a local web viewer.
The owner is not a programmer: explain outcomes in plain words, keep replies short, and when a UX question has a standard,
obviously-best answer, implement it; if not, do the simplest thing and say so. They give feedback in rounds and like it when
every point is answered (fixed, or explained why not).

## Layout
- `recorder.py` / `lolrec/watcher.py` - waits for a game (League process on the loading screen, or the API), starts OBS over
  WebSocket, runs a `Session` (`lolrec/session.py`), stops when the game is **left** (end screen closed), prunes old games.
- `lolrec/analyzers.py` - turns events into timeline markers (`kill`, `death`, `assist`, `multikill`, `*_other`). Adding a marker
  type = one `@analyzer` function; **bump `ANALYSIS_VERSION` whenever analyzer output changes** (games are re-analyzed on start).
- `lolrec/names.py` - readable names for monsters/turrets/minions (`SRU_Red.8.1` -> Red Brambleback).
- `lolrec/storage.py` - library listing/summaries, retention (one rule: keep everything / latest N games / at most N GB; oldest
  first; the newest game and clips are never deleted), delete, usage.
- `lolrec/clips.py`, `ffmpegutil.py` - frame-accurate clip export (ffmpeg bundled via imageio-ffmpeg), size-target two-pass encode.
- `lolrec/icons.py` - champion icons from Riot Data Dragon, cached in `cache/` by the server (the browser never contacts Riot).
- `lolrec/config.py` - defaults + migration (`CONFIG_VERSION`). `config.json` is the user's file: never commit or overwrite it.
- `viewer.py` + `web/` (`index.html`, `style.css`, `app.js`, vanilla JS, no build step) - the viewer on http://127.0.0.1:8799.
  Security: Host must be localhost, mutating requests need header `X-LolRec: 1` and a matching Origin, paths go through
  `safe_game_dir`, the OBS password is never sent to the browser.
- `PLAN-native-app.md` - the later plan for a tray app (not started). `README.md` - user-facing docs: **update it with every
  user-visible change**.

## Key facts
- Video time = game time + `video.offset` (median of recording-time minus gameTime over the polls). Recording starts on the
  loading screen, so the timeline domain starts at game second 0.
- The viewer has no native video controls (own Play/Mute/volume; right-click is blocked). Volume never affects exports.
- Left column and Events list are resizable; the left column's minimum is *measured* from its widest row; the window must never
  show a scrollbar (video takes the leftover height). Events minimum = exactly 3 rows (`--row-h`).
- Event rows always read: killer icon, arrow, victim icon(s), then text ("You killed Ahri", "Zed killed you", "Kai'Sa: Penta Kill").
- Removed on purpose (do not bring back unasked): Keep, Moments tab, "multikills at least" filter, Download/Drag buttons,
  the Settings "Recording" section (always records from the loading screen; always records every game mode).
- Settings > Viewer shows times in **ms**; config.json still stores seconds (`seek_lead_seconds`, `clip_*_seconds`).
  The OBS password field shows dots for a saved password (a dummy value; the real one never reaches the browser).

## Testing - do this for every change, before saying it is done
Everything runs on the owner's **Windows 10 PC** (not a Linux sandbox). Always use `py`, the Python that `recorder.bat` /
`viewer.bat` start (3.15 here); plain `python` on this PC is a different install (Microsoft Store 3.13).
One-time setup: `py -m pip install -r requirements.txt -r requirements-dev.txt` then `py -m playwright install chromium`.

    py tests/run_all.py            # all suites, ~20 s (~40 s right after a change in lolrec/)
    py tests/run_all.py ui layout  # just some (see --list)

All suites run at the same time, each in its own "slot": a throw-away copy of the app in `tests/.work/proj<N>` with its own copy
of the fake games, its own viewer and port (`LOLREC_TEST_SLOT`, see `tests/common.py`). The fake games are recorded by
`make_library.py` (the real recorder against a mock League API and a fake OBS); the last good library is kept in
`tests/.work/library` and reused while `lolrec/*.py` is unchanged (make_library still runs as a test). A fake Data Dragon server
serves icons. Suites drive the viewer with Playwright; each suite's output is printed when it finishes (also `tests/.work/logs`).
Suites run under load, so never assert right after an async UI action: wait for the condition (`wait_for_function`).
**Screenshots land in `tests/.work/shots` - open the relevant ones (Read tool) and look at them** after any visual change; a green
test does not prove it looks right. When you fix or add something: add a check to the matching `tests/test_*.py` (or a new suite
in `SUITES` in `run_all.py`; split a suite that grows much past ~15 s), reproduce the bug first when you can. Use `BASE` / `PROJ`
from `common.py`, never a fixed port or path. Do not run two copies at once (viewers on ports 29901-29912, mocks 29989-29994;
run_all refuses to start if one is busy). A test script run by hand (`py tests/test_x.py`) uses slot 0: `tests/.work/proj`, port 8799.
Tests must never touch the owner's real desktop or data: no paths outside `tests/.work` (on Windows `/proc/x` is just `C:\proc\x`),
no real OBS (the test config points OBS at an unused port), and "Show in folder" / "Copy file" only write to `tests/.work/desktop<N>.log`
while `LOLREC_TEST_DESKTOP_LOG` is set (run_all sets it for each test viewer).

Things the automated tests can NOT prove (check by hand): real OBS, the real League process/API, Copy file and Show in folder
(Windows clipboard / Explorer), real champion icons from Riot, audio loudness.

## Conventions
- Python 3, minimal dependencies (requests, flask, obsws-python, psutil, imageio-ffmpeg). `.bat` files use CRLF.
- Keep `web/app.js` dependency-free; check syntax with `node --check web/app.js` after editing.
- Don't add features the owner did not ask for; ask or note ideas at the end of a reply instead.
- Release: zip the `lolrec` folder without `config.json`, `games/`, `cache/`, `tests/.work/`, `__pycache__`, `.git`.
