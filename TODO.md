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

- **README screenshots for the new layout.** Events now sits beside the video (under the timeline in tall windows); retake
  `docs/screenshots/main.jpg` and `clip.jpg` from real games (every summoner name and the chat blurred).
