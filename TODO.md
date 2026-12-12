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
