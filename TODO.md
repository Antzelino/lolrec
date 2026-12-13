# To do

Things agreed on but not done yet.

- **An installer, then updates.** A minimal installer around `lolrec.exe` (per user, no admin rights): Start-menu entry,
  start with Windows, an uninstaller. It must never touch the games folder or `%LOCALAPPDATA%\lolrec`. After that, a check
  for updates when lolrec starts (against a releases page). See `PLAN-native-app.md`, item 1.

- **Voice chat in the recording.** Today the recording has only League's own sound. Riot's voice chat is played by another
  program; a second "process loopback" of that program could be mixed in, as an option. See `PLAN-native-app.md`, item 2.

- **A real file drag out of the clip list.** Drag a clip straight into a web chat (WhatsApp Web, Discord in the browser).
  A web page can only drag a download to a folder; this needs a native window around the viewer (e.g. a small WebView2
  host) that can start a real Windows file drag. Until then: *Copy file* + Ctrl+V. See `PLAN-native-app.md`, item 3.

- **An in-game bookmark key.** Press a key while playing to drop a marker on the timeline, for moments that are not kills
  (a funny fight, a misplay). It must work while League has the keyboard (a global hotkey, nothing injected into the game)
  and show up as its own marker type.

- **New champions, modes and monsters show up properly.** What already works: champion icons come from Riot's Data
  Dragon (`lolrec/icons.py`), and a champion name lolrec does not know makes it fetch Riot's champion list again, so a
  new champion's icon usually appears without a lolrec update. Without an icon the viewer shows the initials. What is missing:
  - *Patch-day delay.* Data Dragon is often updated hours after the patch is live. A failed icon is retried only every
    10 minutes, and the page keeps showing initials until it is reloaded (`noArt` in `app.js`). Make it retry later by
    itself (e.g. when the window gets focus again), and don't let the browser remember the missing icon.
  - *Other client languages.* The Live Client API's `championName` is in the player's language, but the lookup uses
    the English list, so on a non-English client every icon could fall back to initials. Store the language-independent
    id as well (`rawChampionName`, e.g. `game_character_displayname_MonkeyKing`) and look the icon up by that.
    Check this on a non-English client before sharing lolrec.
  - *New game modes and map objects* (`lolrec/names.py`: `GAME_MODES`, `MONSTERS`) are written into lolrec by hand.
    A new mode shows its internal code (e.g. "KIWI"), and a new monster shows a guessed name until someone adds a line and
    ships a new version, so this depends on the update check (first item). Log unknown codes/names once, so they are easy
    to spot. Fetching Riot's own lists would also work, but those lag behind (see the comment there).
  - *Updated art.* A cached icon is kept forever. Re-download icons when Riot's version changes, so reworked
    champions get their new picture.
  - *A test.* No test covers this. Add one where the fake Data Dragon learns a champion only after the game was saved,
    and the icon then appears in the viewer.

- **Events beside the video.** Move the Events list from under the timeline to the right of the video, as a tall
  column, so it reads like live captions of what the video is showing. Layout: a top part with the video on the left
  (the Play/Mute row under it) and Events on the right; below it, across the whole width, the Show filters, the timeline
  and the clip panel. This uses the empty right half of today's Events rows.
  - *Width (owner's choice, Dec 2026):* one width for the whole app, set by dragging the existing resize handle (now
    vertical, between video and Events) and remembered like the left column's (the viewer's saved preferences, kept in
    the window's profile in the data folder), so it is the same after lolrec or the PC restarts. It is not worked out per
    game or from the events. Only before the user has ever dragged it, it starts at a width that fits a typical row: colored square, time, icons, arrow, text, and the clip button that shows on
    hover. The minimum is short, but wide enough for square + time + icons + the start of the text + the whole clip
    button on hover, so even a narrow column shows enough to tell the events apart and the clip button can always be
    clicked (and the handle is never hard to grab back).
    A row that does not fit cuts its text off with "..." and shows the full text as a tooltip; the clip button stays
    visible on hover.
  - The gold multikill number at the right end of a row (`.tier` in `app.js`) goes away in this list, since the row text
    already says "Penta Kill". It stays on the timeline markers.
  - Rules that change: "Events minimum = exactly 3 rows" becomes "the video takes what is left of the width"; the window
    must still never show a scrollbar. Update the README screenshots afterwards.
