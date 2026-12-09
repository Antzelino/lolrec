"""Local web viewer: browse recorded games, watch them with a filterable event timeline, make clips.

    py viewer.py        then open http://127.0.0.1:8765
"""
import threading
import webbrowser
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file, send_from_directory
from werkzeug.utils import safe_join

from lolrec import clips as clipmod
from lolrec import icons, proc
from lolrec.config import ROOT, load_config, update_config
from lolrec.ffmpegutil import find_ffmpeg, probe
from lolrec.obs import ObsController, ObsError
from lolrec.storage import (delete_game, iter_games, library_path, plan_prune, prune, safe_game_dir,
                            summarize, upgrade_games, usage)
from lolrec.util import read_json, write_json_atomic

WEB = ROOT / "web"
app = Flask(__name__, static_folder=str(WEB), static_url_path="/static")


def cfg():
    return load_config()


def err(msg, code=400):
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


@app.after_request
def no_cache(resp):
    if request.path == "/" or request.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


# ---------------------------------------------------------------- pages / config

@app.get("/")
def index():
    return send_from_directory(WEB, "index.html")


@app.get("/api/config")
def api_config():
    c = cfg()
    return jsonify({"seekLead": c["seek_lead_seconds"], "clipBefore": c["clip_before_seconds"],
                    "clipAfter": c["clip_after_seconds"], "ffmpeg": bool(find_ffmpeg())})


# ---------------------------------------------------------------- games

@app.get("/api/games")
def api_games():
    lib = library_path(cfg())
    return jsonify([summarize(g, lib) for _, g in iter_games(lib)])


@app.get("/api/storage")
def api_storage():
    return jsonify(usage(cfg()))


@app.get("/api/games/<gid>")
def api_game(gid):
    lib = library_path(cfg())
    d = safe_game_dir(lib, gid)
    if not d:
        abort(404)
    game = read_json(d / "game.json")
    game["id"] = gid
    v = game.get("video")
    if v and (not v.get("fps") or not v.get("duration")):  # games recorded by an older version
        info = probe(d / v["file"])
        if info.get("fps") or info.get("duration"):
            v["fps"] = round(info["fps"], 3) if info.get("fps") else v.get("fps")
            v["duration"] = round(info["duration"], 3) if info.get("duration") else v.get("duration")
            try:
                write_json_atomic(d / "game.json", game | {"id": gid})
            except OSError:
                pass
    game["status"] = summarize({**game, "_mtime": (d / "game.json").stat().st_mtime})["status"]
    return jsonify(game)


@app.delete("/api/games/<gid>")
def api_delete_game(gid):
    lib = library_path(cfg())
    d = safe_game_dir(lib, gid)
    if not d:
        abort(404)
    game = read_json(d / "game.json")
    game["_mtime"] = (d / "game.json").stat().st_mtime
    if summarize({**game, "id": gid})["status"] == "recording":
        return err("this game is still being recorded", 409)
    try:
        freed = delete_game(lib, gid)
    except OSError as e:
        return err(str(e), 409)
    return jsonify({"deleted": gid, "freedBytes": freed})


@app.get("/api/games/<gid>/video")
def api_video(gid):
    d = safe_game_dir(library_path(cfg()), gid)
    if not d:
        abort(404)
    video = read_json(d / "game.json").get("video")
    if not video:
        abort(404)
    path = safe_join(str(d), video["file"])
    if path is None or not Path(path).is_file():
        abort(404)
    return send_file(path, conditional=True)  # conditional => HTTP Range, so seeking works


@app.post("/api/games/<gid>/reveal")
def api_reveal_game(gid):
    d = safe_game_dir(library_path(cfg()), gid)
    if not d:
        abort(404)
    video = read_json(d / "game.json").get("video")
    target = d / video["file"] if video and (d / video["file"]).exists() else d / "game.json"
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


# ---------------------------------------------------------------- clean-up

@app.get("/api/cleanup/plan")
def api_cleanup_plan():
    plan = plan_prune(cfg())
    return jsonify({"games": plan, "bytes": sum(p["size"] for p in plan)})


@app.post("/api/cleanup")
def api_cleanup():
    done = prune(cfg())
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
    if not files or not files[0].is_file():
        abort(404)
    return files


@app.get("/api/clips/<cid>/video")
def api_clip_video(cid):
    mp4, _, _ = _clip_or_404(cid)
    return send_file(mp4, conditional=True, as_attachment=request.args.get("download") == "1",
                     download_name=mp4.name)


