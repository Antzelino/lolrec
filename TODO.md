# To do

Things agreed on but not done yet.

- **Small icon buttons on game and clip rows** (the buttons that appear when you point at a row). Replace the words
  "Delete" and "Copy file" with a bin and a copy icon, so they cover much less of the row's size, date and time.
  Expect a few rounds on how the icons look (as with the gear, play/pause and sound icons), so do it in its own session.

- **Version numbers**, so that when someone reports a bug, it is clear which version they have: already fixed in a later
  one, or still to be found and fixed.
  - A new version for every commit, with nothing to do by hand.
  - Below 1.0 while it is still early (e.g. `0.<number of commits>`: simple, always goes up, and points back to one commit).
    Keep it that simple.
  - Shown quietly in Settings, as a small line of text in a corner.
  - The built `lolrec.exe` must carry its own version (it is run by people without git), and the log should name it too,
    so a log sent with a bug report says which version it came from.
