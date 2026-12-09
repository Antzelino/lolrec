import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, PROJ, SHOTS, BASE, UNWRITABLE, DESKTOP_LOG, ffmpeg, fresh_project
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
ok((lib / g[2]["id"]).exists(), "nothing was deleted by the refused requests")
ok(requests.get(B + "/api/games/..%2F..%2Fconfig.json").status_code == 404, "path traversal -> 404")
ok(requests.delete(B + "/api/games/..", headers=H).status_code in (404, 405), "delete '..' refused")

# --- names + icons
mk = requests.get(f"{B}/api/games/{g[0]['id']}").json()["markers"]
deaths = [m["label"] for m in mk if m["type"] == "death"]
labels = [m["label"] for m in mk]
ok("Red Brambleback killed you" in deaths and any(l.startswith("A turret killed") for l in labels) and not any("SRU" in l or "Turret_" in l for l in labels), f"monster/turret killers are readable: {deaths} / {[l for l in labels if "urret" in l]}")
r = requests.get(B + "/api/icon/champion/Ahri"); ok(r.status_code == 200 and r.headers["Content-Type"] == "image/png" and r.content[:4] == b"\x89PNG", "champion icon is served as PNG (from the local Data Dragon mock)")
ok(requests.get(B + "/api/icon/champion/Kai'Sa").status_code == 200, "display name with an apostrophe resolves (Kai'Sa -> KaiSa)")
ok(requests.get(B + "/api/icon/champion/Brand").status_code == 404, "unknown champion -> 404 (the page shows initials)")
ok(requests.get(B + "/api/icon/champion/..%2F..%2Fconfig").status_code == 404, "icon path traversal -> 404")
ok(requests.post(f"{B}/api/games/{g[2]['id']}/keep", headers=H, json={"keep": True}).status_code in (404, 405), "the Keep endpoint is gone")
ok(all("keep" not in x for x in g), "no 'keep' field in game summaries")

# --- game mode names: the API's internal code ("KIWI") is shown as the real name, unknown codes as they are
def set_mode(gid, code):
    f = lib / gid / "game.json"; j = json.loads(f.read_text(encoding="utf-8")); j["gameMode"] = code
    f.write_text(json.dumps(j), encoding="utf-8")
set_mode(g[1]["id"], "KIWI"); set_mode(g[2]["id"], "ZZNEWMODE")
gm = {x["id"]: x for x in requests.get(B + "/api/games").json()}
ok(gm[g[1]["id"]]["mode"] == "ARAM Mayhem" and gm[g[1]["id"]]["modeCode"] == "KIWI", f"KIWI is shown as ARAM Mayhem: {gm[g[1]['id']]['mode']!r}")
ok(gm[g[2]["id"]]["mode"] == "ZZNEWMODE", "an unknown mode code is shown unchanged")
ok(gm[g[0]["id"]]["mode"] == "ARAM", "ARAM stays ARAM")
ok(json.loads((lib / g[1]["id"] / "game.json").read_text(encoding="utf-8"))["gameMode"] == "KIWI", "the saved game keeps the raw code")
st = requests.get(B + "/api/settings").json()
ok("record_modes" not in st and "start_on_loading_screen" not in st and "psutil" not in st,
   "the removed Recording settings are gone from the settings API")
ok(requests.get(B + "/api/config").json()["seekLead"] == 3, "jump-back default is 3 s")
# an older config.json (v2) that still has the removed settings is cleaned up automatically, other values kept
cf = PROJ / "config.json"; old_cfg = json.loads(cf.read_text(encoding="utf-8"))
cf.write_text(json.dumps({**old_cfg, "config_version": 2, "start_on_loading_screen": False, "record_modes": ["ARAM"], "clip_before_seconds": 4,
                                 "obs": {"host": "localhost", "port": 4455, "password": "secret"}, "obs_autostart": True, "remux_mkv_to_mp4": True}), encoding="utf-8")
requests.get(B + "/api/settings")
new_cfg = json.loads(cf.read_text(encoding="utf-8"))
ok(new_cfg["config_version"] == 4 and "start_on_loading_screen" not in new_cfg and "record_modes" not in new_cfg
   and not {"obs", "obs_autostart", "remux_mkv_to_mp4"} & set(new_cfg)
   and new_cfg["clip_before_seconds"] == 4 and new_cfg["library_dir"] == old_cfg["library_dir"],
   "old config.json: the removed settings (Recording, OBS) are dropped, everything else is kept")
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
ok(r["deleted"] == 1 and not (lib / oldest).exists() and (lib / mid).exists() and (lib / newest).exists(), f"cleanup deleted exactly the oldest game: {r}")
ok(requests.get(B + "/api/storage").json()["games"] == 2, "storage usage reports 2 games")

# --- manual delete
ok(requests.delete(f"{B}/api/games/{mid}", headers=H).status_code == 200 and not (lib / mid).exists(), "manual delete removes the folder")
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
ok(cfgfile["library_dir"].endswith("games") and cfgfile["live_client_url"].endswith("29991"), "config.json keeps unrelated settings after saves")
r = requests.post(B + "/api/games/%s/reveal" % newest, headers=H)
logged = DESKTOP_LOG.read_text(encoding="utf-8") if DESKTOP_LOG.exists() else ""
ok(r.status_code == 200 and logged.startswith("reveal\t") and newest in logged,
   f"Show in folder asks for the right game, and under the tests it only logs (no real Explorer window): {logged.strip()!r}")
print("API TESTS OK")

ok(requests.get(B + "/api/moments").status_code == 404, "moments endpoint removed")
ok("You killed Ahri" in labels and any(l.endswith(": Penta Kill") for l in labels) and not any("confirmed" in str(m.get("data")) for m in mk), "new label style: 'You killed ...', '<champion>: Penta Kill', no 'confirmed'")