@app.get("/api/clips/<cid>/thumb")
def api_clip_thumb(cid):
    _, _, jpg = _clip_or_404(cid)
    if not jpg.is_file():
        abort(404)
    return send_file(jpg, conditional=True)


@app.delete("/api/clips/<cid>")
def api_clip_delete(cid):
    _clip_or_404(cid)
    clipmod.delete_clip(cfg(), cid)
    return jsonify({"deleted": cid})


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


# ---------------------------------------------------------------- settings

def _check_writable_dir(path_str, what):
    p = Path(path_str).expanduser()
    if not p.is_absolute():
        p = ROOT / p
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
        "library_dir": c["library_dir"], "clips_dir": c["clips_dir"],
        "max_games": c["max_games"], "max_total_gb": c["max_total_gb"],
        "record_modes": c["record_modes"], "start_on_loading_screen": c["start_on_loading_screen"],
        "clip_before_seconds": c["clip_before_seconds"], "clip_after_seconds": c["clip_after_seconds"],
        "seek_lead_seconds": c["seek_lead_seconds"],
        "obs": {"host": c["obs"]["host"], "port": c["obs"]["port"], "hasPassword": bool(c["obs"]["password"])},
        "usage": usage(c), "ffmpeg": bool(find_ffmpeg()), "psutil": proc.available(),
    })


@app.post("/api/settings")
def api_settings_set():
    b = request.get_json(silent=True) or {}
    upd = {}
    try:
        for key, what in (("library_dir", "Games folder"), ("clips_dir", "Clips folder")):
            if key in b:
                v = str(b[key]).strip()
                if not v:
                    raise ValueError(f"{what} cannot be empty")
                _check_writable_dir(v, what)
                upd[key] = v
        if "max_games" in b:
            n = int(b["max_games"])
            if not 0 <= n <= 100000:
                raise ValueError("Max games must be between 0 and 100000")
            upd["max_games"] = n
        if "max_total_gb" in b:
            g = float(b["max_total_gb"])
            if not 0 <= g <= 1e6:
                raise ValueError("Max size must be 0 or more")
            upd["max_total_gb"] = g
        if "record_modes" in b:
            if not isinstance(b["record_modes"], list):
                raise ValueError("record_modes must be a list")
            upd["record_modes"] = [str(x).strip() for x in b["record_modes"] if str(x).strip()]
        if "start_on_loading_screen" in b:
            upd["start_on_loading_screen"] = bool(b["start_on_loading_screen"])
        for key, what in (("clip_before_seconds", "Clip padding"), ("clip_after_seconds", "Clip padding"),
                          ("seek_lead_seconds", "Jump-back time")):
            if key in b:
                v = float(b[key])
                if not 0 <= v <= 120:
                    raise ValueError(f"{what} must be between 0 and 120 seconds")
                upd[key] = v
        if "obs" in b and isinstance(b["obs"], dict):
            o = {}
            if "host" in b["obs"]:
                o["host"] = str(b["obs"]["host"]).strip() or "localhost"
            if "port" in b["obs"]:
                port = int(b["obs"]["port"])
                if not 1 <= port <= 65535:
                    raise ValueError("OBS port must be 1-65535")
                o["port"] = port
            if "password" in b["obs"] and b["obs"]["password"] is not None:
                o["password"] = str(b["obs"]["password"])
            upd["obs"] = o
    except (ValueError, TypeError) as e:
        return err(str(e))
    update_config(upd)
    return api_settings_get()


@app.post("/api/settings/test-obs")
def api_test_obs():
    b = request.get_json(silent=True) or {}
    c = cfg()["obs"]
    host = str(b.get("host") or c["host"])
    try:
        port = int(b.get("port") or c["port"])
    except (TypeError, ValueError):
        return err("bad port")
    password = str(b["password"]) if "password" in b else c["password"]  # the page sends it only if you typed one
    try:
        o = ObsController(host, port, password)
        msg = f"Connected to {o.version()}" + (" - currently recording" if o.is_recording() else "")
        o.close()
        return jsonify({"ok": True, "message": msg})
    except ObsError as e:
        return jsonify({"ok": False, "message": str(e)})


if __name__ == "__main__":
    try:
        n = upgrade_games(cfg())
        if n:
            print(f"Updated the event data of {n} older game(s).")
    except Exception as e:
        print(f"(could not update older games: {e})")
    c = cfg()["viewer"]
    host, port = c["host"], int(c["port"])
    url = f"http://{host}:{port}"
    print(f"Viewer running at {url}  (Ctrl+C to quit)")
    if c.get("open_browser", True):
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port, threaded=True, debug=False)
