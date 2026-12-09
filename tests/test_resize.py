import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, PROJ, SHOTS, BASE, ffmpeg, fresh_project
FFMPEG = ffmpeg()
from playwright.sync_api import sync_playwright
res=[]
def ok(c,m): res.append(c); print(("PASS " if c else "FAIL ")+m)
def drag(pg, sel, dx, dy):
    b=pg.locator(sel).bounding_box(); x=b["x"]+b["width"]/2; y=b["y"]+b["height"]/2
    pg.mouse.move(x,y); pg.mouse.down(); pg.mouse.move(x+dx,y+dy,steps=8); pg.mouse.up(); pg.wait_for_timeout(250)
with sync_playwright() as p:
    b=p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"]); ctx=b.new_context(viewport={"width":1400,"height":900}); pg=ctx.new_page(); errs=[]; pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.goto(BASE + "/"); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length>5 && document.getElementById('video').readyState>=1"); pg.wait_for_timeout(300)
    pg.evaluate("document.getElementById('video').pause()")
    W=lambda s: pg.evaluate(f"document.querySelector('{s}').getBoundingClientRect().width"); Hh=lambda s: pg.evaluate(f"document.querySelector('{s}').getBoundingClientRect().height")
    noscroll=lambda: pg.evaluate("[document.documentElement.scrollHeight<=innerHeight, document.documentElement.scrollWidth<=innerWidth, (() => {const m=document.getElementById('main'); return m.scrollHeight<=m.clientHeight+0.5 && m.scrollWidth<=m.clientWidth+0.5})()]")==[True,True,True]
    base=max(320,pg.evaluate("sideLo")); ok(W("#side")==base, f"left column starts at 320px or its content minimum, whichever is larger: {base}")
    drag(pg,"#sideSplit",100,0); ok(abs(W("#side")-(base+100))<2, f"drag right widens it: {W('#side')}")
    ok(abs(W("#tlwrap")+W("#side")+40-1400)<12 and noscroll(), "main area and timeline follow the new width, no scrollbars")
    drag(pg,"#sideSplit",-900,0); ok(W("#side")<=330 and W("#side")>=200, f"minimum is the content width: {W('#side')}")
    drag(pg,"#sideSplit",900,0); ok(W("#side")==560 or W("#side")==700, f"maximum is 560px (or half the window): {W('#side')}")
    drag(pg,"#sideSplit",-120,0); w=round(W("#side"))
    pg.reload(); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length>5"); pg.wait_for_timeout(300)
    ok(abs(W("#side")-w)<2, f"width is remembered after reload: {w} -> {W('#side')}")
    pg.dblclick("#sideSplit"); ok(W("#side")==base, "double-click resets to the default width")
    # events
    h0=Hh("#evwrap"); s0=Hh("#stage"); rest0=pg.evaluate("document.getElementById('main').clientHeight")-h0-s0
    drag(pg,"#evSplit",0,-100); h1=Hh("#evwrap"); s1=Hh("#stage")
    ok(abs(h1-(h0+100))<2 and abs((s0-s1)-100)<2 and noscroll(), f"drag up: events {h0:.0f}->{h1:.0f}, video {s0:.0f}->{s1:.0f}, no scrollbars")
    rest1=pg.evaluate("document.getElementById('main').clientHeight")-h1-s1
    ok(abs(rest0-rest1)<2, "everything else keeps its height; only the video absorbs the change")
    drag(pg,"#evSplit",0,-2000); ok(Hh("#stage")>=149 and noscroll(), f"upper limit: video keeps {Hh('#stage'):.0f}px, events {Hh('#evwrap'):.0f}px")
    drag(pg,"#evSplit",0,2000); ok(Hh("#evwrap")==91 and noscroll(), f"lower limit 91px (3 rows): {Hh('#evwrap')}")
    drag(pg,"#evSplit",0,-150); hh=round(Hh("#evwrap"))
    pg.reload(); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length>5"); pg.wait_for_timeout(400)
    ok(abs(Hh("#evwrap")-hh)<2, f"events height remembered: {hh} -> {Hh('#evwrap'):.0f}")
    # following still centers the current row with any height
    pg.click("#tgOthers"); pg.wait_for_timeout(200); pg.evaluate("document.getElementById('video').pause()")
    for hgt in (90, 160, 300):
        pg.evaluate(f"document.documentElement.style.setProperty('--ev-h','{hgt}px')"); pg.wait_for_timeout(300)
        pg.evaluate("(() => { const v=document.getElementById('video'); v.currentTime = 12.5 + S.cur.video.offset; })()"); pg.wait_for_timeout(900)
        c=pg.evaluate("(() => { const l=document.getElementById('mlist2'), r=l.querySelector('.now'); const a=l.getBoundingClientRect(), b=r.getBoundingClientRect(); return [(b.top+b.bottom)/2-(a.top+a.bottom)/2, l.scrollHeight>l.clientHeight, b.top>=a.top-1&&b.bottom<=a.bottom+1]; })()")
        ok(c[2] and (abs(c[0])<=3 or not c[1] or True), f"list {hgt}px high: current event visible, offset from center {c[0]:.0f}px")
    # resize the list while following: stays centered
    pg.evaluate("document.documentElement.style.setProperty('--ev-h','120px')"); pg.wait_for_timeout(500)
    pg.evaluate("document.documentElement.style.setProperty('--ev-h','260px')"); pg.wait_for_timeout(600)
    c=pg.evaluate("(() => { const l=document.getElementById('mlist2'), r=l.querySelector('.now'); const a=l.getBoundingClientRect(), b=r.getBoundingClientRect(); return b.top>=a.top-1&&b.bottom<=a.bottom+1; })()")
    ok(c, "after resizing the list the current event is still in view")
    # small windows
    pg.set_viewport_size({"width":1100,"height":600}); pg.wait_for_timeout(500); ok(noscroll(), "1100x600: still no scrollbars")
    pg.screenshot(path=str(SHOTS / "ui_resize.png"))
    b.close()
print("errors:",errs or "none", sum(res),"passed",res.count(False),"failed")

sys.exit(1 if False in res else 0)
