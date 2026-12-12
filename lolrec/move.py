"""Moving the games and clips to another folder, when you choose a new one in Settings > Storage.

Only lolrec's own videos are moved (the games and clips it has records of), never other files in the folder. The rules:
- Nothing may get lost. On the same drive a video is renamed into the new folder (instant). To another drive, every video
  is first copied (as "<name>.mp4.lolrec-move", renamed when complete); only when all of them are there does lolrec switch
  to the new folder and delete the originals. If something fails before that, the copies are removed again and nothing
  has changed. If lolrec is closed in the middle, the next start undoes it (or, after the switch, finishes deleting the
  originals) - see recover(). The plan is kept in <data>/cache/moving.json while it runs.
- There must be room: the videos plus RESERVE (the next game) must fit on the new drive, checked before anything starts.
- Never during a game: the move waits while a game is recorded or a clip is made, and looks again for videos afterwards
  (the game just recorded is in the old folder). The games folder is switched only while nothing is being recorded; a
  game that starts after that is saved to the new folder (session.py looks at the folder again when it saves).
"""
from __future__ import annotations

import os
import shutil
import threading
import time
import traceback
from pathlib import Path

from . import status
from .config import DATA, load_config, resolve, update_config
from .storage import CLIPS_DB, GAMES_DB, MOVING, _cache, game_record_path, iter_games, same_folder, save_game
from .util import log, read_json, write_json_atomic

RESERVE = 1_000_000_000          # room left over on the new drive afterwards (about one game)
PART = ".lolrec-move"            # a copy that is not complete yet
JOURNAL = DATA / "cache" / "moving.json"
CHUNK = 4 * 1024 * 1024

_state: dict = {"state": "idle"}     # idle | waiting | moving | done | error
_lock = threading.Lock()


class MoveError(Exception):
    pass


def status_now() -> dict:
    with _lock:
        return dict(_state)


def _set(**kw) -> None:
    with _lock:
        _state.update(kw)


def busy() -> bool:
    return MOVING.is_set()


# ------------------------------------------------------------------ what there is to move

def targets(cfg, library_dir=None, clips_dir=None):
    """(games folder, clips folder) as they would be with these Settings values (None = as now; clips "" = the "clips"
    folder inside the games folder)."""
    lib = resolve(library_dir) if library_dir else Path(cfg["library_dir"])
    if clips_dir is None:
        clips = lib / "clips" if cfg["clips_follow"] else Path(cfg["clips_dir"])
    else:
        clips = resolve(clips_dir) if clips_dir else lib / "clips"
    return lib, clips


def _game_items(cfg, new_lib: Path) -> list:
    old = Path(cfg["library_dir"])
    if same_folder(old, new_lib):
        return []
    items = []
    for gid, g in iter_games(old):
        if g.get("_video"):
            src = Path(g["_video"])
            items.append({"kind": "game", "id": gid, "src": str(src), "dir": str(new_lib), "name": f"{gid}.mp4"
                          if src.parent != old else src.name, "size": src.stat().st_size})
    return items


def _clip_items(cfg, new_clips: Path) -> list:
    from .clips import list_clips
    old = Path(cfg["clips_dir"])
    if same_folder(old, new_clips) or not old.is_dir():
        return []
    return [{"kind": "clip", "id": c["id"], "src": str(old / c["file"]), "dir": str(new_clips), "name": c["file"],
             "size": c["bytes"]} for c in list_clips(cfg)]


def _same_file(a: Path, b: Path) -> bool:
    """The same video (an earlier move that was cut short, or a copy made by hand): same size and the same start and end."""
    try:
        size = a.stat().st_size
        if size != b.stat().st_size:
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            for at in (0, max(0, size - 65536)):
                fa.seek(at)
                fb.seek(at)
                if fa.read(65536) != fb.read(65536):
                    return False
        return True
    except OSError:
        return False


