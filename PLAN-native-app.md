# Plan: an app that just works

Goal: install once, then forget it. It notices League, records every game, tells you when it is saved, and the games are one
click away. No other program to babysit, no console windows, no "run this, then that".

## Done (Dec 2026)

- **One background app with a tray icon** (`Start lolrec.bat`, Start menu, start with Windows): recorder + viewer server + tray
  in one process, automatic package install, self-restart on code changes (never during a game), crash recovery.
- **A notification when a game is saved**; clicking it opens the game. (The old "After a game" setting with several choices was
  never built; there is just the notification.)
- **Own recording instead of OBS** (`lolrec/capture.py`): ffmpeg window capture + hardware encoding for the picture, WASAPI
  loopback of the speakers for the sound. No OBS, no passwords, nothing to set up.
- **A portable one-file `lolrec.exe`** (`build.py`): see item 1 below for what is left (size).
- **League-only sound** instead of everything on the speakers (process loopback, no extra package).
- **Own window** instead of a browser tab: Edge (or Chrome) in "app" mode with a profile of its own (`lolrec/winsys.py`).
  This replaced the sketch of using `pywebview`/WebView2: it needs no extra package and gives the same result.

## What is left, in order of payoff

### 1. One portable executable - first version done, now: make it small
Golden standard (the owner's words): **File Pilot** - a single small executable, only what is necessary to run, no installer
needed.

**Done (Dec 2026)**: `py build.py` -> `dist/lolrec.exe`, one file, **19 MB** (53 MB with the standard ffmpeg), Python + packages
+ `web/` + our own slim ffmpeg inside, runs on a PC with nothing installed; data lives in `%LOCALAPPDATA%\lolrec` (same as a checkout), games in `Videos\lolrec` by default; no pip, no self-restart;
the first start adds the start-up entry (no Start-menu entry: that is for the installer); leftovers in Temp from a killed copy are removed. The slim ffmpeg
(`tools/ffmpeg-build`, 11 MB, built with MSYS2) has only what lolrec uses. The `package` test suite builds the exe and runs it
alone in an empty folder (starts, viewer, records a game, makes a clip, one copy only, crash recovery).

**Left**
- Not tested on this PC: the slim ffmpeg's AMD (AMF) and Intel (QSV) encoders (they are built in; only NVENC could be tried).
- A little more: check what else in the 19 MB can go (Python modules, flask extras); more is not needed for now.
- One-file unpacks ~30 MB into Temp on every start (was 124 MB): fine for now.
- **Later, a minimal installer** wrapped around the exe (per-user, no admin rights): Start-menu entry, start with Windows,
  uninstaller. It must never touch the games folder or `%LOCALAPPDATA%\lolrec` (settings, cache).
- Updates: an update check on start against a releases page comes after the installer, not before.
- Known caveat: single-file PyInstaller programs are sometimes flagged by antivirus software; code-signing would fix that.

### 2. Voice chat in the recording (only if wanted)
Done (Dec 2026): the recording has **only League's own sound** (`lolrec/procaudio.py`, Windows' process loopback; music, Discord and
other programs are not in it). Riot's voice chat is not in it either (it is played by another program). If it is ever wanted, a
second process loopback of that program could be mixed in as an option.

### 3. A real file drag out of the clip list (needs a native shell)
A browser page can only drag a download to a folder or the desktop, not into a web app such as WhatsApp Web. A native shell
(Tauri/Electron, or a small WebView2 host) can start a real OS file drag, so a clip could be dropped straight into a chat.
Until then: *Copy file* + Ctrl+V.

### 4. Smaller ideas
- The viewer showing a "reload" hint after its page code changed (today: F5).

### Rejected on purpose (owner's decisions - do not add)
- **No "Pause recording"**: the whole game is always recorded; clips are cut afterwards. A pause would skip game time in the
  video and break the one-to-one timeline (video time = game time + offset).
- **No fallback capture of the whole monitor**: if filming League's window ever fails (e.g. a black picture in exclusive
  fullscreen), the cause must be found and fixed, not hidden by a fallback. The existing warning when no picture arrives stays.

## Decisions

- **Stay with Python?** Yes. Everything works, and Python + a tray + a web UI is enough. A rewrite would only pay off for item 3.
- **Sharing with others?** Yes, eventually: item 1 matters most; the README already says lolrec is not endorsed by Riot.

## Risks worth knowing

- League/Riot can change the Live Client API or the process name; detection uses both the process and the API, and the
  recorder falls back to starting when the API answers.
- Anti-cheat (Vanguard): lolrec only films the window with Windows' own capture API and reads the official Live Client API; it
  injects nothing into the game. If League is in exclusive fullscreen the picture could come out black (not seen yet).
- Different graphics cards: only NVIDIA (NVENC) has been tried; AMD and Intel fall back automatically, the processor last.
- Windows toasts/tray behave slightly differently between Windows 10 and 11.
