# lolrec

A local League of Legends game recorder and replay viewer: it records every League game by itself (no other program needed),
logs the game's events, and gives you a viewer with a draggable, zoomable timeline, filters (your kills, multikills, pentakills...),
an events list, and clip export for sharing.

It is one program that runs quietly in the background (an icon in the taskbar corner): it notices when a game starts, films
the game window and records the sound, logs the game's events, and shows them in its own window to browse games, watch them,
make clips and change settings.

![The viewer: your games on the left, the video with the list of your kills, deaths, assists and multikills beside it, and the timeline below](docs/screenshots/main.jpg)

Making a clip: zoom in on a moment, drag the gold edges, and press *Create clip*.

![Making a clip of a triple kill](docs/screenshots/clip.jpg)

<sub>Player names and chat are blurred in these pictures. League of Legends and its artwork belong to Riot Games.</sub>

## One-time setup (Windows 10)

**1. Python** - install Python 3.10+ from https://www.python.org/downloads/ . On the first installer screen tick **"Add python.exe to PATH"**.

**2. lolrec** - download it (the green **Code** button on GitHub > **Download ZIP**), unzip the folder anywhere, then
double-click **Start lolrec.bat**. The first time, it installs the Python
packages lolrec needs (including a private copy of ffmpeg, which does the recording and makes clips - you don't need to
install anything else); you see the progress in its window, which closes by itself when lolrec is running. It then opens lolrec's window.

There is nothing to set up: no recording program, no passwords. You never need to edit `config.json` by hand.

That's all. From now on lolrec starts by itself when you sign in to Windows (untick *Start with Windows* in its tray menu or
in Settings if you don't want that).

### The portable version: one file, no Python
Double-click **Build lolrec.bat** (after *Start lolrec.bat* has run once, so the packages are installed). It makes
**`dist/lolrec.exe`** and starts it; if lolrec is running, it asks you to quit it first. The result is a single file (about 19 MB) that has Python, every package, ffmpeg and the
viewer inside, so it runs on any Windows 10/11 PC with nothing installed. Put it in any folder and double-click it. Like every
other lolrec it keeps its settings, cache and log in `%LOCALAPPDATA%\lolrec` (see *Files*) and your games in your Videos
folder, in `lolrec` (change that in Settings > Storage). It starts with Windows like above, but adds nothing to the Start menu
(that is for a later installer). It never installs anything and does not restart itself when files change; to update, run
*Build lolrec.bat* again, or quit lolrec (tray menu), replace `lolrec.exe` and start it.
(While running it unpacks about 35 MB into your Temp folder, and removes that when it ends. Some antivirus programs distrust
single-file programs made this way: if yours blocks it, allow it. Without the slim ffmpeg - see `tools/ffmpeg-build` - the
exe is 53 MB.)

### Updating from an older version
Unzip over the old folder - you can leave lolrec running. It notices its files changed and restarts itself to use them (never
during a game: it waits until the game is saved), and if the new version needs other Python packages it installs them first.
Your games, settings and cache are not in the zip (they are in your games folder and in `%LOCALAPPDATA%\lolrec`), so they are kept. Old games still work (the viewer detects their
video frame rate the first time you open them). Versions before December 2026 kept a folder per game in your games folder,
and data files next to your videos and clips: on its first start lolrec moves the data into its own folder (see *Files*) and
leaves just the videos, named after the game. (Updating from a version that still had `recorder.bat`/`viewer.bat`: close
those windows and double-click **Start lolrec.bat** once.)

## Daily use

Nothing to do: just play. lolrec runs in the background from the moment you sign in to Windows (it uses next to no CPU while
it waits). It records every game by itself and shows a Windows notification when a game is saved - click it to watch the game.

**What is recorded:** the League game window (not the rest of your screen - other windows on top of it are not in the video),
at the size you play at (a 1440p game is recorded in 1440p, a 900p one in 900p), 30 frames per second, made by your graphics card (NVIDIA, AMD or Intel; the
processor does it if there is none) so the game is slowed down as little as possible. The sound is **the game's own sound only** (Windows can record
one program's sound by itself; this needs Windows 10 version 2004 or newer) - not your music, Discord or voice chat, and it does not matter which speakers or headset you use. One hour at 1080p is about 2 GB (less when little is happening; more at a bigger size, about 3 GB at 1440p; NVIDIA cards - other cards make bigger files).
You can change this in `config.json` (add the line; the file only lists what differs from the usual): `video_height` (e.g. 1080 to record a bigger game window smaller; never enlarges), `video_fps` (60 is smoother, about 40% bigger),
`video_quality` (default 30; lower = better picture and bigger files, e.g. 25 is clearly sharper and about 1.7× bigger), `video_bitrate_mbps` (the most a busy moment may use at 1080p, default 10, more for a bigger picture; raise it when you raise the quality, e.g. 20)
and `record_audio` (false = no sound).

