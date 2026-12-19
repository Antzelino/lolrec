"""The viewer's web server: browse recorded games, watch them with a filterable event timeline, make clips, settings.

Runs inside the lolrec app (lolrec/app.py), next to the recorder; `py viewer.py` runs it on its own.
"""
import json
import logging
import os
import socket
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.serving import ThreadedWSGIServer

from lolrec import clips as clipmod
from lolrec import filedrag, icon, icons, move, status, version, winsys
from lolrec.config import BUNDLE, DATA, load_config, update_config
from lolrec.ffmpegutil import find_ffmpeg, probe
from lolrec.storage import (MOVING, delete_game, find_game, iter_games, library_path, plan_prune, prune, same_folder,
                            save_game, summarize, upgrade_games, usage)
from lolrec.util import log

WEB = BUNDLE / "web"
app = Flask(__name__, static_folder=str(WEB), static_url_path="/static")


def cfg():
    return load_config()


def err(msg, code=400):
    log(f"Viewer: {request.method} {request.path} was refused ({code}): {msg}")
    return jsonify({"error": msg}), code


# ---------------------------------------------------------------- safety
# This server can delete files and change settings, and any web page you visit could try to talk to
# 127.0.0.1. So: only answer requests addressed to localhost, and require a custom header (which
# other sites cannot send without a CORS preflight that this server never allows) on every change.