def _device(p: Path):
    for d in (p, *p.parents):
        try:
            return os.stat(d).st_dev
        except OSError:
            continue
    return None


def _place(item: dict, taken: set) -> None:
    """Decide where the video goes: its own name in the new folder, unless another file is there already."""
    src, folder = Path(item["src"]), Path(item["dir"])
    stem, ext = os.path.splitext(item["name"])
    n, name = 2, item["name"]
    while True:
        dst = folder / name
        if name.lower() not in taken:
            if not dst.exists():
                item["how"] = "rename" if _device(src) == _device(folder) else "copy"
                break
            if _same_file(src, dst):
                item["how"] = "there"          # already in the new folder: only the original goes
                break
        name, n = f"{stem} ({n}){ext}", n + 1
    taken.add(name.lower())
    item["dst"] = str(dst)


def plan(cfg, library_dir=None, clips_dir=None) -> dict:
    """What saving these folders would move, and whether it fits."""
    lib, clips = targets(cfg, library_dir, clips_dir)
    items = _game_items(cfg, lib) + _clip_items(cfg, clips)
    need = {}
    for it in items:
        if _device(Path(it["src"])) != _device(Path(it["dir"])):
            need[it["dir"]] = need.get(it["dir"], 0) + it["size"]
    short = None
    by_drive = {}
    for folder, n in need.items():
        dev = _device(Path(folder))
        by_drive.setdefault(dev, [folder, 0])[1] += n
    for folder, n in by_drive.values():
        free = disk(folder)["free"]
        if free is not None and free < n + RESERVE:
            short = {"folder": folder, "need": n + RESERVE, "free": free}
    return {"games": sum(1 for i in items if i["kind"] == "game"), "clips": sum(1 for i in items if i["kind"] == "clip"),
            "bytes": sum(i["size"] for i in items), "copyBytes": sum(need.values()), "short": short,
            "library": str(lib), "clipsDir": str(clips)}


def disk(folder) -> dict:
    """Free and total space of the drive a folder is on (or would be on: the nearest folder that exists)."""
    p = Path(folder)
    for d in (p, *p.parents):
        try:
            u = shutil.disk_usage(d)
            return {"free": u.free, "total": u.total, "drive": os.path.splitdrive(str(p))[0] or str(p.anchor)}
        except OSError:
            continue
    return {"free": None, "total": None, "drive": None}


# ------------------------------------------------------------------ doing it

def start(cfg, library_dir=None, clips_dir=None) -> dict:
    """Start moving to these folders (in the background); the folders in config.json change when everything is there.
    Raises MoveError if it cannot be done (not enough room, a move already running)."""
    p = plan(cfg, library_dir, clips_dir)
    if p["short"]:
        s = p["short"]
        raise MoveError(f"Not enough room on {disk(s['folder'])['drive'] or s['folder']}: the videos need "
                        f"{s['need'] / 1e9:.1f} GB (with room for the next game), {s['free'] / 1e9:.1f} GB is free.")
    with _lock:
        if MOVING.is_set():
            raise MoveError("Your videos are already being moved.")
        MOVING.set()
        _state.clear()
        _state.update(state="waiting", games=p["games"], clips=p["clips"], bytes=p["bytes"], done=0,
                      library=p["library"], clipsDir=p["clipsDir"], error=None, leftover=0)
    upd = {}
    if library_dir is not None:
        upd["library_dir"] = library_dir
    if clips_dir is not None:
        upd["clips_dir"] = clips_dir
    log(f"Moving {p['games']} game(s) and {p['clips']} clip(s) ({p['bytes'] / 1e9:.2f} GB, {p['copyBytes'] / 1e9:.2f} GB "
        f"to copy) to {p['library']} / {p['clipsDir']}.")
    threading.Thread(target=_run, args=(upd,), daemon=True, name="move").start()
    return status_now()


def _idle() -> bool:
    from . import clips
    return status.snapshot()["state"] in ("waiting", None) and not clips.busy()


