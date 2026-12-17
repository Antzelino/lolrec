import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, BASE, UNWRITABLE, DESKTOP_LOG, ffmpeg
FFMPEG = ffmpeg()
import json, requests, shutil, time
from pathlib import Path
B = BASE; H = {"X-LolRec": "1"}
lib = PROJ / "games"
def ok(c, m): print(("PASS " if c else "FAIL ") + m); assert c, m

g = requests.get(B + "/api/games").json()
ok(len(g) == 3 and all(x["sizeBytes"] > 0 for x in g), f"3 games listed with sizes: {[x['champion'] for x in g]}")
ok(g[0]["pentas"] == 1 and g[0]["status"] == "complete", "newest game has the penta")

# --- security guard
ok(requests.delete(B + "/api/games/" + g[2]["id"]).status_code == 403, "DELETE without X-LolRec header is refused")
ok(requests.delete(B + "/api/games/" + g[2]["id"], headers={**H, "Origin": "http://evil.example"}).status_code == 403, "DELETE from a foreign Origin is refused")
ok(requests.get(B + "/api/games", headers={"Host": "evil.example:8799"}).status_code == 403, "foreign Host header (DNS rebinding) is refused")
ok((lib / (g[2]["id"] + ".mp4")).exists(), "nothing was deleted by the refused requests")
ok(requests.get(B + "/api/games/..%2F..%2Fconfig.json").status_code == 404, "path traversal -> 404")
ok(requests.delete(B + "/api/games/..", headers=H).status_code in (404, 405), "delete '..' refused")

# --- what the recorder does reaches the page the moment it changes: a stream the page keeps open (it asked every 3 s)
with requests.get(B + "/api/status/events", stream=True, timeout=(2, 30)) as r:
    first = next((json.loads(ln[6:]) for ln in r.iter_lines(decode_unicode=True) if ln.startswith("data: ")), None)
ok(r.headers.get("Content-Type", "").startswith("text/event-stream") and first and first["app"] == "lolrec" and "seq" in first
   and first["recorder"] is False, f"the status stream sends the status straight away (this viewer has no recorder): {first}")

# --- names + icons
mk = requests.get(f"{B}/api/games/{g[0]['id']}").json()["markers"]
deaths = [m["label"] for m in mk if m["type"] == "death"]
labels = [m["label"] for m in mk]
ok("Red Brambleback killed you" in deaths and any(l.startswith("A turret killed") for l in labels) and not any("SRU" in l or "Turret_" in l for l in labels), f"monster/turret killers are readable: {deaths} / {[l for l in labels if "urret" in l]}")
tur = [m["data"] for m in mk if m["data"].get("killerKind") == "turret"]
ok(tur and all(d.get("killerPicture") == "turret-red" for d in tur), f"a turret that killed my teammate is the enemy's (red picture): {tur}")
ok([m["data"].get("killerPicture") for m in mk if m["data"].get("killer") == "Red Brambleback"] == ["monster-red"], "a monster gets its own picture")
sys.path.insert(0, str(PROJ)); from lolrec import analyzers as _an, names as _names   # the copy in PROJ
_g = lambda me, t="Turret_T1_C_07_A": {"me": {"index": me}, "players": [{"champion": "A", "team": "ORDER", "aliases": ["a"]}, {"champion": "B", "team": "CHAOS", "aliases": ["b"]}],
                 "events": [{"EventName": "ChampionKill", "EventID": 1, "EventTime": 5, "KillerName": t, "VictimName": "b", "Assisters": []}]}
_c = lambda *a: [m["data"].get("killerPicture") for m in _an.kills(_g(*a), {})]
ok(_c(0) == ["turret-blue"] and _c(1) == ["turret-red"] and _c(None) == ["turret-blue"], "turret colour: my team's = blue, the enemy's = red, no player known = blue side")
ok(_c(0, "Turret_TChaos_L1_P0_682182053_0_1073741834") == _c(1, "Turret_TChaos_L1_P0_682182053_0_1073741834") == ["turret-purple"] and _c(0, "Turret_TOrder_L1_P0_1_0_1") == ["turret-blue"],
   "the red side's last ARAM turret is purple for both teams (as in the game); the blue side's is not")
