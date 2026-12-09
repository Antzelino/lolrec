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
    ok(w1==w2 and x1==x2 and pg.inner_text("#btnMute")=="Unmute", f"Mute/Unmute keep the same size ({w1}/{w2}) and nothing shifts ({x1}/{x2})")
    pg.click("#btnMute")
    ok(pg.evaluate("[video.volume, video.muted, document.getElementById('vol').value]")==[1,False,"1"], "default: viewer volume is exactly 100% and unmuted")
    box=pg.locator("#vol").bounding_box(); y=box["y"]+box["height"]/2
    pg.mouse.move(box["x"]+box["width"]/2,y); pg.mouse.down(); pg.mouse.move(box["x"]-60,y,steps=5); pg.mouse.up()
    ok(pg.evaluate("video.volume")==0 and pg.evaluate("video.muted") and pg.evaluate("getComputedStyle(vol).getPropertyValue('--v').trim()")=="0", "dragging fully left gives exactly 0 (muted)")
    pg.screenshot(path=str(SHOTS / "ui_vol0.png"), clip={"x":box["x"]-150,"y":box["y"]-20,"width":400,"height":50})
    pg.mouse.move(box["x"]+5,y); pg.mouse.down(); pg.mouse.move(box["x"]+box["width"]+60,y,steps=5); pg.mouse.up()
    ok(pg.evaluate("video.volume")==1 and not pg.evaluate("video.muted"), "dragging fully right gives exactly 100% and unmutes")
    pg.screenshot(path=str(SHOTS / "ui_vol1.png"), clip={"x":box["x"]-150,"y":box["y"]-20,"width":400,"height":50})
    pg.screenshot(path=str(SHOTS / "ui_layout.png"))
    sb = pg.evaluate("['#mlist2', '#glist'].map(s => { const c = getComputedStyle(document.querySelector(s)); return [c.scrollbarWidth, c.scrollbarColor]; })")
    ok(all(w == "thin" and "rgba(0, 0, 0, 0)" in col for w, col in sb), f"Events and History use the thin dark scrollbar, no bright track: {sb}")
    b.close()
print(sum(res),"passed",res.count(False),"failed")

sys.exit(1 if False in res else 0)
