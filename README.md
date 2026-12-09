# lolrec

A local League of Legends game recorder and replay viewer: it records every League game with OBS, logs the
game's events, and gives you a viewer with a draggable, zoomable timeline, filters (your kills, multikills, pentakills...),
an events list, and clip export for sharing.

Two small programs:

- **recorder** (`recorder.bat`) - runs in the background while you play. Notices a game, tells OBS to record, logs events.
- **viewer** (`viewer.bat`) - a local web page (http://127.0.0.1:8765) to browse games, watch them, make clips, change settings.

## One-time setup (Windows 10)

**1. Python** - install Python 3.10+ from https://www.python.org/downloads/ . On the first installer screen tick **"Add python.exe to PATH"**.

**2. OBS Studio** - install from https://obsproject.com/ (version 28 or newer), then:

- *Tools > WebSocket Server Settings*: tick **Enable WebSocket server**, tick **Enable Authentication**, set a password.
- *Settings > Output > Recording*: set **Recording Format** to **Hybrid MP4** (or Fragmented MP4). Both survive a crash and play in the browser.
- In your scene add a **Game Capture** source (mode: *Capture any fullscreen application*) - or **Display Capture**.
  For sound, use **only one** audio source: OBS already has **Desktop Audio** by default, which captures the game. Do **not**
  also add *Application Audio Capture* for the same game, or everything is recorded twice (double audio). If you want the
  game without Discord/music, remove Desktop Audio and use Application Audio Capture alone instead.
  In League, use *Borderless* or *Fullscreen*.
- Leave OBS running (minimised to the tray is fine) whenever you play.

**3. lolrec** - unzip this folder anywhere, then double-click **setup.bat** (installs the Python packages, including a private
copy of ffmpeg for clips - you don't need to install ffmpeg yourself).

Then double-click **viewer.bat**, click **Settings** (bottom left), enter your OBS password and press **Test connection**.
You never need to edit `config.json` by hand.

### Updating from an older version
Unzip over the old folder and run **setup.bat** again. Your `games` folder and `config.json` are not in the zip, so they are kept.
Old games still work (the viewer detects their video frame rate the first time you open them).

## Daily use

1. Start OBS.
2. Double-click **recorder.bat** and leave the window open. It waits for a game, records it, and saves it when it ends.
3. Double-click **viewer.bat** whenever you want to look at games.

**Test it first:** start a *Practice Tool* game, play ~1 minute, quit. The recorder window should say "Saved ...".

The recorder always starts OBS as soon as the League game process appears (the loading screen), so the video includes game second 0. (This is not a setting.)
The viewer starts playback at game second 0 and hides the loading screen. (If `psutil` is missing it falls back to starting
when the game's API answers, about 1 second in. Setup installs it.)

## The viewer

**History** (left): newest first. Each row shows your champion's icon, the champion, Win/Lose and your score (K/D/A) first;
the mode, date, length and file size are the smaller grey line, and your best multikill is the one gold badge. Hover a row
for *Delete*. All games are kept until you delete them or a limit from Settings is reached (see below).
The mode is shown by its real name: League reports internal code names (ARAM Mayhem is `KIWI`, Arena is `CHERRY`), and lolrec
translates them with a list in `lolrec/names.py`. A mode not on the list yet shows its code; add one line there to name it.
Every game mode is recorded; there is no mode filter.
The bottom-left shows how much space the library uses and, if you set a limit, how much of it is used.

Champion icons come from Riot's public Data Dragon and are downloaded once into the `cache` folder (by the viewer, not your
browser). Offline, or for an unknown champion, a tile with the champion's first letters is shown instead. Monsters and turrets
get a small symbol, and their names are readable (`SRU_Red.8.1` shows as *Red Brambleback*, `sru_dragon_fire` as *Infernal Drake*).

**Timeline**
- Click or drag anywhere on it (including the edges) to scrub. Dragging past either end goes to the start or end.
- A dashed line follows the mouse and shows the time you will land on, to the millisecond. It snaps to video frames
  (60 fps = 16.7 ms steps), since you cannot land between frames.
- Mouse wheel zooms around the pointer, Shift+wheel pans, the strip underneath shows the whole game with your zoom window
  (drag it to pan). Zoom in far enough to put the playhead on a single frame.
- Click a marker to start playback 3 seconds before it (change this in Settings > Viewer).
- Settings > Viewer takes its times in milliseconds (1000 ms = 1 s): the jump before an event (default 3000 ms) and how much a
  clip includes before and after an event (default 4000 ms each).
- Settings > OBS connection: a saved password shows as dots and is never shown again. Type into the field to replace it, clear it
  to remove it, and use *Test connection* to check it.

**Filters**: your kills, multikills, deaths and assists are shown by default. One toggle, *Others' events*, adds everyone
else's kills and multikills.

**Layout**: the video, controls, timeline and Events list always fit the window with no page scrolling; the video and the Events list share the leftover height. Lists that scroll (Events, History, Clips) use a thin dark scrollbar that matches the page.

**Player**: there are no browser controls on the video. Click the video (or press Space) to play/pause, use the Play (▶/❚❚), Mute (speaker) and
volume controls directly under the video (`M` mutes, `F` is fullscreen). The volume only affects this viewer, never exported clips. The speaker button shows the current sound: waves = sound on, an X = muted or volume 0; click it (or press `M`) to switch. Unmuting after turning the volume down to 0 brings back the volume you had before. Hover the volume slider (it lights up) and use the mouse wheel to change the volume in 5% steps.

**Events list** (under the timeline) works like YouTube's captions: the event the video has reached is highlighted and the list
scrolls to keep it centered. It stops scrolling while your mouse is over the list, and if you scroll it by hand a *Follow video*
button floats at the top or bottom edge of the list (whichever side the video is on); it also resumes by itself after a few seconds. The highlighted row always shows its **Clip** button, and
pressing `C` clips the highlighted event without touching the mouse. Clicking an event highlights it right away while the
3-second lead-in plays.

**Keys**: `N` / `P` next / previous marker (`P` before the first marker goes to the start, `N` after the last goes to the end),
`,` and `.` step one frame, `I` / `O` set clip start / end, arrows skip 5 s, Space plays/pauses.

**Events list**: every event shows the same way: the champion who did it, an arrow, then who/what it was done to (one icon, or
several for a multikill). Your own events read "You killed Ahri", "Zed killed you" and "Kai'Sa: Triple Kill".

**Resizing**: drag the thin bar between the left column (History / Clips) and the main area to make the column wider or narrower
(double-click resets it). It can't get narrower than the width where its widest row still fits completely, so nothing is cut off and there is no sideways scrollbar. Drag the small handle above *Events* to make the list taller or shorter (never shorter than three rows); the video always takes the
remaining height, so the window never gets a scrollbar. Both sizes are remembered in this browser.

**Clips**: press **Clip** on any event (or press `I`/`O` while watching) to set a range. Drag its gold edges on the timeline
or type exact times. Choose a quality - *Balanced*, *Best*, or *Fit under N MB* (two-pass encode, so it really fits, e.g. for
Discord) - and press **Create clip**. When it is done the clip panel closes by itself and a message offers *Show in folder* and
*Copy file*; press **Clip** again to make another one. *Close* just closes the panel without making anything. Clips are re-encoded, so they start and end on the exact frames you chose. They go to the
clips folder, show up in the **Clips** tab, and have *Show in folder*, *Copy file* (puts the file on the Windows clipboard so
you can paste it into Discord with Ctrl+V - untested on a real Windows machine so far) and *Delete* (hover a clip in the list, or open it). To put a clip into a web app like WhatsApp Web or Discord in the browser, use *Copy file* and press Ctrl+V in the chat, or *Show in folder* and drag the file from Explorer. (A web page cannot hand a real file to another web page; the planned native app can.)

## Storage and clean-up

Settings > Storage: choose the **games folder** (any drive, e.g. `D:/LoL`), the **clips folder**, and **one** automatic clean-up rule:

- *Keep everything* - nothing is deleted unless you delete it.
- *Keep the latest N games* - after each recorded game, anything older than the newest N games is deleted.
- *Use at most N GB* - after each recorded game, the oldest games are deleted until the total is under N GB.

Only one rule can be active, so there is never any doubt about which limit applies. The settings show how much is used right
now against the rule you picked, and the bottom-left of the window shows the same. The newest game is never deleted, and
clips are never touched by clean-up. Changing the folder does not move existing games. The **Save** button is only active when
something changed, and the dialog stays open after saving; click outside it (or Close) to leave.

Deleting a game never deletes clips you made from it.

## Files

`games/<date>_<champion>/` contains `video.mp4` and `game.json` (roster, every raw game event, the derived markers).
`config.json` holds the settings; most are in the viewer's Settings, the rest (multikill window, sync adjustment,
polling) are documented in `lolrec/config.py`.

## Adding features later

Everything on the timeline comes from **analyzers** in `lolrec/analyzers.py`. An analyzer is a function that reads the
recorded game (`game["events"]`, `game["players"]`, `game["me"]`) and returns markers, e.g.:

```python
@analyzer
def first_blood(game, cfg):
    return [{"id": f"fb-{e['EventID']}", "t": e["EventTime"], "type": "first_blood", "label": "First Blood"}
            for e in game["events"] if e.get("EventName") == "FirstBlood"]
```

Run `py reanalyze.py` to apply it to every game you already recorded. The viewer creates a filter toggle for any new marker
`type` automatically (add a colour in `TYPE_META` in `web/app.js` if you care). The raw event log is kept for every game.

## Notes and limits

- Events come from League's Live Client API: kills, deaths, assists, objectives, roster and final scores. Augments are not in that feed.
- Replays you watch in the League client are detected and not kept. Games that never start are discarded too.
- If markers are consistently early/late in the video, nudge `sync_adjust_seconds` in `config.json`.
- The viewer only answers requests addressed to localhost and requires a special header for anything that changes data, so a
  web page you happen to visit cannot delete your games.
- Not endorsed by Riot Games. This only reads the game's official local Live Client API; it reads no memory and gives no in-game advantage.


## When the recording stops
After the game ends (the nexus falls) the recorder keeps recording while the end screen is up, and stops as soon as you click
*Continue* and the game closes - within about a second - so your desktop or the launcher is not recorded. (If you leave the end
screen open for 3 minutes it stops anyway; change `post_game_max_seconds` in config.json.) Older recordings made before v2.5 kept
recording for a few seconds after the game closed.

## Developing (with Claude Code)
The folder includes `CLAUDE.md` (project notes for Claude Code) and `tests/` (automated checks that drive the viewer in a headless
browser and take screenshots). To run them: `py -m pip install -r requirements.txt -r requirements-dev.txt`, once
`py -m playwright install chromium`, then `py tests/run_all.py` (use `py`, like the .bat files, so the tests use the same Python as
lolrec). A full run takes about 20 seconds (the suites run side by side). Test data lives in `tests/.work`, never in your real library; the tests don't open Explorer, touch your clipboard or contact OBS.