ok(_c(0, "Minion_T100L1S04N0004") == ["minion-melee-blue"] and _c(1, "SRU_ChaosMinionSiege12") == ["minion-siege-red"] and _c(1, "HA_OrderMinionRanged.1") == ["minion-ranged-red"]
   and _c(0, "SRU_OrderMinionSuper") == ["minion-super-blue"], "minions: their type's picture (melee if the name does not say), blue = my team's, red = the enemy's")
ok(_c(0, "SRU_Baron12.1.1") == ["monster-baron"] and _c(1, "SRU_Dragon_Elder6.5.1") == ["monster-dragon_elder"] and _c(1, "SRU_Dragon_New3.1.1") == ["monster-dragon"]
   and _c(1, "SRU_Plant_Satchel1.1.1") == [None] and _c(1, "Something_Odd") == [None], "monsters: their own picture, an unknown drake the plain dragon, others none (a drawn symbol)")
ok(all(v in _names.GAME_PICTURES for v in _c(0, "Minion_T100L1S04N0004") + _c(1, "SRU_Gromp13.1.1") + _c(1, "SRU_KrugMiniMini8.1.1")), "every picture chosen is one lolrec knows")
bad = [k for k in _names.GAME_PICTURES if not (lambda r: r.status_code == 200 and r.content[:4] == b"\x89PNG")(requests.get(f"{B}/api/icon/game/{k}"))]
ok(not bad, f"all {len(_names.GAME_PICTURES)} game pictures are served (from the local Community Dragon mock): {bad}")
ok(requests.get(B + "/api/icon/game/turret-green").status_code == 404 and requests.get(B + "/api/icon/game/..%2F..%2Fconfig").status_code == 404, "unknown picture -> 404")
r = requests.get(B + "/api/icon/champion/Ahri"); ok(r.status_code == 200 and r.headers["Content-Type"] == "image/png" and r.content[:4] == b"\x89PNG", "champion icon is served as PNG (from the local Data Dragon mock)")
ok(requests.get(B + "/api/icon/champion/Kai'Sa").status_code == 200, "display name with an apostrophe resolves (Kai'Sa -> KaiSa)")
ok(requests.get(B + "/api/icon/champion/Brand").status_code == 404, "unknown champion -> 404 (the page shows initials)")
ok(requests.get(B + "/api/icon/champion/..%2F..%2Fconfig").status_code == 404, "icon path traversal -> 404")
ok(requests.post(f"{B}/api/games/{g[2]['id']}/keep", headers=H, json={"keep": True}).status_code in (404, 405), "the Keep endpoint is gone")
ok(all("keep" not in x for x in g), "no 'keep' field in game summaries")

# --- game mode names: the API's internal code ("KIWI") is shown as the real name, unknown codes as they are
def set_mode(gid, code):
    f = PROJ / "library/games" / f"{gid}.json"; j = json.loads(f.read_text(encoding="utf-8")); j["gameMode"] = code
    f.write_text(json.dumps(j), encoding="utf-8")
set_mode(g[1]["id"], "KIWI"); set_mode(g[2]["id"], "ZZNEWMODE")
gm = {x["id"]: x for x in requests.get(B + "/api/games").json()}
ok(gm[g[1]["id"]]["mode"] == "ARAM Mayhem" and gm[g[1]["id"]]["modeCode"] == "KIWI", f"KIWI is shown as ARAM Mayhem: {gm[g[1]['id']]['mode']!r}")
ok(gm[g[2]["id"]]["mode"] == "ZZNEWMODE", "an unknown mode code is shown unchanged")
ok(gm[g[0]["id"]]["mode"] == "ARAM", "ARAM stays ARAM")
ok(json.loads((PROJ / "library/games" / (g[1]["id"] + ".json")).read_text(encoding="utf-8"))["gameMode"] == "KIWI", "the saved game keeps the raw code")
st = requests.get(B + "/api/settings").json()
ok("record_modes" not in st and "start_on_loading_screen" not in st and "psutil" not in st,
   "the removed Recording settings are gone from the settings API")
