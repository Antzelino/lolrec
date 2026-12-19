"""Clip export in the browser: range from an event, balanced quality, frame accuracy, "fit under N MB", the Clips tab.
(Split off test_ui.py so it runs side by side with it.)"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, SHOTS, BASE, DESKTOP_LOG, ffmpeg
FFMPEG = ffmpeg()
import requests
import ctypes, json, re, shutil, struct, subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
from web import settle, until, watch
sys.path.insert(0, str(PROJ))
from lolrec import filedrag

errors, results = [], []
def ok(c, m):
    results.append(c); print(("PASS " if c else "FAIL ") + m)

with sync_playwright() as p:
    b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    pg = watch(b.new_page(viewport={"width": 1500, "height": 1000}))
    pg.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" and "Failed to load resource" not in m.text else None)
    def on_resp(r):
        if r.status >= 400 and not (r.status == 409 and r.url.endswith("/rename")) and not (r.url.endswith("/api/icon/champion/Brand") or (r.url.endswith("/api/settings") and r.status == 400)):
            errors.append(f"HTTP {r.status} {r.url}")
    pg.on("response", on_resp)
    pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    pg.on("dialog", lambda d: errors.append(f"browser pop-up: {d.message}"))
    pg.goto(BASE + "/")
    pg.wait_for_selector("#glist .item[data-id]")
    pg.wait_for_function("document.getElementById('video').readyState >= 1 && document.querySelectorAll('#lanes .mk').length > 0")
    V = lambda expr: pg.evaluate(f"(() => {{ const v = document.getElementById('video'); return {expr}; }})()")

    # ---------- 6: clips
    pg.hover("#mlist2 .mrow:has-text('Penta Kill')"); pg.click("#mlist2 .mrow:has-text('Penta Kill') [data-cut]")
    pg.wait_for_selector("#clipPanel:not([hidden])")
    a, bb = pg.input_value("#cpA"), pg.input_value("#cpB")
    ok(re.fullmatch(r"\d+:\d\d\.\d{3}", a) and re.fullmatch(r"\d+:\d\d\.\d{3}", bb), f"clip range from the penta marker: {a} -> {bb}")
    ok(pg.is_visible("#clipband"), "the clip range is drawn on the timeline")
    ok(not pg.query_selector("#cpClear") and "Discard" not in pg.content(), "no confusing 'Discard' button anywhere")
    ok(pg.inner_text("#cpClose").strip() == "Close", "the panel has a plain 'Close' button")
    WAIT = lambda n: f"document.getElementById('toast').textContent.includes('\"{n}\"') || document.getElementById('cpMsg').textContent.startsWith('Failed')"
    # clicked and typed like a person (a click inside "Name [....]" once handed the focus away as soon as the mouse came up)
    pg.click("#cpName"); settle(pg); pg.keyboard.type("Penta test")
    ok(pg.input_value("#cpName") == "Penta test", f"a click into the Name field lets you type in it: {pg.input_value('#cpName')!r}")
    for f in ("#cpA", "#cpB"):
        pg.click(f); settle(pg); ok(pg.evaluate("document.activeElement.id") == f[1:], f"{f} keeps the focus after a click")
    pg.fill("#cpA", a); pg.fill("#cpB", bb); pg.select_option("#cpQuality", "balanced"); pg.click("#cpCreate")
    pg.wait_for_function(WAIT("Penta test"), timeout=90000)
    msg = pg.inner_text("#toast"); ok(msg.startswith("Clip saved"), f"balanced clip: {msg}")
    ok(pg.is_hidden("#clipPanel") and pg.is_hidden("#clipband"), "the clip panel and range close by themselves after a successful export")
    ok(pg.is_visible("#toast button:has-text('Show in folder')") and pg.is_visible("#toast button:has-text('Copy file')"), "the toast offers Show in folder / Copy file")
    clip = PROJ / "games/clips/Penta test.mp4"; ok(clip.exists(), f"clip file exists ({clip.stat().st_size/1e6:.1f} MB)")
    info = subprocess.run([FFMPEG, "-i", str(clip), "-map", "0:v", "-f", "null", "-"], capture_output=True, text=True).stderr
    frames = int(re.findall(r"frame=\s*(\d+)", info)[-1])
    A = float(a.split(":")[0]) * 60 + float(a.split(":")[1]); B = float(bb.split(":")[0]) * 60 + float(bb.split(":")[1])
    exp = round((B - A) * 30)
    ok(abs(frames - exp) <= 1, f"clip is frame-accurate: {frames} frames, expected {exp} for {B-A:.3f} s at 30 fps")

    # closing the panel without exporting makes no clip
    pg.hover("#mlist2 .mrow:has-text('Penta Kill')"); pg.click("#mlist2 .mrow:has-text('Penta Kill') [data-cut]"); pg.wait_for_selector("#clipPanel:not([hidden])")
    pg.click("#cpClose"); ok(pg.is_hidden("#clipPanel") and len(list((PROJ / "games/clips").glob("*.mp4"))) == 1, "Close just closes the panel; nothing was created")

    # size target
    pg.hover("#mlist2 .mrow:has-text('Penta Kill')"); pg.click("#mlist2 .mrow:has-text('Penta Kill') [data-cut]"); pg.wait_for_selector("#clipPanel:not([hidden])")
    pg.fill("#cpName", "Small test"); pg.select_option("#cpQuality", "custom"); pg.fill("#cpCustom", "1"); pg.dispatch_event("#cpCustom", "change"); pg.click("#cpCreate")
    pg.wait_for_function(WAIT("Small test"), timeout=90000)
    small = PROJ / "games/clips/Small test.mp4"; msg = pg.inner_text("#toast")
    ok(small.exists() and small.stat().st_size <= 1024 * 1024, f"'fit under 1 MB' -> {small.stat().st_size/1048576:.2f} MiB  ({msg})")
    r = subprocess.run([FFMPEG, "-i", str(small)], capture_output=True, text=True).stderr
    ok("aac" in r and "h264" in r, "the small clip still has video + audio" + ("" if ("aac" in r and "h264" in r) else " :: " + r[-600:]))

    # an impossible target is explained, not a crash; screenshot of the open panel
    pg.hover("#mlist2 .mrow:has-text('Penta Kill')"); pg.click("#mlist2 .mrow:has-text('Penta Kill') [data-cut]"); pg.wait_for_selector("#clipPanel:not([hidden])")
    pg.select_option("#cpQuality", "custom"); pg.fill("#cpCustom", "1"); pg.dispatch_event("#cpCustom", "change")
    pg.fill("#cpA", "0:03.000"); pg.dispatch_event("#cpA", "change"); pg.fill("#cpB", "7:30.000"); pg.dispatch_event("#cpB", "change")
    settle(pg)
    pg.screenshot(path=str(SHOTS / "ui_clip.png"))
    pg.click("#cpClose")

    # clips tab
    pg.click("#tabs [data-tab=clips]"); pg.wait_for_selector("#clist .clipitem")
    ok(len(pg.query_selector_all("#clist .clipitem")) == 2, "Clips tab lists both clips")
    # opening a clip: the game video stops behind it, and the clip has the same volume and mute (both ways)
    pg.evaluate("(() => { const v = document.getElementById('video'); v.volume = 0.3; v.muted = true; return v.play(); })()")
    pg.wait_for_function("!document.getElementById('video').paused")
    pg.click("#clist .clipitem >> nth=0"); pg.wait_for_selector("#dlgClip[open]"); settle(pg)
    state = "(() => { const a = document.getElementById('video'), b = document.getElementById('dcVideo'); return [a.paused, b.volume, b.muted, a.volume, a.muted]; })()"
    s = pg.evaluate(state)
    ok(s[0], "the game video is paused while a clip is open")
    ok(abs(s[1] - 0.3) < 0.01 and s[2] is True, f"the clip uses your volume and mute: volume {s[1]}, muted {s[2]}")
    pg.evaluate("(() => { const v = document.getElementById('dcVideo'); v.muted = false; v.volume = 0.6; })()")
    pg.wait_for_function("Math.abs(document.getElementById('video').volume - 0.6) < 0.01 && !document.getElementById('video').muted")
    ok(json.loads(pg.evaluate("localStorage.getItem('lolrec.prefs')"))["volume"] == 0.6, "a volume set on the clip holds for the game video, and is remembered")
    ok(V("0") is None or pg.evaluate("document.getElementById('dcVideo').readyState") >= 1, "clip plays in the dialog")

    # ---------- renaming a clip in the dialog
    cdir = PROJ / "games/clips"
    ok(sorted(p.suffix for p in cdir.iterdir()) == [".mp4", ".mp4"], f"the clips folder holds only the videos: {sorted(p.name for p in cdir.iterdir())}")
    ok(len(list((PROJ / "library/clips").glob("*.json"))) == 2 and len(list((PROJ / "library/clips").glob("*.jpg"))) == 2,
       "their data and thumbnails are in lolrec's data folder")
    title = lambda: pg.inner_text("#dcTitle")
    old = title(); other = "Penta test" if old == "Small test" else "Small test"
    renamed = lambda n: pg.wait_for_function(f"document.getElementById('dcForm').hidden && document.getElementById('dcTitle').textContent === {json.dumps(n)}", timeout=15000)
    pg.click("#dcRename"); ok(pg.input_value("#dcName") == old and pg.is_visible("#dcName"), "Rename turns the title into a text field with the name in it")
    pg.press("#dcName", "Escape"); ok(pg.is_hidden("#dcName") and pg.is_visible("#dlgClip") and title() == old, "Esc leaves the name (and the dialog) as it was")
    pg.click("#dcRename"); pg.fill("#dcName", other); pg.press("#dcName", "Enter")
    pg.wait_for_function("document.getElementById('dcMsg').textContent.includes('already')", timeout=15000)
    ok((cdir / f"{old}.mp4").exists() and pg.is_visible("#dcName"), f"a name that is taken is refused with a reason: {pg.inner_text('#dcMsg')!r}")
    pg.screenshot(path=str(SHOTS / "ui_clip_rename.png"))
    pg.fill("#dcName", "Ünï pentä: the one?"); pg.press("#dcName", "Enter"); renamed("Ünï pentä the one")
    ok((cdir / "Ünï pentä the one.mp4").exists() and not (cdir / f"{old}.mp4").exists(), "the file is renamed too (characters Windows cannot have are left out)")
    pg.wait_for_function("document.getElementById('dcVideo').readyState >= 1", timeout=15000)
    ok("Ünï pentä the one" in pg.inner_text("#clist"), "the list shows the new name")
    pg.click("#dcRename"); pg.fill("#dcName", old); pg.click("#dcForm button[type=submit]"); renamed(old)
    ok((cdir / f"{old}.mp4").exists(), "and back again with the Save button")
    # a file renamed in Explorer is still recognised, and its new name shown
    (cdir / f"{other}.mp4").rename(cdir / "renamed outside.mp4")
    names = [c["name"] for c in requests.get(BASE + "/api/clips").json()]
    ok(sorted(names) == sorted([old, "renamed outside"]), f"a clip renamed outside lolrec keeps its data: {names}")
    # clips from an earlier version (.json and .jpg next to the video) are moved over
    shutil.copy(cdir / f"{old}.mp4", cdir / "old style.mp4")
    (cdir / "old style.json").write_text(json.dumps({"id": "old style", "name": "old style", "videoStart": 1, "videoEnd": 2, "duration": 1,
                                                    "createdAt": "2020-01-01T00:00:00", "quality": "balanced", "champion": "Zed"}))
    (cdir / "old style.jpg").write_bytes(b"not really a picture")
    names = [c["name"] for c in requests.get(BASE + "/api/clips").json()]
    ok("old style" in names and not (cdir / "old style.json").exists() and not (cdir / "old style.jpg").exists()
       and (PROJ / "library/clips/old style.jpg").exists() and (cdir / "old style.mp4").exists(), "an older clip's data moves to the data folder")
    requests.delete(BASE + "/api/clips/old style", headers={"X-LolRec": "1", "Origin": BASE})
    binned = DESKTOP_LOG.with_suffix(".bin") / "old style.mp4"
    names = [c["name"] for c in requests.get(BASE + "/api/clips").json()]
    ok(not (cdir / "old style.mp4").exists() and binned.exists() and "old style" not in names, "deleting a clip moves its video to the Recycle Bin")
    (cdir / "old style.mp4").write_bytes(b"a new file under the old name")
    ok("old style" not in [c["name"] for c in requests.get(BASE + "/api/clips").json()], "a different file of the same name is not the deleted clip")
    (cdir / "old style.mp4").unlink(); binned.rename(cdir / "old style.mp4")       # "Restore"
    back = [c for c in requests.get(BASE + "/api/clips").json() if c["name"] == "old style"]
    ok(bool(back) and back[0]["champion"] == "Zed" and back[0]["hasThumb"], "a restored clip comes back with its data and picture")
    requests.delete(BASE + "/api/clips/old style", headers={"X-LolRec": "1", "Origin": BASE})
    # ---------- copying says so on the button that was pressed, for a moment
    pg.evaluate("document.getElementById('toast').hidePopover()")
    quiet = lambda: not pg.evaluate("document.getElementById('toast').matches(':popover-open')")
    width = pg.eval_on_selector("#dcCopy", "b => b.getBoundingClientRect().width")
    # (which things faded: noted as the browser starts each fade, so a busy PC cannot miss one)
    pg.evaluate("""window.faded = []; document.addEventListener('transitionrun', e => { if (e.propertyName === 'opacity')
        faded.push(e.target.closest('#dcCopy') ? 'dialog' : e.target.matches('.acts') ? 'row' : e.target.closest('[data-act=copy]') ? 'icon' : 'other'); })""")
    pg.click("#dcCopy"); until(pg, "document.querySelector('#dcCopy.alt')")
    ok(pg.evaluate("faded.length") == 0, "'Copied' appears at once")
    ok(pg.is_visible("#dcCopy :text-is('Copied')") and not pg.is_visible("#dcCopy :text-is('Copy file')"), "Copy file turns into 'Copied' once the clip is on the clipboard")
    ok(pg.eval_on_selector("#dcCopy", "b => b.getBoundingClientRect().width") == width, "... without changing the button's width")
    ok(quiet(), "... and no message in the bottom-right corner")
    pg.screenshot(path=str(SHOTS / "ui_clip_copied.png"))
    until(pg, "!document.querySelector('#dcCopy.alt, #dcCopy.back')")
    ok("dialog" in pg.evaluate("faded"), "... then fades")
    ok(pg.is_visible("#dcCopy :text-is('Copy file')"), "... and back to 'Copy file' after a moment")
    pg.click("#dcClose")
    pg.hover("#clist .clipitem >> nth=0"); pg.click("#clist .clipitem >> nth=0 >> [data-act=copy]")
    until(pg, "document.querySelector('#clist [data-act=copy].alt')")
    pg.mouse.move(900, 500)
    ok(pg.is_visible("#clist [data-act=copy].alt use[href='#i-check']") and not pg.is_visible("#clist .clipitem >> nth=0 >> [data-act=del]"),
       "a row's copy button turns into a tick, which stays when the mouse leaves (Delete does not)")
    ok(quiet(), "... also without a bottom-right message")
    pg.screenshot(path=str(SHOTS / "ui_clip_copied_row.png"))
    until(pg, "!document.querySelector('#clist [data-act=copy].alt, #clist [data-act=copy].back')")
    f = set(pg.evaluate("faded"))
    ok("row" in f and "icon" not in f, f"... the tick fades away as a tick, without turning into the copy button first: {sorted(f)}")
    ok(not pg.is_visible("#clist .clipitem >> nth=0 >> [data-act=copy]"), "... and then goes away with the other row buttons")
    pg.hover("#clist .clipitem >> nth=0"); pg.evaluate("faded.length = 0")
    pg.click("#clist .clipitem >> nth=0 >> [data-act=copy]"); until(pg, "document.querySelector('#clist [data-act=copy].alt')")
    until(pg, "!document.querySelector('#clist [data-act=copy].alt, #clist [data-act=copy].back')")
    f = set(pg.evaluate("faded"))
    ok("icon" in f and "row" not in f and pg.is_visible("#clist .clipitem >> nth=0 >> [data-act=copy] use[href='#i-copy']"),
       f"with the mouse still on the row the tick fades back into the copy button: {sorted(f)}")
    pg.click("#clist .clipitem >> nth=0"); pg.wait_for_selector("#dlgClip[open]"); settle(pg)
    ok(pg.get_attribute("#dcVideo", "disablepictureinpicture") is not None, "no Picture-in-picture / Enhance buttons over a playing clip")
    pg.click("#dcDelete"); pg.click("#askOk"); until(pg, "document.querySelectorAll('#clist .clipitem').length === 1"); settle(pg)
    ok(len(pg.query_selector_all("#clist .clipitem")) == 1, "deleting a clip removes it")
    # ---------- dragging a clip: the page stops its own drag and lolrec drags the file itself (tests only note it)
    with pg.expect_response(lambda r: r.url.endswith("/drag")) as answer:
        stopped = pg.evaluate("""(() => { const it = document.querySelector('#clist .clipitem');
            return !it.dispatchEvent(new DragEvent('dragstart', {bubbles: true, cancelable: true, dataTransfer: new DataTransfer()})); })()""")
    dragged = [l for l in DESKTOP_LOG.read_text(encoding="utf-8").splitlines() if "drag-file" in l]
    ok(stopped and answer.value.ok and len(dragged) == 1 and str(cdir) in dragged[0] and dragged[0].endswith(".mp4"),
       f"dragging a clip drags the file itself: {dragged}")
    # ... and Windows takes such a file for a drag, comma and accents in its name too
    odd = cdir.parent / "drag, check é.mp4"
    odd.write_bytes(b"x")
    ole = ctypes.WinDLL("ole32")
    ole.OleInitialize(None)
    data = filedrag.data_object(odd)
    files_wanted = (ctypes.c_void_p * 4)()                       # FORMATETC: a list of files, in memory
    ctypes.memmove(files_wanted, struct.pack("<H6xQIiI4x", 15, 0, 1, -1, 1), 32)
    ok(filedrag._method(data, 5, ctypes.c_void_p)(data, files_wanted) == 0, "the drag carries the file (CF_HDROP)")
    filedrag._method(data, 2)(data)
    ole.OleUninitialize()
    odd.unlink()
    pg.click("#tabs [data-tab=games]")
    b.close()

print("\nconsole/page errors:", errors or "none")
fails = results.count(False); print(f"{results.count(True)} passed, {fails} failed")
raise SystemExit(1 if fails or errors else 0)
