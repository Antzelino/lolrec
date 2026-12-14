"""Configuration: defaults + config.json in lolrec's data folder (created on first run).

config.json holds only what differs from the defaults (plus where the games go), so that a better default in a later
version reaches everybody who did not choose something else."""
from __future__ import annotations

import copy
import json
import os
import sys
import threading
from pathlib import Path

from .util import read_text, write_text_atomic

FROZEN =bool(getattr(sys, "frozen", False))   # the packaged lolrec.exe (see build.py), not "py app.pyw"
# The program's own folder: next to lolrec.exe when packaged, the project folder in a checkout.
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
# Read-only files that ship inside the package (web/, ffmpeg.exe); in a normal checkout they are in ROOT.
BUNDLE = Path(getattr(sys, "_MEIPASS", ROOT))


def _data_dir() -> Path:
    """Where lolrec keeps what it creates while it runs: config.json, cache/ (champion icons, locks, the app window's
    profile) and logs/. The standard place on Windows for that: the lolrec folder in %LOCALAPPDATA% (Local, not Roaming: it holds paths
    and caches that belong to this PC). The environment variable LOLREC_DATA picks another folder (the tests use it)."""
    custom = os.environ.get("LOLREC_DATA")
    if custom:
        return Path(custom)
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "lolrec"


DATA = _data_dir()
CONFIG_PATH = DATA / "config.json"

CONFIG_VERSION = 6   # bump when a default changes in a way that existing config files must pick up