def _wait_idle() -> None:
    said = False
    while not _idle():
        if not said:
            log("Moving the videos waits: a game is being recorded (or a clip made).")
            said = True
        _set(state="waiting")
        time.sleep(1.0)
    if said:
        log("Moving the videos goes on.")
    _set(state="moving")


def _journal(phase: str, items: list, upd: dict) -> None:
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(JOURNAL, {"phase": phase, "items": items, "updates": upd})


def _retry(action, what: str):
    for attempt in range(8):
        try:
            return action()
        except OSError as e:
            if attempt == 7:
                raise MoveError(f"could not {what} ({e.strerror or e}) - is it open somewhere?")
            time.sleep(0.4)


def _copy(src: Path, dst: Path) -> None:
    part = dst.with_name(dst.name + PART)
    with open(src, "rb") as fi, open(part, "wb") as fo:
        while True:
            if not _idle():           # a game started: let it have the drive
                _wait_idle()
            block = fi.read(CHUNK)
            if not block:
                break
            fo.write(block)
            with _lock:
                _state["done"] = _state.get("done", 0) + len(block)
        fo.flush()
        os.fsync(fo.fileno())
    if part.stat().st_size != src.stat().st_size:
        raise MoveError(f"the copy of {src.name} came out the wrong size")
    shutil.copystat(src, part)
    os.replace(part, dst)


def _undo(items: list) -> None:
    """Back to how it was before the move (the folders in config.json were not changed yet)."""
    for it in items:
        src, dst = Path(it["src"]), Path(it.get("dst") or "")
        try:
            if it.get("how") == "rename" and dst.is_file() and not src.exists():
                _retry(lambda: os.rename(dst, src), f"move {dst.name} back")
            elif it.get("how") == "copy":      # (the new folder had no file of that name: a copy there is ours)
                dst.with_name(dst.name + PART).unlink(missing_ok=True)
                if dst.is_file() and src.is_file():
                    dst.unlink()
        except Exception as e:
            log(f"WARNING: undoing the move of {src.name}: {e}")


def _run(upd: dict) -> None:
    items, switched = [], False
    try:
        for d in {Path(v) for v in (_state["library"], _state["clipsDir"])}:
            d.mkdir(parents=True, exist_ok=True)
        while True:
            _wait_idle()
            cfg = load_config()
            lib, clips = targets(cfg, upd.get("library_dir"), upd.get("clips_dir"))
            # (by record: once a video has moved, another file of its size must not be taken for it - see VideoFolder)
            known = {(it["kind"], it["id"]) for it in items}
            fresh = [it for it in _game_items(cfg, lib) + _clip_items(cfg, clips) if (it["kind"], it["id"]) not in known]
            taken = {Path(it["dst"]).name.lower() for it in items}
            for it in fresh:
                _place(it, taken)
            items += fresh
            with _lock:
                _state.update(bytes=sum(i["size"] for i in items), games=sum(1 for i in items if i["kind"] == "game"),
                              clips=sum(1 for i in items if i["kind"] == "clip"))
            _journal("copy", items, upd)
            for it in fresh:
                src, dst = Path(it["src"]), Path(it["dst"])
                if it["how"] == "rename":
                    _retry(lambda: os.rename(src, dst), f"move {src.name}")
                    with _lock:
                        _state["done"] += it["size"]
                elif it["how"] == "copy":
                    _copy(src, dst)
                else:
                    with _lock:
                        _state["done"] += it["size"]
                it["done"] = True
                _journal("copy", items, upd)
            # switch over only while nothing is being recorded, and only if no new video turned up meanwhile
            if not _idle():
                continue
            cfg = load_config()
            lib, clips = targets(cfg, upd.get("library_dir"), upd.get("clips_dir"))
            known = {(it["kind"], it["id"]) for it in items}
            if any((it["kind"], it["id"]) not in known for it in _game_items(cfg, lib) + _clip_items(cfg, clips)):
                continue
            old_lib = cfg["library_dir"]
            _journal("delete", items, upd)
            update_config(upd)
            switched = True
            log(f"Switched to the new folders: {lib} / {clips}.")
            break
        _after(items, old_lib, lib)
        left = _delete_originals(items)
        JOURNAL.unlink(missing_ok=True)
        _set(state="done", leftover=left)
        log(f"Moving the videos is done ({len(items)} file(s))." + (f" {left} original(s) could not be deleted: still in "
                                                                     "the old folder." if left else ""))
    except Exception as e:
        why = str(e) if isinstance(e, MoveError) else f"{type(e).__name__}: {e}"
        log("Moving the videos failed:\n" + traceback.format_exc().rstrip())
        if not switched:
            _undo(items)
            JOURNAL.unlink(missing_ok=True)
            _set(state="error", error=f"{why}. Nothing was moved: everything is still in the old folder.")
        else:
            _set(state="error", error=f"{why}. Your videos are in the new folder; some copies may be left in the old one.")
    finally:
        MOVING.clear()


