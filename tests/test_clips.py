"""Clip export in the browser: range from an event, balanced quality, frame accuracy, "fit under N MB", the Clips tab.
(Split off test_ui.py so it runs side by side with it.)"""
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
    ok("aac" in r and "h264" in r, "the small clip still has video + audio" + ("" if ("aac" in r and "h264" in r) else " :: " + r[-600:]))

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
    b.close()

print("\nconsole/page errors:", errors or "none")
fails = results.count(False); print(f"{results.count(True)} passed, {fails} failed")
raise SystemExit(1 if fails or errors else 0)