**What recording costs the game:** Windows itself takes a little as soon as anything films a window. With a frame-rate limit
set in League and some power to spare on the graphics card, no frames are lost. With the card flat out, expect a few percent
(measured with a stand-in game on an RTX 3070 and a 144 Hz screen: between 1% and 7%).
lolrec only films the window like any screen recorder; it does not touch the game.

**The tray icon** (bottom right of the taskbar; on Windows 10 new icons start hidden behind the **^** arrow - drag it onto
the taskbar to always see it): a dark tile with a gold ring. The dot in the middle turns **red while a game is being
recorded**; hover it to see what lolrec is doing.
- **Click** it to open lolrec's window (if it is already open, it comes to the front).
- **Right-click** for the menu: *Open lolrec*, what it is doing right now, *Start with Windows*, *Open log*, *Save logs for support*,
  the version (greyed out, e.g. *v0.31*) and *Quit lolrec*.
  Quitting also closes lolrec's window. Quitting during a game asks first, and saves the game as far as it was recorded.
- **When the games drive is getting full** (under 20 GB free, about 10 hours of games) a notification says so, between games
  (when lolrec starts and after each saved game, never in the middle of one), and again more urgently under 3 GB - so a game is
  never lost to a full disk. It is said once, not after every game.

**Start lolrec.bat** (or `lolrec.exe`) starts lolrec if it isn't running, or just opens its window
if it is - there is only ever one lolrec running. Closing the window does not stop lolrec: it keeps recording from the tray.