def _after(items: list, old_lib, new_lib: Path) -> None:
    """The records: a video that got another name, a game without video (it belongs to a folder by name)."""
    for it in items:
        name = Path(it["dst"]).name
        try:
            if it["kind"] == "game":
                path = game_record_path(it["id"])
                game = read_json(path)
                mtime = path.stat().st_mtime
                game.update(id=it["id"], folder=str(new_lib), video={**game["video"], "file": name})
                save_game(game)
                os.utime(path, (mtime, mtime))     # (how old an unfinished recording is must not change)
                _cache.pop(str(path), None)
            else:
                path = CLIPS_DB / f"{it['id']}.json"
                meta = read_json(path)
                if meta.get("file") != name:
                    meta.update(file=name, name=Path(name).stem)
                    write_json_atomic(path, meta)
        except Exception as e:
            log(f"(could not update the record of {it['id']} after the move: {e})")
    for path in GAMES_DB.glob("*.json"):
        try:
            game = read_json(path)
            if not game.get("video") and same_folder(game.get("folder"), old_lib):
                mtime = path.stat().st_mtime
                game["folder"] = str(new_lib)
                write_json_atomic(path, game)
                os.utime(path, (mtime, mtime))
                _cache.pop(str(path), None)
        except Exception:
            continue


def _delete_originals(items: list) -> int:
    left = 0
    for it in items:
        if it["how"] == "rename":
            continue
        src = Path(it["src"])
        try:
            _retry(lambda: src.unlink(missing_ok=True), f"delete {src.name}")
            parent = src.parent
            if parent.name == it["id"]:          # a game saved the old way, in a folder of its own
                parent.rmdir()
        except (MoveError, OSError) as e:
            left += 1
            log(f"WARNING: after the move, the original {src} is still there: {e}")
    for folder in {Path(it["src"]).parent for it in items if it["kind"] == "clip"}:
        try:
            if folder.name == "clips":           # the "clips" folder inside the old games folder, if it is empty now
                folder.rmdir()
        except OSError:
            pass
    return left


def recover() -> None:
    """At the start: a move that was cut short (lolrec closed, a power cut) is undone, or finished if it had switched."""
    if not JOURNAL.is_file():
        return
    try:
        j = read_json(JOURNAL)
        items = j.get("items") or []
        if j.get("phase") == "delete":
            log("A move of the videos was cut short after switching to the new folder: deleting the originals left over.")
            for it in items:
                src, dst = Path(it["src"]), Path(it.get("dst") or "")
                if it.get("how") in ("copy", "there") and src.is_file() and dst.is_file() and _same_file(src, dst):
                    src.unlink()
        else:
            log("A move of the videos was cut short: undoing it (everything stays in the old folder).")
            _undo(items)
        JOURNAL.unlink(missing_ok=True)
    except Exception:
        log("Could not tidy up after a move that was cut short:\n" + traceback.format_exc().rstrip())
