# lolrec

**Records every League of Legends game by itself, and lets you jump straight to your kills, deaths and multikills and turn them into clips.**

A small Windows app that runs in the background. You don't need OBS or any other program, and there's nothing to set up.

![The viewer: your games on the left, the video with the list of your kills, deaths, assists and multikills beside it, and the timeline below](docs/screenshots/main.jpg)

## Features

- **Records automatically.** Every game, from the loading screen to the end screen. A notification tells you when it's saved.
- **Only the game.** It films the League window only (not your desktop or other windows) with only the game's own sound
  (no music, Discord or voice chat).
- **Light on your PC.** Your graphics card does the recording (NVIDIA, AMD or Intel), at the size you play at.
  An hour of 1080p is about 2 GB.
- **A timeline of the game.** Your kills, deaths, assists and multikills are marked on a zoomable timeline and in a list
  beside the video. Click one to watch that moment.
- **Clips in a few clicks.** Press *Clip* on any event, adjust the start and end to the exact frame, and save. There's also
  a "fit under N MB" option for Discord. Drag a clip straight into a chat, or use *Copy file* and paste it.
- **Keeps your disk in check.** Keep everything, the latest N games, or at most N GB. Your clips are never cleaned up.

![Making a clip of a triple kill](docs/screenshots/clip.jpg)

<sub>Player names and chat are blurred in these pictures.</sub>

## Install

You need **Windows 10 (version 2004 or newer) or Windows 11**.

1. Install **Python 3.10 or newer** from [python.org](https://www.python.org/downloads/). On the installer's first screen,
   tick **"Add python.exe to PATH"**.
2. Download lolrec: the green **Code** button above, then **Download ZIP**. Unzip it anywhere.
3. Double-click **`Start lolrec.bat`**. The first time, it installs what it needs (a minute or two), then opens lolrec's window.

That's it. From now on lolrec starts with Windows, and every game you play is recorded. To try it, play a minute of
*Practice Tool* and quit: a "Game saved" notification should pop up.

**To update**, unzip the new version over the old folder. Your games and settings are kept (they're stored elsewhere).

**Prefer a single file?** Double-click `Build lolrec.bat` to make a portable `lolrec.exe` (about 19 MB, with Python and
everything else inside). It runs on any Windows 10/11 PC with nothing installed.

## Using it

Just play. lolrec sits in the taskbar corner as a dark tile with a gold ring. On Windows 10 it may be hidden behind the
**^** arrow at first. The dot in the middle turns red while a game is being recorded.

- **Click the icon** (or the "Game saved" notification) to open your games.
- **Right-click it** for *Start with Windows*, the log, *Save logs for support* and *Quit*.
- Closing the window doesn't stop recording.

In the viewer, click an event or a marker to jump a few seconds before it. Press **Clip** on an event (or `C`) to make a clip.
Press the keyboard button under the video (or `?`) to see every shortcut. **Settings** (bottom left) holds where your
games and clips are saved, the clean-up rule and a few viewer options.

The full guide, covering every setting, the timeline, clips, storage and the files lolrec keeps, is in
**[docs/guide.md](docs/guide.md)**.

## FAQ

**Does it slow my game down?**
Barely. Windows takes a small share as soon as anything films a window. With a frame-rate limit set in League and some
headroom on your graphics card, you lose no frames. With the card at 100%, expect a few percent.

**Is this allowed? Can it get me banned?**
lolrec doesn't touch the game. It films the window like any screen recorder and reads League's official local
[Live Client Data API](https://developer.riotgames.com/docs/lol#game-client-api) for the events. (If you click *Continue* so fast that the game never says who won, it asks your League client, on your
PC, for that result.) It never reads the
game's memory and gives no advantage in game.

**Where are my videos?**
In `Videos\lolrec` unless you choose another folder in Settings > Storage. Changing the folder moves your videos there.
Deleting a game in lolrec moves its video to the Recycle Bin.

**Does it upload anything?**
No. Everything stays on your PC. Apart from the packages it installs the first time, lolrec only downloads champion and
monster pictures for the viewer.

**Something went wrong.**
Right-click the tray icon > *Save logs for support*. It makes one zip with the logs and a description of your PC (no videos,
no player names) that you can send along with your report.

## For developers

lolrec is Python (Flask, psutil, requests) with a plain HTML/JS viewer, and ffmpeg for recording and clips. See
**[docs/developing.md](docs/developing.md)** for how it's put together, how to add timeline markers, the tests, and building the exe.

---

<sub>lolrec isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in
producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks
of Riot Games, Inc.</sub>