DEFAULTS = {
    # Where recordings + game data are stored (relative paths are relative to lolrec's data folder).
    "library_dir": str(Path.home() / "Videos" / "lolrec"),
    # Where finished clips go. Empty = a "clips" folder inside library_dir.
    "clips_dir": "",
    # Automatic clean-up after every recorded game. 0 = no limit. Oldest games go first, never the newest.
    # The viewer's Settings lets you pick one of the two; if you set both here, whichever is hit first wins.
    "max_games": 0,
    "max_total_gb": 0,
    # The numbers last typed for each rule, kept while the other rule (or none) is chosen, so that switching back finds
    # them again (0 = never set: Settings offers 50 games / 100 GB). They delete nothing themselves.
    "last_max_games": 0,
    "last_max_total_gb": 0,
    # League's local Live Client Data API.
    "live_client_url": "https://127.0.0.1:2999",
    # The built-in recorder films League's window (always at the loading screen, every game mode).
    "video_fps": 30,               # 60 is smoother, but about 40% bigger
    "video_height": 0,             # 0 = the game window's own size; a number = scale a taller window down to it
    "video_quality": 30,           # lower = better picture and bigger files (about 2 GB per hour at 30, 1080p)
    "video_bitrate_mbps": 10,      # the most a busy moment may use at 1080p (a bigger picture gets more, by its size)
    "record_audio": True,          # also record the game's own sound (not music, voice chat or other programs)
    # Start lolrec in the background when you sign in to Windows (the Windows start-up list is kept in sync with this).
    "start_with_windows": True,
    "poll_interval": 1.0,
    # Give up if a game process is running but the game never starts (seconds).
    "loading_timeout_seconds": 900,
    # Keep recording this long after the game reports it ended (victory/defeat screen).
    "post_game_max_seconds": 180,   # after the game ends, keep recording until you leave the end screen (but never longer than this)
    # Stop if the game API has been unreachable this long (game closed/crashed).
    "lost_grace_seconds": 20,
    # Extra names that count as "you" (normally detected automatically).
    "my_names": [],
    # Nudge video/event sync (seconds). Positive = markers land later in the video.
    "sync_adjust_seconds": 0.0,
    # When you click a marker, start playback this many seconds before it.
    "seek_lead_seconds": 3,
    # Where champion icons come from (Riot's public Data Dragon). They are downloaded once and cached
    # in the "cache" folder in lolrec's data folder; the viewer shows initials if they cannot be fetched.
    "ddragon_url": "https://ddragon.leagueoflegends.com",
    # Turret, minion and monster pictures (the game's own, which Data Dragon does not have) come from Community Dragon,
    # a fan-run copy of the game's files; cached the same way, a small drawn symbol is shown if they cannot be fetched.
    "cdragon_url": "https://raw.communitydragon.org/latest",
    # Default clip padding around a marker (seconds before / after).
    "clip_before_seconds": 4,
    "clip_after_seconds": 4,
    "viewer": {"host": "127.0.0.1", "port": 8765, "open_browser": True},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _read_raw() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    try:
        return json.loads(read_text(CONFIG_PATH))
    except json.JSONDecodeError as e:
        raise SystemExit(f"config.json is not valid JSON: {e}\n(Tip: use / instead of \\ in paths.)")


def resolve(p: str) -> Path:
    """A folder from config.json or Settings as a full path (relative = in the data folder)."""
    path = Path(os.path.expanduser(p))
    return path if path.is_absolute() else DATA / path


_resolve = resolve


def _same_path(a: str, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(_resolve(a))) == os.path.normcase(os.path.abspath(b))


def _only_changes(raw: dict) -> dict:
    """`raw` without the settings that say what the default says anyway. The games folder always stays: it must not
    move because a default did."""
    def differs(settings, defaults):
        out = {}
        for k, v in settings.items():
            if isinstance(v, dict) and isinstance(defaults.get(k), dict):
                v = differs(v, defaults[k])
                if v:
                    out[k] = v
            elif k == "library_dir" or k not in defaults or v != defaults[k]:
                out[k] = v
        return out

    out = differs(raw, DEFAULTS)
    # a clips folder that is just the "clips" folder inside the games folder is the default: it follows the games folder
    if out.get("clips_dir") and _same_path(out["clips_dir"], _resolve(out.get("library_dir", DEFAULTS["library_dir"])) / "clips"):
        del out["clips_dir"]
    return out


def _write(raw: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(CONFIG_PATH, json.dumps(raw, indent=2, ensure_ascii=False))


def _migrate() -> None:
    """One-time changes to an existing config.json (config.json from v1 spelled out every default)."""
    raw = _read_raw()
    if not raw or raw.get("config_version", 1) >= CONFIG_VERSION:
        return
    if raw.get("seek_lead_seconds") == 5:   # the old default; the new one is 3
        raw["seek_lead_seconds"] = 3
    raw.pop("keep", None)
    # v3: recording always starts on the loading screen and every game mode is recorded - no longer settings
    raw.pop("start_on_loading_screen", None)
    raw.pop("record_modes", None)
    # v4: lolrec records by itself - OBS is no longer used, so its settings go
    for k in ("obs", "obs_autostart", "obs_path", "remux_mkv_to_mp4"):
        raw.pop(k, None)
    # v5: much smaller recordings, at 30 pictures a second instead of 60
    if raw.get("video_fps") == 60:   # the old default
        raw["video_fps"] = 30
    # v6: multikills are the game's own; earlier versions wrote every default into the file
    raw.pop("multikill_window", None)
    raw = _only_changes(raw)
    raw["config_version"] = CONFIG_VERSION
    _write(raw)


def load_config() -> dict:
    """Read config.json fresh (cheap), so both programs notice changes made in the viewer's settings."""
    if not CONFIG_PATH.exists():
        _write({"library_dir": DEFAULTS["library_dir"], "config_version": CONFIG_VERSION})
    _migrate()
    cfg = _merge(DEFAULTS, _read_raw())
    lib = _resolve(cfg["library_dir"])
    cfg["library_dir"] = str(lib)
    cfg["clips_follow"] = not cfg.get("clips_dir")      # no folder of their own: inside the games folder
    cfg["clips_dir"] = str(lib / "clips") if cfg["clips_follow"] else str(_resolve(cfg["clips_dir"]))
    return cfg


_updating = threading.Lock()


def update_config(updates: dict) -> dict:
    """Merge `updates` into config.json (keeping everything else) and return the new full config."""
    with _updating:      # (Settings and a move of the videos finishing at the same moment)
        _write(_only_changes(_merge(_read_raw(), updates)))
    return load_config()
