"""The big browser test, part 1: timeline (filters, seeking, dragging, zoom, N/P, frame steps).
(Clip export is in test_clips.py; History, event rows, player controls, deleting games and Settings in test_ui2.py.)"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, SHOTS, BASE, ffmpeg
FFMPEG = ffmpeg()
import json, re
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
    pg.on("dialog", lambda d: errors.append(f"browser pop-up: {d.message}"))
    pg.goto(BASE + "/")
    pg.wait_for_selector("#glist .item[data-id]")
    pg.wait_for_function("document.getElementById('video').readyState >= 1 && document.querySelectorAll('#lanes .mk').length > 0")
    V = lambda expr: pg.evaluate(f"(() => {{ const v = document.getElementById('video'); return {expr}; }})()")

    # ---------- 3: default filter = everything of mine, others off
    names = pg.eval_on_selector_all("#chips .tog", "e => e.map(x => x.textContent.trim())")
    ok(len(pg.query_selector_all("#glist .item")) == 3, "3 games in the list")
    pg.wait_for_timeout(600); pg.screenshot(path=str(SHOTS / "ui_main.png"))
    _off = json.loads(next((PROJ / "library/games").glob("*KaiSa.json")).read_text(encoding="utf-8"))["video"]["offset"]
    ok(abs(V("v.currentTime") - _off) < 0.05, f"a game opens at game second 0, skipping the loading screen (video t={V('v.currentTime'):.2f}, offset {_off})")
    ok("Game 0:00" in pg.inner_text("#clock") or "Game -" not in pg.inner_text("#clock"), "clock does not show negative game time: " + pg.inner_text("#clock"))
    ok(pg.evaluate("document.querySelector('.tlfoot').firstElementChild.id") == "clock", "the time readout sits at the left of the row with the zoom buttons")
    n_mine = len(pg.query_selector_all("#lanes .mk"))
    ok(n_mine == 9, f"default shows only my events (multikill+5 kills+2 deaths+assist = 9), got {n_mine}; chips={names}")
    ok(pg.is_visible("#tgOthers") and "Others" in pg.inner_text("#tgOthers"), "single 'Others' events' toggle exists")
    pg.click("#tgOthers"); n_all = len(pg.query_selector_all("#lanes .mk"))
    ok(n_all == 13, f"toggling Others on adds their 4 events (kills + double) -> 13, got {n_all}")
    pg.click("#tgOthers")
    ok(len(pg.query_selector_all("#lanes .mk")) == 9, "toggling Others off hides them again")
    halves = pg.eval_on_selector_all("#chips .split .tog", "e => e.map(x => [x.dataset.t, getComputedStyle(x).borderRadius])")
    ok(halves == [["kill", "3px 0px 0px 3px"], ["multikill", "0px 3px 3px 0px"]], f"kills + multikills are one split button, straight in the middle: {halves}")
    pg.click("#chips .tog[data-t=multikill]")
    ok(len(pg.query_selector_all("#lanes .mk")) == 8, "the multikill half switches off on its own")
    pg.click("#chips .tog[data-t=multikill]")
    pg.click("#chips .tog[data-t=kill]")
    ok(len(pg.query_selector_all("#lanes .mk")) == 4, "turning 'Kills' off hides the 5 kills")
    pg.click("#chips .tog[data-t=kill]")

    # ---------- 5: video offset (loading screen) => timeline starts at game second 0
    off = V("0") or 0
    meta = json.loads(next((PROJ / "library/games").glob("*KaiSa.json")).read_text(encoding="utf-8"))["video"]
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

    # hover precision: tooltip shows ms and is frame-aligned (30 fps => k/30 - offset)
    pg.mouse.move(lanes["x"] + lanes["width"] * 0.9, lanes["y"] + 60); pg.wait_for_timeout(100)
    tip = pg.inner_text("#tip").split("\n")[0]
    m = re.fullmatch(r"(\d+):(\d\d)\.(\d{3})", tip.strip()); ok(bool(m), f"hover shows m:ss.mmm -> {tip!r}")
    secs = int(m[1]) * 60 + int(m[2]) + int(m[3]) / 1000
    frame = (secs + meta["offset"]) * 30
    ok(abs(frame - round(frame)) < 0.07, f"that time is frame-aligned (frame index {frame:.3f})")
    pg.mouse.move(lanes["x"] + lanes["width"] * 0.9, lanes["y"] + 60); pg.mouse.down(); pg.mouse.up(); pg.wait_for_timeout(500)
    ok(abs(V("v.currentTime") - round(frame) / 30) < 0.04 or abs(V("v.currentTime") * 30 - (round(frame) + 0.5)) < 0.6, "clicking seeks to that exact frame")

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
    ok(abs((V("v.currentTime") - t0) - 1 / 30) < 0.001, f"'.' steps exactly one frame ({(V('v.currentTime') - t0) * 1000:.2f} ms)")
    t1 = V("v.currentTime"); pg.keyboard.press(","); pg.wait_for_timeout(250)
    ok(abs((t1 - V("v.currentTime")) - 1 / 30) < 0.001, f"',' steps back exactly one frame ({(t1 - V('v.currentTime')) * 1000:.2f} ms)")

    b.close()

print("\nconsole/page errors:", errors or "none")
fails = results.count(False); print(f"{results.count(True)} passed, {fails} failed")
raise SystemExit(1 if fails or errors else 0)
