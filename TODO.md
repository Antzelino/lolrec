# To do

Things agreed on but not done yet.

- **Small icon buttons on game and clip rows** (the buttons that appear when you point at a row). Replace the words
  "Delete" and "Copy file" with a bin and a copy icon, so they cover much less of the row's size, date and time.
  Expect a few rounds on how the icons look (as with the gear, play/pause and sound icons), so do it in its own session.

- **Move the shortcuts help out of the way.** The sentence under the timeline ("Click or drag on the timeline to scrub.
  Mouse wheel zooms, ... F fullscreen.", in `web/index.html`) must not be on screen all the time. Remove it from there
  and offer the same help some other way. Where it goes is not decided yet; one idea is a small "?" button by the player
  controls that opens it.
  - Inspiration for how it could look (a screenshot from a friend): a keyboard icon and the heading "Timeline
    Shortcuts", then two columns with one "key — what it does" line each.
    - *Navigation:* Click / Drag (scrub), Wheel (zoom), Shift + Wheel (pan), N / P (next / previous marker),
      ← / → (skip 5s).
    - *Editing & Playback:* , / . (frame step), C (clip event), I / O (clip start / end), Space (play / pause),
      F (fullscreen).

- **Quieter storage text in Settings.** The line under the Games folder box ("7 games use 16.2 GB here; 5.6 TB free of
  6.0 TB on this drive. If you change the folder, games and clips already saved stay in the old one.", `stLibNote` in
  `web/app.js`) is noise that is almost never read. Say the same things in a better way. Not decided; suggested so far:
  - Leave out "7 games use 16.2 GB": the "Using ..." line under Automatic clean-up already says it.
  - Show the free space as a very short note by the folder box ("5.6 TB free"), possibly with a small bar for how full
    the drive is. Make it stand out only when the drive is getting full.
  - The sentence about saved games staying in the old folder goes away entirely, with the next item.

- **Changing the games or clips folder moves what is already there.** Today saved games and clips stay in the old folder;
  instead they should all move to the new one.
  - Only lolrec's own game videos and clips are moved, never other files that happen to be in the folder.
  - Moving to another drive can take a while: show progress, and don't do it during a game.
  - Nothing may get lost: check there is enough room first, and if a move fails or is interrupted, every video must still
    be in one of the two folders.

- **Version numbers**, so that when someone reports a bug, it is clear which version they have: already fixed in a later
  one, or still to be found and fixed.
  - A new version for every commit, with nothing to do by hand.
  - Below 1.0 while it is still early (e.g. `0.<number of commits>`: simple, always goes up, and points back to one commit).
    Keep it that simple.
  - Shown quietly in Settings, as a small line of text in a corner.
  - The built `lolrec.exe` must carry its own version (it is run by people without git), and the log should name it too,
    so a log sent with a bug report says which version it came from.
