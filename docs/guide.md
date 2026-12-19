# lolrec guide

Everything lolrec does, in detail. For a quick start, see the [README](../README.md).

- [Recording](#recording)
- [The tray icon and the window](#the-tray-icon-and-the-window)
- [The viewer](#the-viewer)
- [Clips](#clips)
- [Storage and clean-up](#storage-and-clean-up)
- [Files lolrec keeps](#files-lolrec-keeps)
- [Updating](#updating)
- [The portable lolrec.exe](#the-portable-lolrecexe)
- [Problems](#problems)
- [Limits](#limits)

## Recording

lolrec records every game (every mode) by itself. It starts as soon as the game starts, on the loading screen, so the video
covers the whole game from second 0. After the nexus falls it keeps recording while the end screen is up, and stops about a
second after you click *Continue*, so your desktop and the client are not recorded. If the end screen stays open for
3 minutes, it stops anyway. Replays you watch in the League client are not recorded. When a game is saved it opens in lolrec by itself, ready to watch, and you get a
notification; clicking that brings lolrec up.

**What is in the video:** only the League window, not the rest of your screen. Windows on top of it are not in the video.
It is recorded at the size you play at (a 1440p game in 1440p), 30 frames per second, by your graphics card (NVIDIA, AMD or
Intel; the processor does it if there is none). A minimised game window cannot be filmed.

**What is in the sound:** only the game's own sound. Your music, Discord and voice chat are not recorded, and it doesn't matter
which speakers or headset you use.

**Size:** about 2 GB per hour at 1080p and 3 GB at 1440p, a bit less when little happens. These figures are for NVIDIA cards;
other cards make somewhat bigger files. The picture quality can be changed in `config.json` (see
[developing.md](developing.md#recording-quality)).

**What it costs the game:** Windows itself takes a little as soon as anything films a window. With a frame-rate limit set in
League and some headroom on the graphics card, no frames are lost. With the card at 100%, expect 1-7% fewer frames
(measured on an RTX 3070 with a 144 Hz screen).

## The tray icon and the window

lolrec runs in the background from the moment you sign in to Windows. While it waits for a game it uses next to no processor.

**The tray icon** is in the taskbar corner: a dark tile with a gold ring. On Windows 10, new icons start hidden behind the
**^** arrow; drag it onto the taskbar to always see it. The dot in the middle turns **red while a game is being recorded**.
Point at it to see what lolrec is doing.

- **Click** it to open lolrec's window, or bring it to the front.
- **Right-click** it for the menu: *Open lolrec*, what it is doing, *Start with Windows*, *Open log*, *Save logs for support*,
  the version and *Quit lolrec*. Quitting during a game asks first, and saves the game as far as it got.

**When the games drive is getting full** (under 20 GB free, about 10 hours of games), a notification says so, and again under
3 GB. This only happens between games, never during one.

**lolrec's window** is Microsoft Edge (or Chrome) showing lolrec as an app, with no tabs or address bar. It doesn't touch your
normal browser, its tabs or its sign-ins. The same page also opens at http://127.0.0.1:8765 in any browser on this PC.
Closing the window doesn't stop lolrec. Starting lolrec again (`Start lolrec.bat` or `lolrec.exe`) just opens the window:
only one lolrec ever runs.

The bottom-left corner of the window shows what the recorder is doing ("Recorder on · waiting for a game", or a red dot and
"Recording Kai'Sa · ARAM Mayhem"). If a recording went wrong, it says so there in orange, and a notification tells you right away.

## The viewer

**History** (left) lists your games, newest first: your champion, Win/Lose, your K/D/A and your best multikill, then the mode,
date, length and file size. If you click *Continue* before the game has said who won, lolrec gets that from the League client
a few seconds later, and the "Game saved" notification waits for it (leave the client open). If lolrec could not ask then, it
does so once when it next starts and the client is open. A game your match history does not list, such as Practice Tool,
shows "?". The **Clips** tab lists your clips. The bottom-left shows how much space your games use.

**Events** lists what happened, beside the video: your kills, deaths, assists and multikills. Each row reads the same way: who
did it, an arrow, then who it was done to ("You killed Ahri", "Zed killed you", "Kai'Sa: Triple Kill"). The event the video
has reached is highlighted and the list follows the video. If you scroll it by hand, a *Follow video* button brings it back;
it also comes back by itself after a few seconds. Click an event to watch it, starting 3 seconds before.

**Show** switches the event types on and off. *Others' events* adds everyone else's kills and multikills. Multikills are counted
the way League counts them (lolrec uses the game's own report).

**Timeline**
- Click or drag anywhere on it to move through the game. A dashed line follows the mouse and shows the exact time you will land on.
- The mouse wheel zooms around the pointer; Shift + wheel pans. The strip underneath shows the whole game and the part you are
  zoomed in on (drag it to pan). Zoomed in far enough, you can put the playhead on a single frame.
- Click a marker to watch it, starting 3 seconds before.

**Player:** click the video or press Space to play and pause. Under the video are Play, Mute and the volume (point at the slider
and use the mouse wheel for 5% steps). The volume only affects the viewer, never your clips.

**Keys**

| Key | Does |
| --- | --- |
| Space | Play / pause |
| `N` / `P` | Next / previous event |
| `,` / `.` | One frame back / forward |
| ← / → | 5 seconds back / forward |
| `I` / `O` | Set clip start / end |
| `C` | Clip the highlighted event |
| `M` | Mute |
| `F` | Fullscreen |
| `?` | Show all keys |

**Layout:** drag the bar beside the History list, or the handle between the video and Events, to change their widths
(double-click resets them; lolrec remembers them). In a tall, narrow window (for example on a screen turned upright), Events
moves under the timeline by itself, so the video can use the whole width.

**Settings > Viewer** sets how far before an event playback starts (default 3000 ms), and how much a clip includes before and
after an event (default 4000 ms each).

The champion pictures come from Riot's Data Dragon; turret, minion and monster pictures come from Community Dragon (a fan-run
copy of the game's files). lolrec downloads each once and keeps it. Offline, a champion shows its initials instead.

## Clips

1. Press **Clip** on an event (it shows on the highlighted row and when you point at a row), or press `I` and `O` while watching.
2. Drag the gold edges on the timeline, or type exact times. Preview it if you like.
3. Pick a quality and press **Create clip**.
   - *Balanced*: about the size of that stretch of the recording, often less.
   - *Best*: at most about a quarter bigger. A clip can't look better than the recording.
   - *Fit under N MB*: a limit, for example for Discord. You get the *Best* clip if it is small enough, otherwise it is squeezed to fit.

Clips start and end on exactly the frames you chose. You can make one while you play: the game gets the processor first, the
clip whatever it leaves. Clips appear in the **Clips** tab, where you can play, rename and delete
them. **Copy file** puts the clip on the clipboard (the button shows it worked): press Ctrl+V in Discord, WhatsApp Web and so on. **Show in folder** opens it
in Explorer. You can also **drag a clip** from the list straight into a chat, an email or a folder, as you would drag
the file itself.

## Storage and clean-up

**Settings > Storage** sets the **games folder** and the **clips folder** (any drive). Left empty, the clips folder is `clips`
inside the games folder. Next to each folder is how much room its drive has left.

**Changing a folder moves your videos there** when you press Save (only lolrec's own videos, never other files). The settings
say beforehand what will move and whether it fits. To another drive, the videos are copied first, and the originals are
deleted only once every one is there. If anything fails, or lolrec is closed meanwhile, the move is undone. A move never runs
during a game.

**Automatic clean-up** (pick one):
- *Keep everything*: nothing is deleted unless you delete it.
- *Keep the latest N games*: after each game, older games are deleted.
- *Use at most N GB*: after each game, the oldest games are deleted until the total fits. Settings warns you if N is more than
  the drive can hold.

The newest game is never deleted, and clips are never cleaned up (nor counted toward the limit).

**Deleting by hand** (a game or a clip) moves the video to the **Recycle Bin**. Restore it there and it is back in lolrec with
its events. Automatic clean-up deletes for good, since it is there to free space. Deleting a game never deletes its clips.

## Files lolrec keeps

- **Your games and clips folders** hold only videos (`<date>_<champion>.mp4`, and clips under their names). You can rename a
  video in Explorer and lolrec still finds it. A video you move out of the folder disappears from lolrec until it is back.
- **`%LOCALAPPDATA%\lolrec`** (paste that into Explorer's address bar) holds lolrec's own files:
  - `config.json`: your settings (only what differs from the defaults). You never need to edit it.
  - `library/`: what lolrec knows about each game (players, events, markers) and clip.
  - `logs/lolrec.log`: what lolrec did, with every error. The tray menu's *Open log* opens it.
  - `cache/`: pictures and small files. Safe to delete while lolrec is not running.

## Updating

Unzip the new version over the old folder. You can leave lolrec running: it restarts itself with the new files (never during a
game), and installs any new packages first. Your games and settings are not in the folder, so they are kept.

Versions from before December 2026 kept a folder per game. lolrec converts them by itself on its first start. If your old
version still had `recorder.bat`/`viewer.bat`, close those windows and double-click `Start lolrec.bat` once.

## The portable lolrec.exe

Double-click `Build lolrec.bat` (after `Start lolrec.bat` has run once). It makes `dist\lolrec.exe` and starts it; if lolrec is
running, it asks you to quit it first. The exe is one file of about 19 MB with Python, every package and ffmpeg inside, so it
runs on any Windows 10/11 PC with nothing installed. Put it in any folder and double-click it.

It uses the same settings and games as the other lolrec, and starts with Windows. To update it, quit lolrec, replace the file
and start it. While running it unpacks about 35 MB into your Temp folder and removes that when it ends. Some antivirus programs
distrust single-file programs made this way; if yours blocks it, allow it.

## Problems

- lolrec restarts itself if it crashes, and shows a message if it keeps crashing.
- To start fresh: *Quit lolrec* in the tray menu, then `Start lolrec.bat`.
- **To report a problem:** right-click the tray icon > *Save logs for support*. It makes one zip and shows it. The zip holds the
  logs, a description of your PC (Windows, graphics card, screens, folders, changed settings) and a list of your recent games.
  It has no videos and no player names, and your Windows user name is replaced by `~`. Send it soon: old log lines are
  eventually dropped. Mention your version (tray menu, or the corner of Settings).
- If a recording failed, the viewer says why. If lolrec or the PC died mid-game, the next start moves the unfinished
  recording to `unfinished` in your games folder (`video.mkv` plays in VLC; the sound is separate in `audio.mka`).
- If the markers are always a little early or late in the video, adjust `sync_adjust_seconds` in `config.json`.

## Limits

- Events come from League's Live Client Data API: kills, deaths, assists, objectives, players and final scores. Augments are
  not in it.
- Recording needs Windows 10 version 2004 or newer (for the game-only sound) and a graphics driver that supports Windows'
  window capture, which every normal PC has.
- The viewer only answers this PC, and only lolrec's own page can change anything, so a website you visit cannot delete your games.
