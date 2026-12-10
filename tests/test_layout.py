import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, PROJ, SHOTS, BASE, ffmpeg, fresh_project
FFMPEG = ffmpeg()
from playwright.sync_api import sync_playwright
res=[]
def ok(c,m): res.append(c); print(("PASS " if c else "FAIL ")+m)
with sync_playwright() as p:
    b=p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    for W,H in ((1500,1000),(1366,768),(1280,720)):
        pg=b.new_page(viewport={"width":W,"height":H}); errs=[]; pg.on("pageerror",lambda e:errs.append(str(e)))
        pg.goto(BASE + "/"); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length>5 && document.getElementById('video').readyState>=1"); pg.wait_for_timeout(300)
        m=pg.evaluate("""(() => { const r=s=>document.querySelector(s).getBoundingClientRect(), mn=document.getElementById('main');
          return {scroll: mn.scrollHeight - mn.clientHeight, evBottom: r('#evwrap').bottom, evH: r('#evwrap').height, stageH: r('#stage').height, stageBottom: r('#stage').bottom, trTop: r('#transport').top, trBottom: r('#transport').bottom, fTop: r('#filters').top, win: innerHeight, vw: r('#video').width, vh: r('#video').height}; })()""")
        ok(m["scroll"]<=0 and m["evBottom"]<=m["win"]+0.5, f"{W}x{H}: nothing goes past the window (main overflow {m['scroll']}, events bottom {m['evBottom']:.0f}/{m['win']})")
        ok(m["evH"]>=100 and m["stageH"]>=150, f"{W}x{H}: video {m['stageH']:.0f}px high, events {m['evH']:.0f}px high")
        ok(abs(m["trTop"]-m["stageBottom"])<12 and m["trBottom"]<=m["fTop"], f"{W}x{H}: Play/Mute/volume sit directly under the video")
        pg.close()
    pg=b.new_page(viewport={"width":1500,"height":1000}); pg.goto(BASE + "/"); pg.wait_for_function("document.getElementById('video').readyState>=1"); pg.wait_for_timeout(300)
    w1=pg.evaluate("document.getElementById('btnMute').getBoundingClientRect().width"); x1=pg.evaluate("document.getElementById('vol').getBoundingClientRect().left")
    pg.click("#btnMute"); pg.wait_for_timeout(100)
    w2=pg.evaluate("document.getElementById('btnMute').getBoundingClientRect().width"); x2=pg.evaluate("document.getElementById('vol').getBoundingClientRect().left")
    h1=pg.evaluate("document.getElementById('btnMute').getBoundingClientRect().height"); hp=pg.evaluate("document.getElementById('btnPlay').getBoundingClientRect().height")
    ok(w1==w2 and x1==x2 and pg.get_attribute("#btnMute","aria-label")=="Unmute" and pg.inner_text("#btnMute").strip()=="" and abs(w1-h1)<0.5 and abs(h1-hp)<0.5,
       f"Mute is a square icon button as tall as Play ({w1:.1f}x{h1:.1f}, Play {hp:.1f}), no text, same size muted or not"); ok(True, f"Mute/Unmute keep the same size ({w1}/{w2}) and nothing shifts ({x1}/{x2})")
    pg.click("#btnMute")
    # icons: one visible icon per button, the right one for the state; Play/Pause never changes size either
    ICON = """(id => [...document.querySelectorAll('#'+id+' svg.bi')].filter(s => getComputedStyle(s).display !== 'none' && getComputedStyle(s).visibility !== 'hidden')
                 .map(s => s.querySelector('use').getAttribute('href') + ':' + Math.round(s.getBoundingClientRect().width)))"""
    ok(pg.evaluate(f"{ICON}('btnMute')") == ["#i-sound:14"] and pg.evaluate(f"{ICON}('btnSettings')") == ["#i-gear:14"],
       f"with sound on, Mute shows the speaker with waves (icon = current state), Settings the gear: {pg.evaluate(f'{ICON}(\"btnMute\")')} {pg.evaluate(f'{ICON}(\"btnSettings\")')}")
    looks = pg.evaluate("""[...document.querySelectorAll('.icbtn svg.bi')].map(s => { const c = getComputedStyle(s);
               return c.backgroundColor + '|' + c.borderTopWidth; })""")
    ok(set(looks) == {"rgba(0, 0, 0, 0)|0px"}, f"button icons have no background or border of their own (they sit on the button's colour): {set(looks)}")
    pg.evaluate("video.pause()"); pg.wait_for_timeout(100)
    pw1 = pg.evaluate("document.getElementById('btnPlay').getBoundingClientRect().width"); i1 = pg.evaluate(f"{ICON}('btnPlay')"); t1 = pg.inner_text("#btnPlay")
    pg.click("#btnMute"); pg.wait_for_timeout(100); im = pg.evaluate(f"{ICON}('btnMute')")
    pg.screenshot(path=str(SHOTS / "layout_icons_paused_muted.png"), clip=pg.locator("#transport").bounding_box())
    pg.click("#btnMute")
    pg.evaluate("video.muted = true; video.play()"); pg.wait_for_timeout(300)
    pw2 = pg.evaluate("document.getElementById('btnPlay').getBoundingClientRect().width"); i2 = pg.evaluate(f"{ICON}('btnPlay')"); t2 = pg.inner_text("#btnPlay")
    pg.screenshot(path=str(SHOTS / "layout_icons_playing.png"), clip=pg.locator("#transport").bounding_box())
    pg.evaluate("video.pause(); video.muted = false"); pg.wait_for_timeout(100)
    ok(i1 == ["#i-play:12"] and t1 == "Play" and i2 == ["#i-pause:12"] and t2 == "Pause" and im == ["#i-muted:14"] and pw1 == pw2,
       f"icons follow the state (paused {i1} {t1!r}, playing {i2} {t2!r}, muted {im}) and Play/Pause keeps its width ({pw1}/{pw2})")
    pg.screenshot(path=str(SHOTS / "layout_icons_settings.png"), clip=pg.locator("#sidefoot").bounding_box())
    # Play and Settings: icon + word sit dead centre in the button, level with each other, same colour
    off = pg.evaluate("""['#btnPlay', '#btnSettings'].map(sel => { const b = document.querySelector(sel), r = e => e.getBoundingClientRect(),
        seen = [...b.querySelectorAll('svg.bi, .t')].filter(e => getComputedStyle(e).visibility !== 'hidden'), [i, t] = seen.map(r), o = r(b);
        return [Math.abs((i.left - o.left) - (o.right - t.right)), Math.abs((i.top + i.bottom) / 2 - (o.top + o.bottom) / 2),
                Math.abs((t.top + t.bottom) / 2 - (o.top + o.bottom) / 2), getComputedStyle(seen[1]).color === getComputedStyle(b).color]; })""")
    ok(all(x < 0.5 and iy < 0.5 and ty < 0.5 and same for x, iy, ty, same in off), f"Play and Settings: icon and word are centred and the word is not greyed: {off}")
    ok(pg.evaluate("[video.volume, video.muted, document.getElementById('vol').value]")==[1,False,"1"], "default: viewer volume is exactly 100% and unmuted")
    box=pg.locator("#vol").bounding_box(); y=box["y"]+box["height"]/2
    pg.mouse.move(box["x"]+box["width"]/2,y); pg.mouse.down(); pg.mouse.move(box["x"]-60,y,steps=5); pg.mouse.up()
    ok(pg.evaluate("video.volume")==0 and pg.evaluate("video.muted") and pg.evaluate("getComputedStyle(vol).getPropertyValue('--v').trim()")=="0", "dragging fully left gives exactly 0 (muted)")
    pg.screenshot(path=str(SHOTS / "ui_vol0.png"), clip={"x":box["x"]-150,"y":box["y"]-20,"width":400,"height":50})
    # Unmute after dragging to 0 brings back the volume you had before (button and M key)
    pg.mouse.move(box["x"]+5,y); pg.mouse.down(); pg.mouse.move(box["x"]+box["width"]*0.4,y,steps=5); pg.mouse.up()
    before = pg.evaluate("video.volume")
    pg.mouse.move(box["x"]+box["width"]/2,y); pg.mouse.down(); pg.mouse.move(box["x"]-60,y,steps=5); pg.mouse.up()
    ok(pg.evaluate("video.volume")==0 and pg.get_attribute("#btnMute","aria-label")=="Unmute" and pg.evaluate(f"{ICON}('btnMute')")==["#i-muted:14"], f"slider at 0 (was {before:.2f}) shows Unmute")
    pg.click("#btnMute")
    v = pg.evaluate("[video.volume, video.muted, +document.getElementById('vol').value]")
    ok(0.2 < before < 0.6 and abs(v[0]-before) < 0.01 and v[1] is False and abs(v[2]-before) < 0.01 and pg.get_attribute("#btnMute","aria-label")=="Mute" and pg.evaluate(f"{ICON}('btnMute')")==["#i-sound:14"],
       f"Unmute after dragging to 0 restores the previous volume {before:.2f}: {v}")
    pg.mouse.move(box["x"]+box["width"]/2,y); pg.mouse.down(); pg.mouse.move(box["x"]-60,y,steps=5); pg.mouse.up()
    pg.mouse.click(5, 5); pg.keyboard.press("m")
    ok(abs(pg.evaluate("video.volume")-before) < 0.01 and not pg.evaluate("video.muted"), "the M key does the same")
    pg.mouse.move(box["x"]+5,y); pg.mouse.down(); pg.mouse.move(box["x"]+box["width"]+60,y,steps=5); pg.mouse.up()
    ok(pg.evaluate("video.volume")==1 and not pg.evaluate("video.muted"), "dragging fully right gives exactly 100% and unmutes")
    pg.screenshot(path=str(SHOTS / "ui_vol1.png"), clip={"x":box["x"]-150,"y":box["y"]-20,"width":400,"height":50})
    pg.screenshot(path=str(SHOTS / "ui_layout.png"))
    sb = pg.evaluate("['#mlist2', '#glist'].map(s => { const c = getComputedStyle(document.querySelector(s)); return [c.scrollbarWidth, c.scrollbarColor]; })")
    ok(all(w == "thin" and "rgba(0, 0, 0, 0)" in col for w, col in sb), f"Events and History use the thin dark scrollbar, no bright track: {sb}")
    b.close()
print(sum(res),"passed",res.count(False),"failed")

sys.exit(1 if False in res else 0)
