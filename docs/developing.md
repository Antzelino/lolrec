# Developing lolrec

lolrec is one background process: a recorder thread, a small Flask server for the viewer, and a tray icon. The viewer is plain
HTML/CSS/JS in `web/` with no build step. Recording and clips use ffmpeg (bundled through `imageio-ffmpeg`, or our own slim build).
`CLAUDE.md` holds the detailed project notes (written for Claude Code, but useful to anyone).

## Running from source

Install Python 3.10+, then double-click `Start lolrec.bat`: it installs `requirements.txt` when it changes and starts the app.
Code changes need no restart by hand: the running lolrec restarts itself a few seconds after its Python files change (once no
game is being recorded), and `web/` is served fresh, so press F5 in the viewer.

To work on one part alone:
- `py viewer.py`: only the viewer, on the port in `config.json` (quit lolrec first; it uses the same data folder).
- `py recorder.py --no-video`: only the recorder, in a console, without video.

lolrec's data folder is `%LOCALAPPDATA%\lolrec` (the env variable `LOLREC_DATA` moves it).

## Where things are

| Path | What |
| --- | --- |
| `app.pyw`, `lolrec/launcher.py` | Start-up: one copy only, package install, supervises and restarts the app |
| `lolrec/app.py` | The app process: recorder + server + tray |
| `lolrec/watcher.py`, `lolrec/session.py` | Notice a game, record it, save it |
| `lolrec/capture.py`, `lolrec/procaudio.py`, `lolrec/soundfix.py`, `lolrec/livejoin.py` | Window capture (ffmpeg), the game's own sound, smoothing over gaps in it, joining picture and sound while the game is on |
| `lolrec/analyzers.py` | Game events -> timeline markers |
| `lolrec/storage.py`, `lolrec/move.py`, `lolrec/clips.py` | Library, clean-up, moving folders, clip export |
| `lolrec/server.py`, `web/` | The viewer |
| `lolrec/config.py` | Defaults for every setting |
| `build.py`, `tools/ffmpeg-build/` | The portable exe, and the slim ffmpeg inside it |
| `tests/` | Automated checks |

## Adding a marker type

Everything on the timeline comes from **analyzers** in `lolrec/analyzers.py`. An analyzer reads the recorded game
(`game["events"]`, `game["players"]`, `game["me"]`) and returns markers:

```python
@analyzer
def first_blood(game, cfg):
    return [{"id": f"fb-{e['EventID']}", "t": e["EventTime"], "type": "first_blood", "label": "First Blood"}
            for e in game["events"] if e.get("EventName") == "FirstBlood"]
```

Raise `ANALYSIS_VERSION` in the same file and lolrec re-analyzes every recorded game on its next start (the raw events are kept
for every game). The viewer adds a filter toggle for any new marker `type` by itself; give it a colour in `TYPE_META` in
`web/app.js`.

Game modes come with internal code names (ARAM Mayhem is `KIWI`, Arena is `CHERRY`); `GAME_MODES` in `lolrec/names.py`
translates them. A mode not on the list shows its code until a line is added there.

## Recording quality

These are not in Settings; add the line to `config.json` (it only lists what differs from the defaults in `lolrec/config.py`):

| Setting | Default | |
| --- | --- | --- |
| `video_fps` | 30 | 60 is smoother and about 40% bigger |
| `video_quality` | 30 | Lower = better picture, bigger files (25 is clearly sharper, about 1.7× bigger) |
| `video_bitrate_mbps` | 10 | The most a busy moment may use at 1080p (more for a bigger picture); raise it with the quality |
| `video_height` | 0 | Records a taller game window smaller (e.g. 1080); never enlarges |
| `record_audio` | true | false = no sound |
| `post_game_max_seconds` | 180 | Longest time to keep recording on the end screen |
| `sync_adjust_seconds` | 0 | Moves the markers if they are always early or late |

## Tests

Once: `py -m pip install -r requirements.txt -r requirements-dev.txt`, then `py -m playwright install chromium`.

```
py tests/run_all.py             # everything, about 45 s
py tests/run_all.py --changed   # only what your changes can have broken
py tests/run_all.py ui layout   # some suites (see --list)
py tests/run_all.py --fresh     # also the two heavy suites when nothing they depend on changed
```

Use `py` (the Python `Start lolrec.bat` uses). The tests drive the viewer in a headless browser and work on throw-away copies in
`tests/.work`, never your real games or settings. They don't open Explorer or your browser, touch your clipboard, show
notifications, change Windows start-up, or film your screen, except two suites that open small windows of their own for a few
seconds (to test the recorder for real, and lolrec's window).

## Building the exe

`py build.py` (what `Build lolrec.bat` runs) builds `dist/lolrec.exe` with PyInstaller (installed from `requirements-build.txt`
the first time). It puts our slim ffmpeg inside when `tools/ffmpeg-build` has built it (19 MB exe), otherwise the standard one
(53 MB); `--ffmpeg PATH` picks another. The `package` test suite builds the exe and runs it alone in an empty folder.

## Security

The viewer listens on 127.0.0.1 only, answers only requests addressed to localhost, and anything that changes data needs a
special header and a matching origin, so a website cannot delete your games.
