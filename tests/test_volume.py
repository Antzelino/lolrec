"""Volume controls under stress: things a user "shouldn't" do, and the mouse wheel over the slider.
After every scenario the state must be consistent: the slider shows what you hear, the button says Unmute exactly
when it is silent, the saved prefs match, and the page threw no errors."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SHOTS, BASE
from playwright.sync_api import sync_playwright

res = []
def ok(c, m): res.append(bool(c)); print(("PASS " if c else "FAIL ") + m)

STATE = """(() => { const v = document.getElementById('video'), s = document.getElementById('vol');
  const p = JSON.parse(localStorage.getItem('lolrec.prefs') || '{}');
  return {vol: v.volume, muted: v.muted, slider: +s.value, btn: document.getElementById('btnMute').getAttribute('aria-label'),
          pVol: p.volume, pMuted: p.muted, pLast: p.lastVolume, scrollY: window.scrollY,
          mainScroll: document.getElementById('main').scrollTop}; })()"""

with sync_playwright() as p:
    b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    pg = b.new_page(viewport={"width": 1500, "height": 1000}); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(BASE + "/"); pg.wait_for_function("document.getElementById('video').readyState >= 1"); pg.wait_for_timeout(300)
    box = pg.locator("#vol").bounding_box(); y = box["y"] + box["height"] / 2
    X = lambda f: box["x"] + 4 + 7 + (box["width"] - 8 - 14) * f   # slider position for a volume fraction (4px padding, 14px thumb)
    st = lambda: pg.evaluate(STATE)

    def consistent(label):
        s = st()
        silent = s["muted"] or s["vol"] == 0
        good = (abs(s["slider"] - (0 if s["muted"] else s["vol"])) < 0.011 and (s["btn"] == "Unmute") == silent
                and abs((s["pVol"] if s["pVol"] is not None else -1) - s["vol"]) < 0.011 and bool(s["pMuted"]) == s["muted"]
                and 0 <= s["vol"] <= 1 and not errs)
        ok(good, f"{label}: state is consistent {s} {errs[-1:] if errs else ''}")
        return s

    def drag(f0, f1, steps=6):
        pg.mouse.move(X(f0), y); pg.mouse.down(); pg.mouse.move(X(f1), y, steps=steps); pg.mouse.up()

    def set_vol(f):          # a normal, completed drag to fraction f
        drag(0.5, f); pg.mouse.click(5, 5); pg.wait_for_timeout(50)

    # 1. pressing M in the middle of a drag
    set_vol(0.6)
    pg.mouse.move(X(0.6), y); pg.mouse.down(); pg.mouse.move(X(0.4), y, steps=3)
    pg.keyboard.press("m"); muted_mid = pg.evaluate("document.getElementById('video').muted")
    pg.mouse.move(X(0.3), y, steps=3); pg.mouse.up(); pg.mouse.click(5, 5)
    ok(muted_mid, "M works even while dragging the slider (it mutes)")
    consistent("M during a drag")

    # 2. slider to 0 with the keyboard (Home), then Unmute brings back the earlier volume
    set_vol(0.5); before = st()["vol"]
    pg.locator("#vol").focus(); pg.keyboard.press("Home"); pg.wait_for_timeout(50)
    s = consistent("keyboard Home on the slider")
    ok(s["vol"] == 0 and s["btn"] == "Unmute", "Home puts the slider at 0 and shows Unmute")
    pg.click("#btnMute"); s = consistent("Unmute after keyboard to 0")
    ok(abs(s["vol"] - before) < 0.011, f"Unmute after the keyboard took it to 0 restores {before:.2f} (got {s['vol']:.2f})")
    pg.mouse.click(5, 5)

    # 3. reload while at 0, then Unmute
    set_vol(0.45); before = st()["vol"]
    drag(0.45, -0.2); pg.mouse.click(5, 5)
    pg.reload(); pg.wait_for_function("document.getElementById('video').readyState >= 1"); pg.wait_for_timeout(300)
    s = consistent("after reload at 0")
    ok(s["vol"] == 0 and s["btn"] == "Unmute", "after a reload it is still at 0 / Unmute")
    pg.click("#btnMute"); s = consistent("Unmute after reload")
    ok(abs(s["vol"] - before) < 0.011, f"the remembered volume survives a reload ({before:.2f} -> {s['vol']:.2f})")

    # 4. hammering Mute and M
    set_vol(0.7); before = st()["vol"]
    for i in range(9):
        pg.click("#btnMute") if i % 2 else pg.keyboard.press("m")
    s = consistent("9 rapid Mute/M toggles")
    ok(s["muted"] and abs(s["vol"] - before) < 0.011, "an odd number of toggles ends muted, volume unchanged")
    pg.click("#btnMute"); s = consistent("unmute after hammering")
    ok(not s["muted"] and abs(s["vol"] - before) < 0.011, "and unmuting gives the same volume back")

    # 5. broken saved settings must not break the player
    for bad in ({"volume": "abc"}, {"volume": 5}, {"volume": -1}, {"volume": None, "muted": "yes"}, {"volume": 0, "muted": False, "lastVolume": "x"}):
        pg.evaluate("v => { const p = JSON.parse(localStorage.getItem('lolrec.prefs') || '{}'); localStorage.setItem('lolrec.prefs', JSON.stringify(Object.assign(p, v))); }", bad)
        errs.clear(); pg.reload(); pg.wait_for_function("document.getElementById('video').readyState >= 1"); pg.wait_for_timeout(200)
        consistent(f"saved prefs {json.dumps(bad)}")
        pg.click("#btnMute"); pg.click("#btnMute") if st()["btn"] == "Unmute" else None
        s = consistent(f"Mute/Unmute with saved prefs {json.dumps(bad)}")
        ok(not s["muted"] and s["vol"] > 0, f"…and the player can still be made audible ({s['vol']:.2f})")
    set_vol(0.5)

    # 5b. clicking the knob without moving it must not leave the slider focused (no lingering gold outline)
    set_vol(0.5); kx = X(st()["vol"])
    pg.mouse.move(kx, y); pg.mouse.down(); held = pg.evaluate("document.activeElement.id"); pg.mouse.up(); pg.wait_for_timeout(100)
    ok(held == "vol" and pg.evaluate("document.activeElement.id") != "vol", "a click on the knob alone does not leave the slider focused")
    pg.mouse.move(X(0.2), y); pg.mouse.down(); pg.mouse.up(); pg.wait_for_timeout(100)
    ok(pg.evaluate("document.activeElement.id") != "vol", "a click on the track does not leave it focused either")
    pg.mouse.move(kx, y); pg.mouse.down(); pg.mouse.up(); pg.keyboard.press(" "); pg.wait_for_timeout(100)
    ok(pg.evaluate("document.activeElement.id") != "vol", "...also when Space is pressed afterwards")
    pg.keyboard.press(" ")
    # 6. mouse wheel over the slider
    pg.mouse.move(X(0.5), y); pg.wait_for_timeout(150)
    hovered = pg.evaluate("getComputedStyle(document.getElementById('vol')).backgroundColor")
    pg.screenshot(path=str(SHOTS / "ui_vol_hover.png"), clip={"x": box["x"] - 150, "y": box["y"] - 20, "width": 400, "height": 50})
    pg.mouse.move(5, 5); pg.wait_for_timeout(150)
    idle = pg.evaluate("getComputedStyle(document.getElementById('vol')).backgroundColor")
    pg.screenshot(path=str(SHOTS / "ui_vol_idle.png"), clip={"x": box["x"] - 150, "y": box["y"] - 20, "width": 400, "height": 50})
    ok(hovered != idle, f"hovering the slider highlights it ({idle} -> {hovered})")
    set_vol(0.5); v0 = st()["vol"]
    pg.mouse.move(X(0.5), y); pg.mouse.wheel(0, -100); pg.wait_for_timeout(80)
    s = consistent("wheel up"); ok(abs(s["vol"] - (v0 + 0.05)) < 0.011, f"wheel up = 5% louder ({v0:.2f} -> {s['vol']:.2f})")
    pg.mouse.wheel(0, 100); pg.mouse.wheel(0, 100); pg.wait_for_timeout(80)
    s = consistent("wheel down"); ok(abs(s["vol"] - (v0 - 0.05)) < 0.011, f"wheel down = 5% quieter (-> {s['vol']:.2f})")
    ok(s["scrollY"] == 0 and s["mainScroll"] == 0, "the wheel over the slider does not scroll the page")
    for _ in range(30): pg.mouse.wheel(0, -100)
    pg.wait_for_timeout(80); s = consistent("wheel far up"); ok(s["vol"] == 1, "wheel up stops at 100%")
    set_vol(0.3); v0 = st()["vol"]; pg.mouse.move(X(0.3), y)
    for _ in range(30): pg.mouse.wheel(0, 100)
    pg.wait_for_timeout(80); s = consistent("wheel far down"); ok(s["vol"] == 0 and s["btn"] == "Unmute", "wheel down stops at 0 and shows Unmute")
    pg.click("#btnMute"); s = consistent("Unmute after wheel to 0")
    ok(abs(s["vol"] - v0) < 0.011, f"Unmute after wheeling to 0 restores {v0:.2f} (got {s['vol']:.2f})")
    pg.keyboard.press("m"); pg.mouse.move(X(0.5), y); pg.mouse.wheel(0, -100); pg.wait_for_timeout(80)
    s = consistent("wheel up while muted"); ok(not s["muted"] and s["vol"] > 0, "wheel up while muted unmutes")
    zoom0 = pg.evaluate("[S.v0, S.v1]"); pg.mouse.move(X(0.5), y); pg.mouse.wheel(0, -100); pg.wait_for_timeout(80)
    ok(pg.evaluate("[S.v0, S.v1]") == zoom0, "the wheel on the slider does not zoom the timeline")
    ok(not errs, f"no page errors: {errs}")
    b.close()
print(sum(res), "passed", res.count(False), "failed")
sys.exit(1 if False in res else 0)