ok(requests.get(B + "/api/config").json()["seekLead"] == 3, "jump-back default is 3 s")
# an older config.json (v2) that still has the removed settings is cleaned up automatically, other values kept
cf = PROJ / "config.json"; old_cfg = json.loads(cf.read_text(encoding="utf-8"))
cf.write_text(json.dumps({**old_cfg, "config_version": 2, "video_fps": 60, "start_on_loading_screen": False, "record_modes": ["ARAM"], "clip_before_seconds": 4,
                                 "obs": {"host": "localhost", "port": 4455, "password": "secret"}, "obs_autostart": True, "remux_mkv_to_mp4": True,
                                 "multikill_window": 10.0, "clips_dir": str(lib / "clips"), "clip_after_seconds": 6}), encoding="utf-8")
requests.get(B + "/api/settings")
new_cfg = json.loads(cf.read_text(encoding="utf-8"))
ok(new_cfg["config_version"] == 6 and "video_fps" not in new_cfg and "start_on_loading_screen" not in new_cfg and "record_modes" not in new_cfg
   and not {"obs", "obs_autostart", "remux_mkv_to_mp4"} & set(new_cfg)
   and "multikill_window" not in new_cfg and "clips_dir" not in new_cfg and "clip_before_seconds" not in new_cfg
   and new_cfg["clip_after_seconds"] == 6 and new_cfg["library_dir"] == old_cfg["library_dir"],
   "old config.json: removed settings and spelled-out defaults are dropped, your own choices are kept")
cf.write_text(json.dumps(old_cfg), encoding="utf-8")

# --- retention (no keep: oldest first, newest always safe)
oldest, mid, newest = g[2]["id"], g[1]["id"], g[0]["id"]
requests.post(B + "/api/settings", headers=H, json={"max_games": 1})
plan = requests.get(B + "/api/cleanup/plan").json()
ok([p["id"] for p in plan["games"]] == [oldest, mid], f"max_games=1 plans the two oldest, oldest first: {[p['id'] for p in plan['games']]}")
requests.post(B + "/api/settings", headers=H, json={"max_games": 0, "max_total_gb": 0.00001})
plan = requests.get(B + "/api/cleanup/plan").json()
ok(newest not in [p["id"] for p in plan["games"]] and len(plan["games"]) == 2, "a tiny size limit never plans the newest game")
requests.post(B + "/api/settings", headers=H, json={"max_total_gb": 0, "max_games": 2})
r = requests.post(B + "/api/cleanup", headers=H).json()
video = lambda gid: lib / f"{gid}.mp4"
record = lambda gid: PROJ / "library/games" / f"{gid}.json"
ok(r["deleted"] == 1 and not video(oldest).exists() and not record(oldest).exists() and video(mid).exists() and video(newest).exists(), f"cleanup deleted exactly the oldest game: {r}")
ok(requests.get(B + "/api/storage").json()["games"] == 2, "storage usage reports 2 games")

# --- manual delete
BIN = DESKTOP_LOG.with_suffix(".bin")       # stands in for the Recycle Bin under the tests
ok(requests.delete(f"{B}/api/games/{mid}", headers=H).status_code == 200 and not video(mid).exists() and (BIN / f"{mid}.mp4").exists(),
   "manual delete moves the video to the Recycle Bin")
ok(f"recycle\t{video(mid).resolve()}" in DESKTOP_LOG.read_text(encoding="utf-8"), "...through the Recycle Bin call")
ok(mid not in [x["id"] for x in requests.get(B + "/api/games").json()], "the deleted game is gone from the list")
(BIN / f"{mid}.mp4").rename(video(mid))      # "Restore" in the Recycle Bin
back = [x for x in requests.get(B + "/api/games").json() if x["id"] == mid]
ok(bool(back) and bool(back[0]["champion"]) and requests.get(f"{B}/api/games/{mid}").json()["markers"], "a restored video brings its game back, events and all")
ok(requests.delete(f"{B}/api/games/{mid}", headers=H).status_code == 200, "and it can be deleted again")
video(mid).write_bytes(b"another file of that name")
ok(mid not in [x["id"] for x in requests.get(B + "/api/games").json()], "a different file under the same name is not the deleted game")
video(mid).unlink()
ok(requests.delete(f"{B}/api/games/{mid}", headers=H).status_code == 404, "deleting again -> 404")
requests.post(B + "/api/settings", headers=H, json={"max_games": 0, "max_total_gb": 0})

