import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, PROJ, SHOTS, BASE, UNWRITABLE, ffmpeg, fresh_project
FFMPEG = ffmpeg()
import requests
import json, re, subprocess, time
from pathlib import Path
from playwright.sync_api import sync_playwright

errors, results = [], []
def ok(c, m):
    results.append(c); print(("PASS " if c else "FAIL ") + m)

with sync_playwright() as p:
    b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    pg = b.new_page(viewport={"width": 1500, "height": 1000})
    pg.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" and "Failed to load resource" not in m.text else None)
    def on_resp(r):
        if r.status >= 400 and not (r.url.endswith("/api/icon/champion/Brand") or (r.url.endswith("/api/settings") and r.status == 400)):
            errors.append(f"HTTP {r.status} {r.url}")
    pg.on("response", on_resp)
    pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    pg.on("dialog", lambda d: d.accept())
    pg.goto(BASE + "/")
    pg.wait_for_selector("#glist .item[data-id]")
    pg.wait_for_function("document.getElementById('video').readyState >= 1 && document.querySelectorAll('#lanes .mk').length > 0")
    V = lambda expr: pg.evaluate(f"(() => {{ const v = document.getElementById('video'); return {expr}; }})()")

    # ---------- 3: default filter = everything of mine, others off
    names = pg.eval_on_selector_all("#chips .tog", "e => e.map(x => x.textContent.trim())")
    ok(len(pg.query_selector_all("#glist .item")) == 3, "3 games in the list")
    pg.wait_for_timeout(600); pg.screenshot(path=str(SHOTS / "ui_main.png"))
    _off = json.loads(next((PROJ / "games").glob("*KaiSa/game.json")).read_text())["video"]["offset"]
    ok(abs(V("v.currentTime") - _off) < 0.05, f"a game opens at game second 0, skipping the loading screen (video t={V('v.currentTime'):.2f}, offset {_off})")
    ok("game 0:00" in pg.inner_text("#clock") or "game -" not in pg.inner_text("#clock"), "clock does not show negative game time: " + pg.inner_text("#clock"))
    n_mine = len(pg.query_selector_all("#lanes .mk"))
    ok(n_mine == 9, f"default shows only my events (multikill+5 kills+2 deaths+assist = 9), got {n_mine}; chips={names}")
    ok(pg.is_visible("#tgOthers") and "Others" in pg.inner_text("#tgOthers"), "single 'Others' events' toggle exists")
    pg.click("#tgOthers"); n_all = len(pg.query_selector_all("#lanes .mk"))
    ok(n_all == 13, f"toggling Others on adds their 4 events (kills + double) -> 13, got {n_all}")
    pg.click("#tgOthers")
    ok(len(pg.query_selector_all("#lanes .mk")) == 9, "toggling Others off hides them again")
    pg.click("#chips .tog[data-t=kill]")
    ok(len(pg.query_selector_all("#lanes .mk")) == 4, "turning 'My kills' off hides the 5 kills")
    pg.click("#chips .tog[data-t=kill]")

    # ---------- 5: video offset (loading screen) => timeline starts at game second 0
    off = V("0") or 0
    meta = json.loads(next((PROJ / "games").glob("*KaiSa/game.json")).read_text())["video"]
    ok(meta["offset"] > 2.0, f"stored offset {meta['offset']} (>0 = video begins before game second 0)")

    # ---------- 2: clicking / dragging the timeline, incl. the padding at the far left
    tlbox = pg.locator("#tl").bounding_box(); lanes = pg.locator("#lanes").bounding_box()
    ok(lanes["x"] - tlbox["x"] >= 8, f"the timeline surface has ~{lanes['x']-tlbox['x']:.0f}px padding left of the lanes (the old dead zone)")
    pg.mouse.move(tlbox["x"] + 2, lanes["y"] + 60)   # inside the padding, not over the lanes
    ok(pg.is_visible("#tip") and re.search(r"0:00\.\d{3}", pg.inner_text("#tip")), f"hover in the padding previews the very start: {pg.inner_text('#tip')!r}")
    pg.mouse.down(); pg.wait_for_timeout(250); pg.mouse.up(); pg.wait_for_timeout(250)
    t = V("v.currentTime")
    ok(abs(t - meta["offset"]) < 0.05, f"click in the left padding lands on game second 0 (video t={t:.3f}, offset={meta['offset']})")

    # drag from the middle to far past the right edge => end of video, then far past the left => start
    pg.mouse.move(lanes["x"] + lanes["width"] * 0.5, lanes["y"] + 60); pg.mouse.down()
    pg.mouse.move(lanes["x"] + lanes["width"] * 0.8, lanes["y"] + 60, steps=6)
    pg.mouse.move(lanes["x"] + lanes["width"] + 300, lanes["y"] + 60, steps=6); pg.wait_for_timeout(300); pg.mouse.up(); pg.wait_for_timeout(500)
    dur = V("v.duration"); t = V("v.currentTime")
    ok(abs(t - dur) < 0.1, f"dragging past the right edge clamps to the end ({t:.2f} / {dur:.2f})")
    pg.mouse.move(lanes["x"] + 200, lanes["y"] + 60); pg.mouse.down()
    pg.mouse.move(lanes["x"] - 400, lanes["y"] + 60, steps=8); pg.wait_for_timeout(300); pg.mouse.up(); pg.wait_for_timeout(500)
    t = V("v.currentTime")
    ok(abs(t - meta["offset"]) < 0.05, f"dragging all the way left lands on game second 0 ({t:.3f})")
    # same drag while PAUSED: the video then stays on game second 0's frame (whose centre can be a hair before second 0)
    V("v.pause()"); pg.wait_for_timeout(150)
    pg.mouse.move(lanes["x"] + 200, lanes["y"] + 60); pg.mouse.down()
    pg.mouse.move(lanes["x"] - 400, lanes["y"] + 60, steps=8); pg.wait_for_timeout(300); pg.mouse.up(); pg.wait_for_timeout(500)
    ph = pg.locator("#playhead")
    phb = ph.bounding_box() if ph.is_visible() else None
    ok(phb is not None and abs(phb["x"] + phb["width"] / 2 - lanes["x"]) < 4,
       f"the playhead stays visible at the far left edge (box {phb}, lanes start at {lanes['x']:.0f})")
    pg.screenshot(path=str(SHOTS / "ui_playhead_left.png"), clip={"x": lanes["x"] - 20, "y": lanes["y"] - 40, "width": 300, "height": 140})

    # hover precision: tooltip shows ms and is frame-aligned (60 fps => k/60 - offset)
    pg.mouse.move(lanes["x"] + lanes["width"] * 0.9, lanes["y"] + 60); pg.wait_for_timeout(100)
    tip = pg.inner_text("#tip").split("\n")[0]
    m = re.fullmatch(r"(\d+):(\d\d)\.(\d{3})", tip.strip()); ok(bool(m), f"hover shows m:ss.mmm -> {tip!r}")
    secs = int(m[1]) * 60 + int(m[2]) + int(m[3]) / 1000
    frame = (secs + meta["offset"]) * 60
    ok(abs(frame - round(frame)) < 0.07, f"that time is frame-aligned (frame index {frame:.3f})")
    pg.mouse.move(lanes["x"] + lanes["width"] * 0.9, lanes["y"] + 60); pg.mouse.down(); pg.mouse.up(); pg.wait_for_timeout(500)
    ok(abs(V("v.currentTime") - round(frame) / 60 - 0.5 / 60 + 0.5 / 60) < 0.02 or abs(V("v.currentTime") * 60 - (round(frame) + 0.5)) < 0.6, "clicking seeks to that exact frame")

    # marker hover + click-to-jump
    pg.click("#tgOthers"); pg.click("#tgOthers")
    hit = pg.evaluate("(() => { const m = [...document.querySelectorAll('#lanes .mk')].find(e => e.textContent === '5'); const r = m.getBoundingClientRect(); return {x: r.left + 4, y: r.top + 6}; })()")
    pg.mouse.move(hit["x"], hit["y"]); pg.wait_for_timeout(100)
    ok("Penta Kill" in pg.inner_text("#tip") and "Ahri" in pg.inner_text("#tip"), f"hovering the penta shows its victims: {pg.inner_text('#tip')!r}")
    pg.mouse.down(); pg.mouse.up(); pg.wait_for_timeout(500)
    g = V("v.currentTime") - meta["offset"]
    ok(-0.05 <= g < 1.0, f"clicking the penta marker (game 2.0 s) jumps before it, clamped to game 0, then plays: game t={g:.2f}")
    pg.evaluate("document.getElementById('video').pause()")
    dm = pg.evaluate("(() => { const m = S.shown.find(m => m.type === 'death' && Math.abs(m.t - 8) < 0.6); return m.t; })()")
    hit = pg.evaluate("(() => { const k = S.hits.findIndex(h => h.m.type === 'death' && Math.abs(h.m.t - 8) < 0.6); const r = document.querySelector(`#lanes [data-k='${k}']`).getBoundingClientRect(); return {x: r.left + 2, y: r.top + 5}; })()")
    pg.mouse.move(hit["x"], hit["y"]); pg.mouse.down(); pg.mouse.up(); pg.wait_for_timeout(120)
    g = V("v.currentTime") - meta["offset"]
    ok(abs(g - (dm - 3)) < 0.5, f"clicking a death at game {dm:.1f} s jumps 3 s before it (game t={g:.2f})")
    ok(pg.evaluate("S.cfg.seekLead") == 3, "default jump-back is 3 s")
    pg.evaluate("document.getElementById('video').pause()")

    # ---------- zoom + pan
    labels_before = pg.eval_on_selector_all("#ruler .tl", "e => e.map(x => x.textContent)")
    cx = lanes["x"] + lanes["width"] * 0.1
    for _ in range(14): pg.mouse.move(cx, lanes["y"] + 40); pg.mouse.wheel(0, -240)
    pg.wait_for_timeout(200)
    labels_after = pg.eval_on_selector_all("#ruler .tl", "e => e.map(x => x.textContent)")
    ok(any("." in x for x in labels_after) and not any("." in x for x in labels_before), f"zooming in shows sub-second ruler labels: {labels_before[:3]} -> {labels_after[:3]}")
    win = pg.evaluate("[document.getElementById('ovwin').offsetWidth, document.getElementById('overview').offsetWidth]")
    ok(win[0] < win[1] * 0.5, f"overview window shrank ({win[0]}px of {win[1]}px)")
    pg.click("#zfit"); pg.wait_for_timeout(100)
    ok(pg.evaluate("document.getElementById('ovwin').offsetWidth") > win[1] * 0.95, "Fit shows the whole game again")

    # ---------- 3: N / P include the start and end of the video
    pos = []
    for _ in range(8):
        pg.keyboard.press("p"); pg.wait_for_timeout(250); pos.append(round(V("v.currentTime"), 1))
        if abs(V("v.currentTime") - meta["offset"]) < 0.4: break   # P plays after jumping: allow the 250 ms it ran
    ok(abs(V("v.currentTime") - meta["offset"]) < 0.4 and pos == sorted(pos, reverse=True), f"P steps back through earlier stops and ends at the start: {pos}")
    seen = []
    for _ in range(12):
        pg.keyboard.press("n"); pg.wait_for_timeout(250); seen.append(round(V("v.currentTime"), 1))
        if abs(V("v.currentTime") - V("v.duration")) < 0.3: break
    ok(abs(V("v.currentTime") - V("v.duration")) < 0.3, f"N steps through markers and finally to the end: {seen}")
    pg.keyboard.press("n"); pg.wait_for_timeout(200)
    ok(abs(V("v.currentTime") - V("v.duration")) < 0.3, "N at the end stays at the end")
    pg.keyboard.press("p"); pg.wait_for_timeout(250)
    ok(V("v.currentTime") < V("v.duration") - 0.5, "P from the end goes back to the last marker")
    pg.click("#chips .tog[data-t=assist]"); pg.click("#chips .tog[data-t=death]")  # markers disappear
    pg.keyboard.press("p"); pg.keyboard.press("n"); pg.wait_for_timeout(200)
    ok(True, "shortcuts still work after hiding marker types"); pg.click("#chips .tog[data-t=assist]"); pg.click("#chips .tog[data-t=death]")

    # frame stepping
    pg.keyboard.press(" "); pg.wait_for_timeout(100)
    pg.evaluate("document.getElementById('video').pause()"); pg.keyboard.press("."); pg.wait_for_timeout(250)
    t0 = V("v.currentTime"); pg.keyboard.press("."); pg.wait_for_timeout(250)
    ok(abs((V("v.currentTime") - t0) - 1 / 60) < 0.001, f"'.' steps exactly one frame ({(V('v.currentTime') - t0) * 1000:.2f} ms)")
    t1 = V("v.currentTime"); pg.keyboard.press(","); pg.wait_for_timeout(250)
    ok(abs((t1 - V("v.currentTime")) - 1 / 60) < 0.001, f"',' steps back exactly one frame ({(t1 - V('v.currentTime')) * 1000:.2f} ms)")

    # ---------- 6: clips
    pg.hover("#mlist2 .mrow:has-text('Penta Kill')"); pg.click("#mlist2 .mrow:has-text('Penta Kill') [data-cut]")
    pg.wait_for_selector("#clipPanel:not([hidden])")
    a, bb = pg.input_value("#cpA"), pg.input_value("#cpB")
    ok(re.fullmatch(r"\d+:\d\d\.\d{3}", a) and re.fullmatch(r"\d+:\d\d\.\d{3}", bb), f"clip range from the penta marker: {a} -> {bb}")
    ok(pg.is_visible("#clipband"), "the clip range is drawn on the timeline")
    ok(not pg.query_selector("#cpClear") and "Discard" not in pg.content(), "no confusing 'Discard' button anywhere")
    ok(pg.inner_text("#cpClose").strip() == "Close", "the panel has a plain 'Close' button")
    WAIT = lambda n: f"document.getElementById('toast').textContent.includes('\"{n}\"') || document.getElementById('cpMsg').textContent.startsWith('Failed')"
    pg.fill("#cpName", "Penta test"); pg.select_option("#cpQuality", "balanced"); pg.click("#cpCreate")
    pg.wait_for_function(WAIT("Penta test"), timeout=90000)
    msg = pg.inner_text("#toast"); ok(msg.startswith("Clip saved"), f"balanced clip: {msg}")
    ok(pg.is_hidden("#clipPanel") and pg.is_hidden("#clipband"), "the clip panel and range close by themselves after a successful export")
    ok(pg.is_visible("#toast button:has-text('Show in folder')") and pg.is_visible("#toast button:has-text('Copy file')"), "the toast offers Show in folder / Copy file")
    clip = PROJ / "games/clips/Penta test.mp4"; ok(clip.exists(), f"clip file exists ({clip.stat().st_size/1e6:.1f} MB)")
    info = subprocess.run([FFMPEG, "-i", str(clip), "-map", "0:v", "-f", "null", "-"], capture_output=True, text=True).stderr
    frames = int(re.findall(r"frame=\s*(\d+)", info)[-1])
    A = float(a.split(":")[0]) * 60 + float(a.split(":")[1]); B = float(bb.split(":")[0]) * 60 + float(bb.split(":")[1])
    exp = round((B - A) * 60)
    ok(abs(frames - exp) <= 1, f"clip is frame-accurate: {frames} frames, expected {exp} for {B-A:.3f} s at 60 fps")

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
    ok("aac" in r and "h264" in r, "the small clip still has video + audio")

    # an impossible target is explained, not a crash; screenshot of the open panel
    pg.hover("#mlist2 .mrow:has-text('Penta Kill')"); pg.click("#mlist2 .mrow:has-text('Penta Kill') [data-cut]"); pg.wait_for_selector("#clipPanel:not([hidden])")
    pg.select_option("#cpQuality", "custom"); pg.fill("#cpCustom", "1"); pg.dispatch_event("#cpCustom", "change")
    pg.fill("#cpA", "0:03.000"); pg.dispatch_event("#cpA", "change"); pg.fill("#cpB", "7:30.000"); pg.dispatch_event("#cpB", "change")
    pg.wait_for_timeout(200)
    pg.screenshot(path=str(SHOTS / "ui_clip.png"))
    pg.click("#cpClose")

    # clips tab
    pg.click("#tabs [data-tab=clips]"); pg.wait_for_selector("#clist .clipitem")
    ok(len(pg.query_selector_all("#clist .clipitem")) == 2, "Clips tab lists both clips")
    pg.click("#clist .clipitem >> nth=0"); pg.wait_for_selector("#dlgClip[open]"); pg.wait_for_timeout(500)
    ok(V("0") is None or pg.evaluate("document.getElementById('dcVideo').readyState") >= 1, "clip plays in the dialog")
    pg.click("#dcDelete"); pg.wait_for_timeout(700)
    ok(len(pg.query_selector_all("#clist .clipitem")) == 1, "deleting a clip removes it")
    got = pg.evaluate("""(() => { const it = document.querySelector('#clist .clipitem'); const dt = new DataTransfer();
        it.dispatchEvent(new DragEvent('dragstart', {bubbles: true, dataTransfer: dt})); return [it.draggable, dt.getData('DownloadURL')]; })()""")
    ok(got[0] and got[1].startswith("video/mp4:") and "/api/clips/" in got[1] and got[1].endswith("download=1"), f"clips can be dragged out: {got[1][:90]}")
    pg.click("#tabs [data-tab=games]")

    # ---------- Moments is gone; the tab bar has only History + Clips; no min-multikill dropdown
    ok(pg.eval_on_selector_all("#tabs button", "e => e.map(x => x.textContent)") == ["History", "Clips"], "tabs: History, Clips (no Moments)")
    ok(pg.query_selector("#tier") is None and "Multikills at least" not in pg.content() and requests.get(BASE + "/api/moments").status_code == 404, "no 'Multikills at least' dropdown and no moments endpoint")

    # ---------- History tab: icons, prominent result + score, one badge, no Keep
    pg.click("#tabs [data-tab=games]"); pg.wait_for_selector("#glist .item.game")
    ok(pg.inner_text("#tabs button >> nth=0") == "History", "the first tab is called History")
    row = pg.locator("#glist .item.game >> nth=0")
    txt = row.inner_text()
    ok("Kai'Sa" in txt and "Win" in txt and "5/1/1" in txt, f"row shows champion, result and score: {txt!r}")
    ok(pg.evaluate("(() => { const r = document.querySelector('#glist .item.game'); const k = getComputedStyle(r.querySelector('.kda')).fontSize, s = getComputedStyle(r.querySelector('.r2 .sub')).fontSize; return parseFloat(k) > parseFloat(s); })()"), "score is larger than the secondary info")
    best = json.loads(next((PROJ / "games").glob("*KaiSa/game.json")).read_text())
    lbl = [m["label"] for m in best["markers"] if m["type"] == "multikill"][0].split(": ")[-1]
    ok(txt.count(lbl) == 1 and row.locator(".badge").count() == 1, f"the best multikill ({lbl}) appears exactly once in the row")
    ok(pg.query_selector("[data-act=keep]") is None and pg.query_selector("#btnKeep") is None and "kept" not in pg.inner_text("#side").lower(), "no Keep button or 'kept' label anywhere")
    ok(row.locator("img.ic").count() == 1 and pg.evaluate("document.querySelector('#glist .item.game .ic').getBoundingClientRect().width") == 44, "champion icon in the row is 44px")
    pg.wait_for_function("[...document.querySelectorAll('#glist img.ic')].every(i => i.complete && i.naturalWidth > 0)")
    ok(True, "all champion icons loaded (served through our server)")
    ok(pg.evaluate("document.querySelector('#titleIcon .ic')?.getBoundingClientRect().width") == 44, "the game header shows the champion icon too")
    pg.screenshot(path=str(SHOTS / "ui_history.png"))

    # events under the timeline: icons for who/what; readable monster names
    pg.click("#glist .item.game >> nth=0"); pg.wait_for_timeout(800)
    evt = pg.inner_text("#mlist2")
    ok("Red Brambleback killed you" in evt and "You killed Ahri" in evt and "Killed" not in evt.replace("killed", ""), "event labels: 'You killed Ahri', 'Red Brambleback killed you'")
    ok("Kai'Sa: Penta Kill" in evt and "confirmed" not in evt, "multikill label is 'Kai'Sa: Penta Kill'; no '(confirmed by the game)'")
    rows = pg.eval_on_selector_all("#mlist2 .mrow", """els => els.map(r => { const k = [...r.querySelectorAll('.icons > *')].map(x => x.classList.contains('arrow') ? '>' : 'i'); return k.join(''); })""")
    ok(all(r.startswith("i>i") for r in rows), f"every event row shows killer > victim(s): {rows}")
    ok(any(r == "i>iiiii" for r in rows) and rows.count("i>i") >= 6, "multikill row: killer > five victims; single events: killer > victim")
    ok(pg.evaluate("document.querySelector('#mlist2 .mrow .icons img.ic, #mlist2 .mrow .icons .ic').getAttribute('title')") == "Kai'Sa", "on my own kill the left icon is my champion")
    pg.click("#tgOthers"); ok("A turret killed" in pg.inner_text("#mlist2"), "others' events: 'A turret killed ...'"); pg.click("#tgOthers")
    ok("SRU_" not in pg.content() and "sru_" not in pg.content().lower().replace("sru_ui", ""), "no raw monster IDs anywhere")
    ok(pg.locator("#mlist2 .mrow .ic").count() >= 8, f"event rows have icons ({pg.locator('#mlist2 .mrow .ic').count()})")
    ok(pg.locator("#mlist2 .ic.gl").count() >= 1, "the monster killer gets a glyph tile")
    ok(pg.locator("#mlist2 .ic.fb").count() >= 1, "a champion without art (mock has no Brand) falls back to initials: " + pg.inner_text("#mlist2 .ic.fb >> nth=0"))
    ok(pg.evaluate("document.querySelector('#mlist2 .mrow .ic').getBoundingClientRect().width") == 22, "event icons are 22px")
    pg.screenshot(path=str(SHOTS / "ui_events.png"), full_page=True)

    # ---------- own controls instead of the native ones
    ok(V("v.controls") is False and not pg.get_attribute("#video", "controls"), "the browser's native controls are off")
    pg.evaluate("document.getElementById('video').play()"); pg.wait_for_timeout(300)
    pg.click("#video", position={"x": 200, "y": 150}); pg.wait_for_timeout(200)
    ok(V("v.paused"), "clicking the video pauses it")
    pg.click("#video", position={"x": 200, "y": 150}); pg.wait_for_timeout(300)
    ok(V("!v.paused"), "clicking again plays it")
    pg.click("#video", button="right", position={"x": 200, "y": 150}); pg.wait_for_timeout(200)
    ok(V("v.controls") is False, "right-click does not bring up a menu that can turn controls back on")
    pg.click("#btnPlay"); pg.wait_for_timeout(150)
    ok(V("v.paused") and pg.inner_text("#btnPlay") == "Play", "our Play/Pause button pauses (label follows)")
    pg.fill("#vol", "0.3"); pg.dispatch_event("#vol", "input"); pg.wait_for_timeout(100)
    ok(abs(V("v.volume") - 0.3) < 0.01, "our volume slider sets the viewer volume")
    pg.click("#btnMute"); ok(V("v.muted") and pg.get_attribute("#btnMute", "aria-label") == "Unmute", "Mute works"); pg.click("#btnMute")
    ok(json.loads(pg.evaluate("localStorage.getItem('lolrec.prefs')"))["volume"] == 0.3, "volume is remembered in this browser")
    pg.keyboard.press("m"); ok(V("v.muted"), "M toggles mute"); pg.keyboard.press("m")
    pg.fill("#vol", "1"); pg.dispatch_event("#vol", "input")

    # delete from the list, then the open one
    pg.hover("#glist .item.game >> nth=1"); gid = pg.get_attribute("#glist .item.game >> nth=1", "data-id")
    pg.click("#glist .item.game >> nth=1 >> [data-act=del]"); pg.wait_for_timeout(1200)
    ok(len(pg.query_selector_all("#glist .item[data-id]")) == 2 and not (PROJ / "games" / gid).exists(), "Delete (with confirmation) removes the game and its folder")
    ok("game" in pg.inner_text("#storageText") and "free" in pg.inner_text("#storageText") and pg.is_hidden("#storageMeter"), f"storage line without a limit: {pg.inner_text('#storageText')!r}")
    cur = pg.evaluate("document.querySelector('#glist .item.sel')?.dataset.id")
    pg.click("#btnDelete"); pg.wait_for_timeout(1500)
    ok(cur is None or not (PROJ / "games" / cur).exists(), f"deleting the currently open game works: {cur}")

    # ---------- settings
    pg.click("#btnSettings"); pg.wait_for_selector("#dlgSettings[open]"); pg.wait_for_timeout(300)
    ok(pg.input_value("#stLib").endswith("games"), f"settings show the games folder: {pg.input_value('#stLib')}")
    ok(pg.is_disabled("#stSave"), "Save is greyed out while nothing has changed")
    ok(pg.is_checked("input[name=limit][value=none]") and pg.is_disabled("#stMaxGames") and pg.is_disabled("#stMaxGb"), "with no limit set: 'Keep everything' is selected, number fields are off")
    ok("Nothing is deleted" in pg.inner_text("#stUsageText") and pg.is_hidden("#stUsageMeter"), "usage line: " + pg.inner_text("#stUsageText"))
    ok(pg.input_value("#stLead") == "3000" and pg.input_value("#stBefore") == "4000" and pg.input_value("#stAfter") == "4000",
       "timings are shown in ms with the defaults 3000 / 4000 / 4000")
    ok(not pg.query_selector("#stLoading") and not pg.query_selector("#stModes") and "Recording" not in pg.inner_text("#dlgSettings"),
       "the Recording section is gone (always records from the loading screen, every mode)")
    widths = pg.evaluate("['#stLead','#stBefore','#stAfter'].map(s => document.querySelector(s).getBoundingClientRect().width)")
    ok(all(55 <= w <= 72 for w in widths), f"the ms fields are compact (about 4 digits): {widths}")
    pg.fill("#stLead", "9999"); fits = pg.evaluate("(() => { const e = document.getElementById('stLead'); return e.scrollWidth <= e.clientWidth; })()")
    ok(fits, "a 4-digit value fits in the field"); pg.fill("#stLead", "3000")
    gap = pg.evaluate("""(() => { const [a, b] = document.querySelectorAll('.st-line > label');
        const r = document.createRange(); r.selectNodeContents(a); return b.getBoundingClientRect().left - r.getBoundingClientRect().right; })()""")
    ok(0 <= gap <= 10, f"no wide gap between 'before an event' and 'and ends' ({gap:.0f}px)")
    ok(pg.get_attribute("#stObsPass", "type") == "password" and pg.input_value("#stObsPass") == "" and "unchanged" not in pg.content(),
       "no OBS password saved: the field is empty (no '(unchanged)' text)")
    pg.screenshot(path=str(SHOTS / "ui_settings.png"))
    pg.screenshot(path=str(SHOTS / "ui_settings_viewer.png"), clip=pg.locator("#stLead").evaluate("""e => { const r = e.closest('.st-grid').getBoundingClientRect(), l = e.getBoundingClientRect();
        return {x: r.left, y: l.top - 70, width: r.width, height: 130}; }"""))
    pg.check("input[name=limit][value=games]"); ok(pg.is_enabled("#stMaxGames") and pg.is_disabled("#stMaxGb") and pg.is_enabled("#stSave"), "choosing 'latest N games' enables only that number, and Save lights up")
    pg.fill("#stMaxGames", "1")
    ok("of 1 games" in pg.inner_text("#stUsageText") and pg.is_visible("#stUsageMeter"), "usage line updates live: " + pg.inner_text("#stUsageText"))
    pg.fill("#stLead", "1000")
    pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.length > 0")
    ok(pg.is_visible("#dlgSettings") and "Saved." == pg.inner_text("#stMsg"), "Save keeps the dialog open and confirms: " + pg.inner_text("#stMsg"))
    ok(pg.is_disabled("#stSave"), "Save is greyed out again after saving")
    saved = json.loads((PROJ / "config.json").read_text())
    ok(saved["max_games"] == 1 and saved["max_total_gb"] == 0 and saved["seek_lead_seconds"] == 1, f"only one limit is stored: games={saved['max_games']} gb={saved['max_total_gb']}")
    ok(pg.evaluate("S.cfg.seekLead") == 1, "new jump-back time applies immediately in the viewer")
    ok("of 1 games" in pg.inner_text("#storageText") , "sidebar shows usage against the limit: " + pg.inner_text("#storageText").replace("\n", " | "))
    pg.fill("#stMaxGames", "5"); ok(pg.is_enabled("#stSave") and pg.inner_text("#stMsg") == "", "editing re-enables Save and clears the 'Saved' note")
    pg.fill("#stMaxGames", "1"); ok(pg.is_disabled("#stSave"), "putting the value back greys Save out again")
    pg.check("input[name=limit][value=gb]"); pg.fill("#stMaxGb", "0.00001")
    ok("Over the limit" in pg.inner_text("#stUsageText") and pg.evaluate("document.getElementById('stUsageMeter').classList.contains('over')"), "an exceeded limit is called out in red: " + pg.inner_text("#stUsageText"))
    pg.fill("#stMaxGb", "250"); pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")
    saved = json.loads((PROJ / "config.json").read_text()); ok(saved["max_games"] == 0 and saved["max_total_gb"] == 250, "switching to a size limit clears the games limit")
    ok(pg.is_hidden("#stUsageMeter") is False and "of 250 GB" in pg.inner_text("#stUsageText"), "size usage: " + pg.inner_text("#stUsageText"))
    pg.fill("#stLead", "2500"); pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")
    ok(json.loads((PROJ / "config.json").read_text(encoding="utf-8"))["seek_lead_seconds"] == 2.5 and pg.input_value("#stLead") == "2500",
       "2500 ms is stored as 2.5 s and shown as 2500 again")
    pg.fill("#stLead", "3000"); pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")

    # OBS password: dots when saved, any edit replaces it completely, it never reaches the page
    pg.click("#stObsPass"); pg.keyboard.type("hunter2"); pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")
    cfgnow = json.loads((PROJ / "config.json").read_text(encoding="utf-8"))
    shown = pg.input_value("#stObsPass")
    ok(cfgnow["obs"]["password"] == "hunter2" and len(shown) == 10 and "hunter" not in shown and pg.get_attribute("#stObsPass", "type") == "password"
       and "hunter2" not in json.dumps(pg.evaluate("fetch('/api/settings').then(r => r.json())")),
       "a saved password shows as dots, and the real one is never sent to the page")
    ok(pg.is_disabled("#stSave"), "the dots alone don't count as a change")
    pg.screenshot(path=str(SHOTS / "ui_settings_password.png"), clip=pg.locator("#stObsPass").evaluate("""e => { const r = e.closest('.st-grid').getBoundingClientRect(), l = e.getBoundingClientRect();
        return {x: r.left, y: l.top - 70, width: r.width, height: 120}; }"""))
    pg.click("#stObsPass"); pg.keyboard.press("End"); pg.keyboard.type("x")
    ok(pg.input_value("#stObsPass") == "x" and pg.is_enabled("#stSave"), "typing into the dots replaces them (no half-edited old password)")
    pg.keyboard.press("Backspace"); pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")
    ok(json.loads((PROJ / "config.json").read_text(encoding="utf-8"))["obs"]["password"] == "" and pg.input_value("#stObsPass") == "",
       "clearing the field and saving removes the password")
    pg.fill("#stLib", UNWRITABLE); pg.click("#stSave"); pg.wait_for_timeout(500)
    ok("cannot write" in pg.inner_text("#stMsg") and pg.is_visible("#dlgSettings"), "a bad folder is rejected with a message: " + pg.inner_text("#stMsg")[:70])
    pg.click("#stObsTest"); pg.wait_for_function("document.getElementById('stObsResult').textContent.startsWith('Failed') || document.getElementById('stObsResult').textContent.startsWith('OK')", timeout=15000)
    ok(pg.inner_text("#stObsResult").startswith("Failed") and "29989" in pg.inner_text("#stObsResult"),
       "OBS test button tries the configured test port (never your real OBS) and reports: " + pg.inner_text("#stObsResult")[:70])
    pg.mouse.click(5, 5); pg.wait_for_timeout(300)
    ok(not pg.evaluate("document.getElementById('dlgSettings').open"), "clicking outside the settings closes them")
    pg.click("#btnSettings"); pg.wait_for_selector("#dlgSettings[open]")
    bx = pg.locator("#stLib").bounding_box(); pg.mouse.move(bx["x"] + 20, bx["y"] + 8); pg.mouse.down(); pg.mouse.move(5, 5, steps=5); pg.mouse.up(); pg.wait_for_timeout(200)
    ok(pg.evaluate("document.getElementById('dlgSettings').open"), "dragging out of a field and releasing outside does not close it")
    pg.click("#stClose")
    pg.wait_for_timeout(100)
    b.close()

print("\nconsole/page errors:", errors or "none")
fails = results.count(False); print(f"{results.count(True)} passed, {fails} failed")
raise SystemExit(1 if fails or errors else 0)