**lolrec's window** is Microsoft Edge (or Chrome, if there is no Edge) showing lolrec's page as an app: no tabs, no address bar,
its own taskbar button, and its own size and position, which it remembers. It does not touch your normal browser, its tabs
or its sign-ins. (The same page is also available at http://127.0.0.1:8765 in any browser on this PC.)

The viewer's bottom-left corner shows the recorder too: "Recorder on - waiting for a game", or a red dot and
"Recording Kai'Sa - ARAM Mayhem". If something went wrong with a recording (e.g. the game window could not be filmed, so the
game has no video), it says so there in orange, and a notification tells you right away.

**When the recording stops:** after the nexus falls lolrec keeps recording while the end screen is up, and stops as soon as
you click *Continue* and the game closes - within about a second - so your desktop or the launcher is not recorded. (If you
leave the end screen open for 3 minutes it stops anyway; change `post_game_max_seconds` in config.json.)

**Replays** you watch in the League client are not recorded.

**Test it first:** start a *Practice Tool* game, play ~1 minute, quit. A notification should say "Game saved".

The recorder always starts filming as soon as the League game process appears (the loading screen), so the video includes game second 0. (This is not a setting.)
The viewer starts playback at game second 0 and hides the loading screen. (If `psutil` is missing it falls back to starting
when the game's API answers, about 1 second in. Setup installs it.)

## The viewer

**History** (left): newest first. Each row shows your champion's icon, the champion, Win/Lose and your score (K/D/A) first;
the mode, date, length and file size are the smaller grey line, and your best multikill is the one gold badge. Hover a row
for a small bin icon (*Delete*; every icon button says what it does when you point at it). All games are kept until you delete them or a limit from Settings is reached (see below).
The mode is shown by its real name: League reports internal code names (ARAM Mayhem is `KIWI`, Arena is `CHERRY`), and lolrec
translates them with a list in `lolrec/names.py`. A mode not on the list yet shows its code; add one line there to name it.
Every game mode is recorded; there is no mode filter.
The bottom-left shows how much space the library uses and, if you set a limit, how much of it is used.

Champion icons come from Riot's public Data Dragon and are downloaded once into the `cache` folder in lolrec's data folder (by the viewer, not your
browser). Offline, or for an unknown champion, a tile with the champion's first letters is shown instead. Turrets, minions and
monsters show the game's own pictures: turrets and minions blue for your team's and red for the enemy's, as in the game
(on the ARAM maps the red side's last turret is purple, as the game shows it). Data Dragon has no such pictures, so these
come from Community Dragon (a fan-run copy of the game's files), downloaded and kept the same way, with a small drawn symbol
when offline. Their names are readable (`SRU_Red.8.1` shows as *Red Brambleback*, `sru_dragon_fire` as *Infernal Drake*).

**Timeline**
- Click or drag anywhere on it (including the edges) to scrub. Dragging past either end goes to the start or end.
- A dashed line follows the mouse and shows the time you will land on, to the millisecond. It snaps to video frames
  (30 fps = 33.3 ms steps), since you cannot land between frames.
- Mouse wheel zooms around the pointer, Shift+wheel pans, the strip underneath shows the whole game with your zoom window
  (drag it to pan). Zoom in far enough to put the playhead on a single frame.
- Click a marker to start playback 3 seconds before it (change this in Settings > Viewer).
- Settings > Viewer takes its times in milliseconds (1000 ms = 1 s): the jump before an event (default 3000 ms) and how much a
  clip includes before and after an event (default 4000 ms each).

**Multikills** are counted the way League counts them (lolrec uses the game's own report, including its longer time limit for a
penta).

**Filters**: your kills, multikills, deaths and assists are shown by default. One toggle, *Others' events*, adds everyone
else's kills and multikills. *Kills* and *Multikills* are one split button; each half switches on its own.

**Settings > Startup**: *Start with Windows* (the same switch as in the tray menu).

**Layout**: the video with its controls on the left and the Events list as a tall column on its right; under both, across the whole width, the filters, the timeline and the clip panel. In a tall window (for example on a screen turned upright) a column beside the video would leave it a narrow strip with black bars above and below, so there the Events list moves under the timeline by itself: the video then uses the whole width, exactly as tall as its picture, and the list takes all the height that is left. lolrec picks whichever way shows the video bigger (beside wins when it is close, since it shows more events). Everything always fits the window with no page scrolling; the video takes whatever room is left. Lists that scroll (Events, History, Clips) use a thin dark scrollbar that matches the page.

**It behaves like an app**: no browser right-click menu, no pop-up over selected text, and no browser shortcuts (print, save, find, back
and so on). You can still select and copy text (Ctrl+C), paste, zoom (Ctrl and +, -, 0 or the mouse wheel) and reload (F5).

**Player**: there are no browser controls on the video. Click the video (or press Space) to play/pause, use the Play (▶/❚❚), Mute (speaker) and
volume controls directly under the video (`M` mutes, `F` is fullscreen). The volume only affects this viewer, never exported clips. The speaker button shows the current sound: waves = sound on, an X = muted or volume 0; click it (or press `M`) to switch. Unmuting after turning the volume down to 0 brings back the volume you had before. Hover the volume slider (it lights up) and use the mouse wheel to change the volume in 5% steps.

**Events list** (to the right of the video, or under the timeline in a tall window) works like YouTube's captions: the event the video has reached is highlighted and the list
scrolls to keep it centered (before the first event it stays at the top, after the last one at the end). It stops scrolling while your mouse is over the list, and if you scroll it by hand a *Follow video*
button floats at the top or bottom edge of the list (whichever side the video is on); it also resumes by itself after a few seconds. The highlighted row always shows its **Clip** button, and
pressing `C` clips the highlighted event without touching the mouse. Clicking an event highlights it right away while the
3-second lead-in plays. Every event reads the same way: the champion who did it, an arrow, then who/what it was done to (one
icon, or several for a multikill). Your own events read "You killed Ahri", "Zed killed you" and "Kai'Sa: Triple Kill". When the column is too narrow for a row, its text is cut off with "..."; point at the row to read all of it. A thin light fade at the top or bottom edge of the list means there are more events that way.

**Keys**: `N` / `P` next / previous marker (`P` before the first marker goes to the start, `N` after the last goes to the end),
`,` and `.` step one frame, `I` / `O` set clip start / end, `C` clips the highlighted event, arrows skip 5 s, Space
plays/pauses, `M` mutes, `F` is fullscreen. You don't have to remember them: the keyboard button at the right end of the
player controls (or the `?` key, which also closes the list) shows them all, with what the mouse does on the timeline.

**Resizing**: drag the thin bar between the left column (History / Clips) and the main area to make the column wider or narrower
(double-click resets it). It can't get narrower than the width where its widest row still fits completely, so nothing is cut off and there is no sideways scrollbar. Drag the small handle between the video and *Events* to make the list wider or narrower (double-click resets it; when the list is under the timeline there is no handle, it simply fills the rest). It starts
wide enough for a typical row, and even at its narrowest each row shows its time, icons, the start of its text and a whole *Clip*
button; the video always takes the remaining width, so the window never gets a scrollbar. Both widths are remembered, also after
lolrec or the PC restarts.

**Clips**: press **Clip** on any event (or press `I`/`O` while watching) to set a range. Drag its gold edges on the timeline
or type exact times. Choose a quality - *Balanced* (about the size of that stretch of the recording, often less), *Best* (at most about a quarter
bigger than it; a clip cannot look better than the recording), or *Fit under N MB* (a limit, e.g. for Discord: you get the
*Best* clip if that is small enough, else it is squeezed to fit) - and press **Create clip**. When it is done the clip panel closes by itself and a message offers *Show in folder* and
*Copy file*; press **Clip** again to make another one. *Close* just closes the panel without making anything. Clips are re-encoded, so they start and end on the exact frames you chose. They go to the
clips folder, show up in the **Clips** tab, and have *Show in folder*, *Copy file* (puts the file on the Windows clipboard so
you can paste it into Discord with Ctrl+V - untested on a real Windows machine so far) and *Delete* (open the clip, or hover it in
the list: the copy and bin icons).
A clip you open shares the viewer's volume and mute, and the game video pauses behind it.
Open a clip and press **Rename** to give it (and its file) a new name. To put a clip into a web app like WhatsApp Web or Discord in the browser, use *Copy file* and press Ctrl+V in the chat, or *Show in folder* and drag the file from Explorer.

## Storage and clean-up

Settings > Storage: choose the **games folder** (any drive, e.g. `D:/LoL`) and the **clips folder** (*Browse...* opens Windows' folder
window; you can also type the path), and **one** automatic clean-up rule. Left empty, the clips folder is `clips` inside the
games folder and moves with it. By each folder is how much room is left on its drive (it turns orange, then red, when the drive
is getting full; the clips folder shows it only when it is on another drive).

**Changing a folder moves your games (or clips) there** when you press Save - only lolrec's own videos, never other files in
the folder. Before you save, the settings say what will move and whether it fits. On the same drive it is instant; to another
drive the videos are copied first, and lolrec switches to the new folder and deletes the originals only once every one of
them is there, so nothing can get lost: if something fails (or lolrec is closed meanwhile) the move is undone and everything
stays in the old folder. It never runs during a game: it waits until the game is saved, and takes that game along too. The
progress shows in the settings and at the bottom left; a message says when it is done.

- *Keep everything* - nothing is deleted unless you delete it.
- *Keep the latest N games* - after each recorded game, anything older than the newest N games is deleted.
- *Use at most N GB* - after each recorded game, the oldest games are deleted until the total is under N GB. If N is more than
  the drive can hold (the games plus its free space, minus 3 GB for the game being recorded), Settings warns you and
  says how much fits: the drive would fill up before any old game is deleted.

Only one rule can be active, so there is never any doubt about which limit applies. Each rule keeps its own number, so switching from
one to the other and back finds the number you had typed, not a default. The settings show how much is used right
now against the rule you picked, and the bottom-left of the window shows the same. The newest game is never deleted, and
clips are never touched by clean-up (nor do they count towards the GB limit). The **Save** button is only active when
something changed, and the dialog stays open after saving; click outside it (or Close) to leave.

**Deleting by hand** (a game or a clip) moves the video to the **Recycle Bin**; restore it there and it is back in lolrec with
its events. Disk space is only freed when you empty the bin. **Automatic clean-up** deletes for good, because it is there to
free space. Deleting a game never deletes clips you made from it.

## Files

lolrec's own files are in `%LOCALAPPDATA%\lolrec` (paste that into Explorer's address bar; the usual place for a program's
settings on Windows). Your games are where you chose in Settings > Storage (first start: `Videos\lolrec`).
**The games and clips folders hold only videos** (`<date>_<champion>.mp4`, and your clips under their names). What lolrec knows
about them is in `library/` in lolrec's data folder: `games/<date>_<champion>.json` (roster, every raw game event, the derived
markers) and `clips/` (each clip's details and thumbnail). You can rename a video in Explorer and lolrec still recognises it.
A video you move out of the folder simply disappears from lolrec until it is back.
`config.json` (in the data folder) holds the settings that differ from the usual ones; most are in the viewer's Settings, the rest
(video quality, sync adjustment, polling) are documented in `lolrec/config.py`.
`logs/lolrec.log` (in the data folder) is lolrec's log; the tray menu's *Open log* opens it. It says, with date and time, what lolrec was
waiting for, what the recorder, ffmpeg and the game's API did, every error and crash, and what PC it runs on. When it gets big, the
previous one is kept as `lolrec.old.log`. `cache/` (also there) holds champion icons and small files lolrec keeps for itself (safe to delete
while lolrec is not running).

**If something goes wrong:** lolrec restarts itself if it crashes (and shows a message if it keeps crashing). The log says
what happened. To start completely fresh: *Quit lolrec* in the tray menu, then **Start lolrec.bat**.

**Which version you have**: the tray menu, or the bottom-left corner of Settings, e.g. *v0.31* (the number goes up with every change; a
`+` after it means a copy run from changed files). Say it when you report a problem; the log names it too.

**Sending a problem to whoever helps you:** right-click the tray icon > *Save logs for support*. It makes one zip file (in the
`reports` folder of the data folder) and shows it, so you can send it as it is. It holds the logs, a description of your PC (Windows,
graphics card, screens, folders, changed settings) and a list of your recent games - no videos and no player names, and your
Windows user name is replaced by `~`. Send it soon after the problem: old lines are eventually dropped.

## Adding features later

Everything on the timeline comes from **analyzers** in `lolrec/analyzers.py`. An analyzer is a function that reads the
recorded game (`game["events"]`, `game["players"]`, `game["me"]`) and returns markers, e.g.:

```python
@analyzer
def first_blood(game, cfg):
    return [{"id": f"fb-{e['EventID']}", "t": e["EventTime"], "type": "first_blood", "label": "First Blood"}
            for e in game["events"] if e.get("EventName") == "FirstBlood"]
```

Raise `ANALYSIS_VERSION` in the same file and lolrec applies it to every game you already recorded the next time it starts.
The viewer creates a filter toggle for any new marker `type` automatically (add a colour in `TYPE_META` in `web/app.js` if
you care). The raw event log is kept for every game.

## Notes and limits

- Events come from League's Live Client API: kills, deaths, assists, objectives, roster and final scores. Augments are not in that feed.
- A replay is recognised by what League starts the game with (the replay file); lolrec asks Windows for that, it does not
  look inside the game. Games that never start are discarded.
- If markers are consistently early/late in the video, nudge `sync_adjust_seconds` in `config.json`.
- While a game is being recorded, its video is in `games/.recording` (picture and sound separately, so one failing never loses the
  other); they are joined into `<date>_<champion>.mp4` without re-encoding while the game is on, so the video is ready as soon as you leave the end screen (if that did not work, they are joined afterwards: about 5 s per GB on a hard disk). If lolrec or
  the PC dies mid-game, the next start moves the unfinished recording to `games/unfinished` (`video.mkv` plays in VLC; the sound is separate, in `audio.mka`). If
  the two cannot be joined, the raw files are kept in `games/unfinished` too. If the picture stops during a game, lolrec starts it
  again; the video stands still for that moment.
- Recording the League window needs a graphics driver and Windows 10 (1903 or newer) that support Windows' own window capture -
  every normal PC does. A minimised game window cannot be filmed (Windows draws nothing for it).
- The viewer only answers requests addressed to localhost and requires a special header for anything that changes data, so a
  web page you happen to visit cannot delete your games.
- Not endorsed by Riot Games. This only reads the game's official local Live Client API; it reads no memory and gives no in-game advantage.

## Developing (with Claude Code)
Code changes need no restarting by hand: the running lolrec restarts itself a few seconds after its Python files change (once
no game is being recorded), and `web/` files are served fresh, so press F5 in the viewer to see them. For working on just one
part there are still `py viewer.py` (the viewer alone, on the port in config.json - quit lolrec first; it uses the same data folder) and
`py recorder.py --no-video` (the recorder alone, in a console, without video).

`py build.py` (what *Build lolrec.bat* runs) builds the portable `lolrec.exe` (it installs PyInstaller from `requirements-build.txt` the first time; options:
`--ffmpeg PATH` to put a different ffmpeg inside; by default the slim one of `tools/ffmpeg-build` when it was built). The `package` test suite builds it and runs it alone in an empty folder.

The folder includes `CLAUDE.md` (project notes for Claude Code) and `tests/` (automated checks that drive the viewer in a headless
browser and take screenshots). To run them: `py -m pip install -r requirements.txt -r requirements-dev.txt`, once
`py -m playwright install chromium`, then `py tests/run_all.py` (use `py`, like Start lolrec.bat, so the tests use the same Python as
lolrec). That runs every check in about 45 seconds, using up to a third of the PC on top of what it is already doing; the two heaviest (every button measured in real Edge, and building the exe) are skipped when nothing they depend on has changed since they last passed (`--fresh` runs them anyway); `--changed` runs only the suites your changes can have affected, for a quick look while working. Test data lives in `tests/.work`, never in your real library; the tests don't open Explorer or your browser, touch your clipboard, show notifications, or change your Start menu or Windows start-up list, and the recorder never films your screen in them - except two suites that open small windows of their own for a few seconds (some are filmed to test the recorder for real; the others are lolrec's app window and Windows' folder window).