# --- settings validation
r = requests.post(B + "/api/settings", headers=H, json={"library_dir": UNWRITABLE})
ok(r.status_code == 400 and "cannot write" in r.json()["error"], f"unwritable folder rejected: {r.json()}")
r = requests.post(B + "/api/settings", headers=H, json={"max_games": -3}); ok(r.status_code == 400, "negative limit rejected")
r = requests.post(B + "/api/settings", headers=H, json={"start_with_windows": "yes"}); ok(r.status_code == 400, "a non-boolean start_with_windows is rejected")
r = requests.post(B + "/api/settings/test-obs", headers=H, json={}); ok(r.status_code == 404, "the OBS test endpoint is gone")
ok("obs" not in requests.get(B + "/api/settings").json(), "the settings no longer mention OBS")
cfgfile = json.loads((PROJ / "config.json").read_text())
ok(cfgfile["library_dir"].endswith("games") and cfgfile["live_client_url"].endswith("29993"), "config.json keeps unrelated settings after saves")
r = requests.post(B + "/api/games/%s/reveal" % newest, headers=H)
logged = DESKTOP_LOG.read_text(encoding="utf-8") if DESKTOP_LOG.exists() else ""
ok(r.status_code == 200 and "reveal\t" in logged and newest in logged,
   f"Show in folder asks for the right game, and under the tests it only logs (no real Explorer window): {logged.strip()!r}")

# --- choosing folders: "Browse..." (the window itself is tried by the "window" suite), and clips following the games folder
PICK = DESKTOP_LOG.with_suffix(".pick")      # what is "chosen" in the folder window under the tests
r = requests.post(B + "/api/pick-folder", headers=H, json={"what": "games", "start": str(lib)})
ok(r.json() == {"path": None}, f"closing the folder window chooses nothing: {r.json()}")
PICK.write_text(str(lib), encoding="utf-8")
ok(requests.post(B + "/api/pick-folder", headers=H, json={"what": "games"}).json() == {"path": str(lib)}, "the chosen folder comes back")
PICK.unlink()
ok(requests.post(B + "/api/pick-folder", json={}).status_code == 403, "another web page cannot open the folder window")
st = requests.get(B + "/api/settings").json()
ok(st["clips_dir"] == "" and st["library_dir"] == str(lib), f"the clips folder is not fixed: {st['clips_dir']!r}")
requests.post(B + "/api/settings", headers=H, json={"clips_dir": str(lib / "clips")})
ok("clips_dir" not in json.loads(cf.read_text(encoding="utf-8")), "choosing the usual place does not fix it either")
# a folder pasted from Explorer's "Copy as path" comes in quotes: it is that folder (it was a folder that "cannot be written")
fo = requests.get(B + "/api/folders", params={"library_dir": f'"{lib}"', "clips_dir": ""}).json()
r = requests.post(B + "/api/settings", headers=H, json={"library_dir": f' "{lib}" '})
ok(fo["plan"] is None and r.status_code == 200 and r.json()["library_dir"] == str(lib),
   f"a folder pasted in quotes (Explorer's Copy as path) is that folder: {fo['plan']}, {r.status_code} {r.json().get('library_dir', r.json())}")
other = PROJ / "other games"


def save_folders(**folders):
    """Save new folders; the videos in them are moved there (lolrec/move.py, tested in test_move.py): wait until done."""
    r = requests.post(B + "/api/settings", headers=H, json=folders)
    assert r.status_code == 200, r.text
    t = time.time()
    while requests.get(B + "/api/move").json()["state"] in ("waiting", "moving") and time.time() - t < 30:
        time.sleep(0.1)
    return requests.get(B + "/api/move").json()


