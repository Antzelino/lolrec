# Plan: from "scripts + OBS" to an app that just works

Goal: install once, then forget it. The app notices League, records every game, tells you when it is saved, and the
viewer is one click away. No OBS window to babysit, no console windows, no "run this, then that".

What exists today already does the hard parts: detecting a game (process + API), recording from the loading screen, event
logging, analyzers, the viewer, clips, retention. The plan below is mostly *packaging and removing manual steps*, in
order of payoff per effort. Each phase is useful on its own - stop whenever it is good enough.

## Phase 1 - One tray app (small; biggest everyday improvement)

- A single background program with a tray icon replaces `recorder.bat` + `viewer.bat`: it runs the recorder loop and the
  viewer server together. Tray menu: *Open viewer*, *Pause recording*, *Settings*, *Quit*, plus a status tooltip
  ("Waiting for a game" / "Recording Kai'Sa - 12:40" / "Saved").
- Starts with Windows (a Startup-folder shortcut, toggled in Settings).
- No console windows: run with `pythonw`/a windowed build; logs go to a file visible from the tray menu.
- **OBS managed for you**: when League's process appears, the app launches OBS itself minimised
  (`obs64.exe --minimize-to-tray`), connects over the WebSocket, records, and (optionally) closes OBS after the game.
  Removes "leave OBS open" without changing how capture works. Needs OBS installed once; the path is auto-detected.
- Tech: Python (reuse everything) + `pystray` for the tray. Effort: a day or two of focused work.

## Phase 2 - Post-game moment (small)

A setting, *After a game*: **Do nothing** / **Notification** / **Open the viewer**.
- Notification: a Windows toast "Game saved - Kai'Sa, 12/4/9, Penta Kill  [Open]" (`winotify`/`windows-toasts`).
  Clicking opens the viewer straight on that game.
- Open the viewer: pops the viewer window on the new game, scrolled to your best moment.
- Optional: a "highlights" summary (pentas, quadras, longest streak) in that popup.
- The viewer lives in its own window (WebView2, which ships with Windows 10/11 via Edge) instead of a browser tab:
  `pywebview` gives a native window around the same web UI - no rewrite of the front end.

## Phase 3 - Zero-config OBS (medium)

The remaining friction is OBS setup (scene, capture source, audio, WebSocket password, recording format).
- Ship a **portable OBS** inside the app's own folder with a pre-made profile and scene (game capture + League audio,
  Hybrid MP4, WebSocket enabled on a generated password). First-run wizard: choose the folder to store games, done.
  OBS is open source (GPL), so bundling is allowed as long as its license is shipped along. Cost: a bigger download (~300 MB).
- The app owns that OBS instance, so there is nothing for you to configure or break, and your own OBS stays untouched.
- Wizard also offers: games folder + size limit, "after a game" behaviour, start with Windows.

## Phase 4 - Installer and updates (medium)

- Build with PyInstaller into a folder or single exe, wrap in an installer (Inno Setup): Start-menu entry,
  uninstaller, per-user install (no admin rights needed).
- Update check on start against a releases page; the installer upgrades in place and never touches `games/` or `config.json`.
- Crash reporting to a local log; "Export diagnostics" button for when something breaks.

## Phase 5 - Own capture instead of OBS (large; optional - only if OBS becomes the bottleneck)

Replace OBS with built-in capture: Windows Graphics Capture for the game window, WASAPI process-loopback for League's
audio only, hardware encoding (NVENC/AMF/QuickSync) via ffmpeg or a small native helper. Benefits: one fewer dependency,
smaller install, lower overhead. Costs: this is real engineering (capture edge cases, multi-monitor, HDR, encoder
differences, anti-cheat friendliness) and OBS already solves it well. Recommendation: do phases 1-4 first and decide later.

## Decisions to make before building

1. **Stay with Python or rewrite?** Recommendation: stay. Everything works, and Python + a tray + a web UI is enough.
   A rewrite (Tauri/Electron) would mostly cost time without adding capability; revisit only for phase 5.
2. **Bundle OBS (phase 3) or keep using yours (phase 1)?** Bundling is smoother but heavier; phase 1 already removes the
   daily annoyance.
3. **How noisy after a game?** Default suggestion: a quiet notification, with the "open viewer" option for people who want it.
4. **Sharing with others?** For personal use none of the packaging/licensing work matters. If friends will use it, phases 3-4
   (wizard, installer) become important, and a short disclaimer that it is not endorsed by Riot is already in the README.

## Risks worth knowing

- League/Riot can change the Live Client API or the process name; detection uses both the process and the API so one
  change does not break recording, and the recorder falls back to API-only start.
- Anti-cheat (Vanguard) and capture: OBS Game Capture is widely used with League and is fine; Phase 5 would need re-checking.
- Windows toasts/tray behave slightly differently between Windows 10 and 11 - test on your machine at each phase.


## Drag a clip into any app
A browser page can only drag a download out to the OS (a folder or the desktop), not into a web app such as WhatsApp Web. A native shell (Tauri/Electron) can start a real OS file drag from the clip list, so dragging a clip straight into a chat would work everywhere. Until then: Copy file + Ctrl+V.