@app.before_request
def guard():
    c = cfg()["viewer"]
    hosts = {"127.0.0.1", "localhost", "[::1]", str(c["host"])}
    if request.host.rsplit(":", 1)[0] not in hosts and request.host not in hosts:
        abort(403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("X-LolRec") != "1":
            abort(403)
        origin = request.headers.get("Origin")
        if origin and origin.split("://", 1)[-1] not in {request.host}:
            abort(403)


@app.errorhandler(Exception)
def failed(e):
    if isinstance(e, HTTPException):
        return e
    log(f"Viewer: {request.method} {request.path} failed:\n" + traceback.format_exc().rstrip())
    return jsonify({"error": "something went wrong - see the log"}), 500


_page_errors = 0


@app.post("/api/log")
def api_log():
    """The page reports what went wrong in it (a script error, a video that does not play)."""
    global _page_errors
    _page_errors += 1
    if _page_errors <= 50:
        log("Viewer page: " + str((request.get_json(silent=True) or {}).get("message"))[:600])
    return jsonify({"ok": True})


@app.after_request
def no_cache(resp):
    if request.path == "/" or request.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


# ---------------------------------------------------------------- pages / config

@app.get("/")
def index():
    return send_from_directory(WEB, "index.html")


@app.get("/favicon.ico")
def favicon():
    resp = Response(icon.favicon(), mimetype="image/x-icon")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


def _status_now() -> dict:
    return status.snapshot() | {"app": "lolrec", "pid": os.getpid(), "version": version.version()}


@app.get("/api/status")
def api_status():
    """What the recorder is doing (state None = this viewer runs without the recorder, e.g. `py viewer.py`)."""
    return jsonify(_status_now())


STATUS_QUIET = 20.0     # seconds: a stream says it is still there at least this often (a closed page is noticed so)


@app.get("/api/status/events")
def api_status_events():
    """The same as /api/status, sent again the moment it changes, for as long as the page keeps this open (an
    "event stream": a game that was just saved shows up at once; the page reconnects by itself after a restart)."""
    def stream():
        yield "retry: 1000\n\n"        # (after a restart, look again within a second)
        seen = None
        while True:
            if status.wait_change(seen, STATUS_QUIET) == seen:
                yield ": still here\n\n"
                continue
            now = _status_now()
            seen = now["seq"]
            yield f"data: {json.dumps(now)}\n\n"
    return Response(stream(), mimetype="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/config")
def api_config():
    c = cfg()
    return jsonify({"seekLead": c["seek_lead_seconds"], "clipBefore": c["clip_before_seconds"],
                    "clipAfter": c["clip_after_seconds"], "ffmpeg": bool(find_ffmpeg())})


# ---------------------------------------------------------------- games

@app.get("/api/games")
def api_games():
    return jsonify([summarize(g) for _, g in iter_games(library_path(cfg()))])


@app.get("/api/storage")
def api_storage():
    return jsonify(usage(cfg()))


MOVING_NOW = "Your videos are being moved to the new folder - try again when that is done."


def _game_or_404(gid):
    game = find_game(library_path(cfg()), gid)
    if not game:
        abort(404)
    return game


@app.get("/api/games/<gid>")
def api_game(gid):
    game = _game_or_404(gid)
    v = game.get("video")
    if v and (not v.get("fps") or not v.get("duration")):  # games recorded by an older version
        info = probe(game["_video"])
        if info.get("fps") or info.get("duration"):
            v["fps"] = round(info["fps"], 3) if info.get("fps") else v.get("fps")
            v["duration"] = round(info["duration"], 3) if info.get("duration") else v.get("duration")
            try:
                save_game(game)
            except OSError:
                pass
    game["status"] = summarize(game)["status"]
    return jsonify({k: v for k, v in game.items() if not k.startswith("_")})


@app.delete("/api/games/<gid>")
def api_delete_game(gid):
    if summarize(_game_or_404(gid))["status"] == "recording":
        return err("this game is still being recorded", 409)
    if MOVING.is_set():
        return err(MOVING_NOW, 409)
    try:
        freed = delete_game(library_path(cfg()), gid, to_bin=True)
    except OSError as e:
        return err(str(e), 409)
    log(f"Deleted game {gid} (by hand, to the Recycle Bin).")
    return jsonify({"deleted": gid, "freedBytes": freed})


@app.get("/api/games/<gid>/video")
def api_video(gid):
    video = _game_or_404(gid)["_video"]
    if not video:
        abort(404)
    return send_file(video, conditional=True)  # conditional => HTTP Range, so seeking works


@app.post("/api/games/<gid>/reveal")
def api_reveal_game(gid):
    target = _game_or_404(gid)["_video"] or library_path(cfg())
    try:
        clipmod.reveal(target)
    except Exception as e:
        return err(f"could not open the folder: {e}", 500)
    return jsonify({"ok": True, "path": str(target)})


@app.get("/api/icon/champion/<path:name>")
def api_champion_icon(name):
    path = icons.champion_icon(name, cfg()["ddragon_url"])
    if not path:
        abort(404)
    resp = send_file(path, mimetype="image/png")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.get("/api/icon/game/<name>")
def api_game_picture(name):
    path = icons.game_picture(name, cfg()["cdragon_url"])
    if not path:
        abort(404)
    resp = send_file(path, mimetype="image/png")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


# ---------------------------------------------------------------- clean-up

@app.get("/api/cleanup/plan")
def api_cleanup_plan():
    plan = plan_prune(cfg())
    return jsonify({"games": plan, "bytes": sum(p["size"] for p in plan)})


@app.post("/api/cleanup")
def api_cleanup():
    if MOVING.is_set():
        return err(MOVING_NOW, 409)
    done = prune(cfg())
    log(f"Clean-up from Settings: deleted {', '.join(d['id'] for d in done) or 'nothing'}.")
    return jsonify({"deleted": len(done), "freedBytes": sum(d["size"] for d in done)})


# ---------------------------------------------------------------- clips

@app.get("/api/clips")
def api_clips():
    return jsonify(clipmod.list_clips(cfg()))


@app.post("/api/clips")
def api_make_clip():
    b = request.get_json(silent=True) or {}
    try:
        jid = clipmod.start_clip(cfg(), b.get("gameId"), b.get("start"), b.get("end"), b.get("name", ""),
                                 b.get("quality", "balanced"))
    except clipmod.ClipError as e:
        return err(str(e))
    return jsonify({"jobId": jid})


@app.get("/api/jobs/<jid>")
def api_job(jid):
    j = clipmod.job_status(jid)
    if not j:
        abort(404)
    return jsonify({k: j[k] for k in ("state", "progress", "error", "clip")})


def _clip_or_404(cid):
    files = clipmod.clip_files(cfg(), cid)
    if not files:
        abort(404)
    return files


@app.get("/api/clips/<cid>/video")
def api_clip_video(cid):
    mp4, _, _ = _clip_or_404(cid)
    return send_file(mp4, conditional=True, download_name=mp4.name)


@app.get("/api/clips/<cid>/thumb")
def api_clip_thumb(cid):
    _, _, jpg = _clip_or_404(cid)
    if not jpg.is_file():
        abort(404)
    return send_file(jpg, conditional=True)


@app.delete("/api/clips/<cid>")
def api_clip_delete(cid):
    _clip_or_404(cid)
    if MOVING.is_set():
        return err(MOVING_NOW, 409)
    try:
        clipmod.delete_clip(cfg(), cid)
    except OSError as e:
        return err(str(e), 409)
    return jsonify({"deleted": cid})


@app.post("/api/clips/<cid>/rename")
def api_clip_rename(cid):
    _clip_or_404(cid)
    if MOVING.is_set():
        return err(MOVING_NOW, 409)
    b = request.get_json(silent=True) or {}
    try:
        meta = clipmod.rename_clip(cfg(), cid, str(b.get("name") or ""))
    except clipmod.ClipError as e:
        return err(str(e), 409)
    return jsonify(meta)


@app.post("/api/clips/<cid>/reveal")
def api_clip_reveal(cid):
    mp4, _, _ = _clip_or_404(cid)
    try:
        clipmod.reveal(mp4)
    except Exception as e:
        return err(f"could not open the folder: {e}", 500)
    return jsonify({"ok": True, "path": str(mp4)})


@app.post("/api/clips/<cid>/copy")
def api_clip_copy(cid):
    mp4, _, _ = _clip_or_404(cid)
    try:
        clipmod.copy_file_to_clipboard(mp4)
    except clipmod.ClipError as e:
        return err(str(e), 500)
    return jsonify({"ok": True})


@app.post("/api/clips/<cid>/drag")
def api_clip_drag(cid):
    """The clip is being dragged in the window: carry that on as a drag of the file itself (see filedrag.py)."""
    mp4, _, _ = _clip_or_404(cid)
    filedrag.start(mp4)
    return jsonify({"ok": True})


# ---------------------------------------------------------------- settings

_picking = threading.Lock()


@app.post("/api/pick-folder")
def api_pick_folder():
    """Open Windows' folder window on this PC and answer with what was chosen ({"path": null} if nothing was)."""
    b = request.get_json(silent=True) or {}
    if not _picking.acquire(blocking=False):
        return err("a folder window is already open", 409)
    try:
        title = "Choose the clips folder" if b.get("what") == "clips" else "Choose the games folder"
        return jsonify({"path": winsys.pick_folder(str(b.get("start") or ""), title)})
    except OSError as e:
        return err(str(e), 500)
    finally:
        _picking.release()


def _check_writable_dir(path_str, what):
    p = Path(path_str).expanduser()
    if not p.is_absolute():
        p = DATA / p
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe_file = p / ".lolrec-write-test"
        probe_file.write_text("x")
        probe_file.unlink()
    except OSError as e:
        raise ValueError(f"{what}: cannot write to {p} ({e.strerror or e})")


@app.get("/api/settings")
def api_settings_get():
    c = cfg()
    return jsonify({
        "library_dir": c["library_dir"],
        "clips_dir": "" if c["clips_follow"] else c["clips_dir"],     # "" = the "clips" folder inside the games folder
        "max_games": c["max_games"], "max_total_gb": c["max_total_gb"],
        "last_max_games": c["last_max_games"], "last_max_total_gb": c["last_max_total_gb"],
        "clip_before_seconds": c["clip_before_seconds"], "clip_after_seconds": c["clip_after_seconds"],
        "seek_lead_seconds": c["seek_lead_seconds"],
        "start_with_windows": bool(c["start_with_windows"]),
        "usage": usage(c), "ffmpeg": bool(find_ffmpeg()), "move": move.status_now(), "version": version.info(),
        "drives": {"games": move.disk(c["library_dir"]), "clips": move.disk(c["clips_dir"])},
    })


def _typed_folder(v):
    """A folder as typed or pasted in Settings. Explorer's "Copy as path" puts it in quotes (which no folder name can have):
    taken as it was, that was a folder that "cannot be written"."""
    return None if v is None else str(v).strip().strip('"').strip()


@app.get("/api/folders")
def api_folders():
    """For Settings > Storage while you type or browse: the free space where the folders would be, and what saving them
    would move there."""
    c = cfg()
    lib_v, clips_v = _typed_folder(request.args.get("library_dir")), _typed_folder(request.args.get("clips_dir"))
    lib, clips = move.targets(c, lib_v or None, clips_v)
    out = {"drives": {"games": move.disk(lib), "clips": move.disk(clips)}, "move": move.status_now(), "plan": None}
    if not (same_folder(lib, c["library_dir"]) and same_folder(clips, c["clips_dir"])):
        try:
            out["plan"] = move.plan(c, lib_v or None, clips_v)
        except OSError as e:
            out["plan"] = {"error": str(e)}
    return jsonify(out)


@app.get("/api/move")
def api_move():
    return jsonify(move.status_now())


@app.post("/api/settings")
def api_settings_set():
    b = request.get_json(silent=True) or {}
    upd = {}
    try:
        for key, what in (("library_dir", "Games folder"), ("clips_dir", "Clips folder")):
            if key in b:
                v = _typed_folder(b[key])
                if not v and key == "library_dir":
                    raise ValueError(f"{what} cannot be empty")
                if v:
                    _check_writable_dir(v, what)
                upd[key] = v
        for key in ("max_games", "last_max_games"):
            if key in b:
                n = int(b[key])
                if not 0 <= n <= 100000:
                    raise ValueError("Max games must be between 0 and 100000")
                upd[key] = n
        for key in ("max_total_gb", "last_max_total_gb"):
            if key in b:
                g = float(b[key])
                if not 0 <= g <= 1e6:
                    raise ValueError("Max size must be 0 or more")
                upd[key] = g
        for key, what in (("clip_before_seconds", "Clip padding"), ("clip_after_seconds", "Clip padding"),
                          ("seek_lead_seconds", "Jump-back time")):
            if key in b:
                v = float(b[key])
                if not 0 <= v <= 120:
                    raise ValueError(f"{what} must be between 0 and 120 seconds")
                upd[key] = v
        if "start_with_windows" in b:
            if not isinstance(b["start_with_windows"], bool):
                raise ValueError("start_with_windows must be true or false")
            upd["start_with_windows"] = b["start_with_windows"]
    except (ValueError, TypeError) as e:
        return err(str(e))
    c = cfg()
    before = c["start_with_windows"]
    folders = {k: upd.pop(k) for k in ("library_dir", "clips_dir") if k in upd}
    if folders:
        lib, clips = move.targets(c, folders.get("library_dir"), folders.get("clips_dir"))
        if same_folder(lib, c["library_dir"]) and same_folder(clips, c["clips_dir"]):
            upd.update(folders)                                # (the same folders, maybe written another way)
        elif MOVING.is_set():
            return err(MOVING_NOW, 409)
        else:
            p = move.plan(c, folders.get("library_dir"), folders.get("clips_dir"))
            if not p["games"] and not p["clips"]:
                upd.update(folders)                            # nothing to move: just use the new folders
            else:
                try:
                    move.start(c, folders.get("library_dir"), folders.get("clips_dir"))   # switches them when done
                except move.MoveError as e:
                    return err(str(e), 409)
    log(f"Settings saved: {upd}" + (f" (the folders change once the videos are moved: {folders})" if MOVING.is_set() else ""))
    update_config(upd)
    if upd.get("start_with_windows", before) != before:
        winsys.sync_autostart(upd["start_with_windows"])
    return api_settings_get()


# ---------------------------------------------------------------- running the server

class _Server(ThreadedWSGIServer):
    """Werkzeug's threaded server, but it refuses a port another program already uses. (By default Python lets a second
    server share the port on Windows, and requests would then go to either one at random.)"""
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(c=None):
    """The viewer's server on the configured host/port (raises OSError if the port is taken). Call serve_forever()."""
    c = (c or cfg())["viewer"]
    logging.getLogger("werkzeug").setLevel(logging.WARNING)   # no line per request (video seeking makes many)
    return _Server(c["host"], int(c["port"]), app)


def url(c=None) -> str:
    v = (c or cfg())["viewer"]
    return f"http://{v['host']}:{int(v['port'])}"


def main():
    move.recover()
    try:
        n = upgrade_games(cfg())
        if n:
            print(f"Updated the event data of {n} older game(s).")
    except Exception as e:
        print(f"(could not update older games: {e})")
    c = cfg()
    try:
        srv = make_server(c)
    except OSError as e:
        print(f"Cannot use port {c['viewer']['port']} ({e.strerror or e}). Is lolrec already running? Open {url(c)}")
        sys.exit(1)
    print(f"Viewer running at {url(c)}  (Ctrl+C to quit)")
    if c["viewer"].get("open_browser", True):
        threading.Timer(1.0, lambda: webbrowser.open(url(c))).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