m = save_folders(library_dir=str(other), clips_dir="")
ok(requests.get(B + "/api/storage").json()["clipsDir"] == str(other / "clips"), "clips follow the games folder")
ok(m["state"] == "done" and (other / f"{newest}.mp4").is_file() and not video(newest).exists()
   and [x["id"] for x in requests.get(B + "/api/games").json()] == [newest], f"the game moved along to the new folder: {m}")
save_folders(clips_dir=str(PROJ / "own clips"))
save_folders(library_dir=str(lib))
ok(requests.get(B + "/api/storage").json()["clipsDir"] == str(PROJ / "own clips"), "a clips folder of your own stays")
ok(video(newest).is_file() and not (other / f"{newest}.mp4").exists(), "...and the game moved back")
save_folders(clips_dir="")
ok(requests.get(B + "/api/storage").json()["clipsDir"] == str(lib / "clips"), "emptying the field goes back to following")

# --- the games folder holds only videos; data lives in lolrec's data folder
ok(sorted(p.name for p in lib.iterdir() if p.is_file()) == [f"{newest}.mp4"], f"only the video is in the games folder: {[p.name for p in lib.iterdir()]}")
def rename(src, dst):     # (the test viewer may hold the video for a moment after serving it)
    for _ in range(50):
        try:
            return src.rename(dst)
        except OSError:
            time.sleep(0.1)
    src.rename(dst)


rename(lib / f"{newest}.mp4", lib / "my best game.mp4")
now = requests.get(B + "/api/games").json()
ok([x["id"] for x in now] == [newest] and len(requests.get(f"{B}/api/games/{newest}/video", headers={"Range": "bytes=0-10"}).content) == 11,
   "a video renamed in Explorer is still its game")
rename(lib / "my best game.mp4", lib.parent / "elsewhere.mp4")
ok(requests.get(B + "/api/games").json() == [] and record(newest).exists(), "a video that is not in the folder hides its game, and keeps its data")
rename(lib.parent / "elsewhere.mp4", lib / f"{newest}.mp4")
ok(len(requests.get(B + "/api/games").json()) == 1, "...and it comes back with the video")
ok(requests.get(B + "/api/games/..%2F..%2Fconfig").status_code == 404, "game id path traversal -> 404")

# --- a game saved by an earlier version (a folder with game.json + video.mp4) is moved over
old = "2020-01-02_03-04-05_Ashe"
(lib / old).mkdir()
j = json.loads(record(newest).read_text(encoding="utf-8")); j.pop("folder"); j["video"] = {"file": "video.mp4", "offset": 1.0, "fps": 60, "duration": 20.0}
(lib / old / "game.json").write_text(json.dumps(j), encoding="utf-8")
shutil.copy(lib / f"{newest}.mp4", lib / old / "video.mp4")
ids = [x["id"] for x in requests.get(B + "/api/games").json()]
ok(ids == [newest, old] and video(old).exists() and record(old).exists() and not (lib / old).exists(), f"old layout: video to {old}.mp4, data to the data folder, empty folder gone")
ok(requests.get(f"{B}/api/games/{old}").json()["video"]["file"] == f"{old}.mp4", "and it plays from its new place")
# ... while its video is open (it cannot be moved then) it is listed all the same, and moved later
old2 = "2020-01-01_00-00-00_Lux"
(lib / old2).mkdir()
(lib / old2 / "game.json").write_text(json.dumps(j), encoding="utf-8")
shutil.copy(lib / f"{newest}.mp4", lib / old2 / "video.mp4")
with open(lib / old2 / "video.mp4", "rb"):
    ids = [x["id"] for x in requests.get(B + "/api/games").json()]
    ok(old2 in ids and (lib / old2 / "video.mp4").exists(), "an old game whose video is in use is listed where it is")
ids = [x["id"] for x in requests.get(B + "/api/games").json()]
ok(old2 in ids and video(old2).exists() and not (lib / old2).exists(), "...and moved the next time")
print("API TESTS OK")

ok(requests.get(B + "/api/moments").status_code == 404, "moments endpoint removed")
ok("You killed Ahri" in labels and any(l.endswith(": Penta Kill") for l in labels) and not any("confirmed" in str(m.get("data")) for m in mk), "new label style: 'You killed ...', '<champion>: Penta Kill', no 'confirmed'")
