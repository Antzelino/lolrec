import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SHOTS, BASE, ffmpeg
FFMPEG = ffmpeg()
from playwright.sync_api import sync_playwright
from web import settle, watch
res=[]
MARGINS="""(() => { const r=s=>document.querySelector(s).getBoundingClientRect(), t=r('#tlwrap'), e=r('#evcol');
  return {top: Math.round(r('#gameHead').top), left: Math.round(t.left-r('#side').right), right: Math.round(innerWidth-Math.max(t.right,e.right)),
          bottom: Math.round(innerHeight-Math.max(t.bottom,e.bottom))}; })()"""
def ok(c,m): res.append(c); print(("PASS " if c else "FAIL ")+m)
def drag(pg, sel, dx, dy):
    b=pg.locator(sel).bounding_box(); x=b["x"]+b["width"]/2; y=b["y"]+b["height"]/2
    pg.mouse.move(x,y); pg.mouse.down(); pg.mouse.move(x+dx,y+dy,steps=3); pg.mouse.up(); settle(pg)
with sync_playwright() as p:
    b=p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"]); ctx=watch(b.new_context(viewport={"width":1400,"height":900})); pg=ctx.new_page(); errs=[]; pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.goto(BASE + "/"); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length>5 && document.getElementById('video').readyState>=1"); settle(pg)
    pg.evaluate("document.getElementById('video').pause()")
    W=lambda s: pg.evaluate(f"document.querySelector('{s}').getBoundingClientRect().width"); Hh=lambda s: pg.evaluate(f"document.querySelector('{s}').getBoundingClientRect().height")
    noscroll=lambda: pg.evaluate("[document.documentElement.scrollHeight<=innerHeight, document.documentElement.scrollWidth<=innerWidth, (() => {const m=document.getElementById('main'); return m.scrollHeight<=m.clientHeight+0.5 && m.scrollWidth<=m.clientWidth+0.5})()]")==[True,True,True]
    base=max(320,pg.evaluate("sideLo")); ok(W("#side")==base, f"left column starts at 320px or its content minimum, whichever is larger: {base}")
    drag(pg,"#sideSplit",100,0); ok(abs(W("#side")-(base+100))<2, f"drag right widens it: {W('#side')}")
    ok(abs(W("#tlwrap")+W("#side")+32-1400)<12 and noscroll(), "main area and timeline follow the new width, no scrollbars")
    drag(pg,"#sideSplit",-900,0); ok(W("#side")<=330 and W("#side")>=200, f"minimum is the content width: {W('#side')}")
    drag(pg,"#sideSplit",900,0); ok(W("#side")==560 or W("#side")==700, f"maximum is 560px (or half the window): {W('#side')}")
    drag(pg,"#sideSplit",-120,0); w=round(W("#side"))
    pg.reload(); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length>5"); settle(pg)
    ok(abs(W("#side")-w)<2, f"width is remembered after reload: {w} -> {W('#side')}")
    pg.dblclick("#sideSplit"); settle(pg); ok(W("#side")==base, "double-click resets to the default width")
    # events column beside the video: one width, dragged and remembered; the video takes what is left of the width
    ew=lambda: W("#evcol"); vw=lambda: W("#vidcol"); evW=lambda: pg.evaluate("JSON.parse(localStorage.getItem('lolrec.prefs')||'{}').evW")
    start=pg.evaluate("evStart"); lo=pg.evaluate("evLo"); e0=ew(); v0=vw()
    ok(abs(e0-start)<1 and evW() is None, f"before any drag the events column has its measured starting width ({start}px), nothing stored")
    ok(pg.evaluate("(() => { const r=s=>document.querySelector(s).getBoundingClientRect(); return r('#evcol').left>=r('#stage').right && Math.abs(r('#evcol').top-r('#stage').top)<1 && Math.abs(r('#evcol').bottom-r('#transport').bottom)<1 && r('#filters').top>=r('#evcol').bottom; })()"),
       "Events is a column right of the video, as tall as video + Play row; filters and timeline below both")
    other=lambda: [round(Hh(s)) for s in ("#gameHead","#filters","#tlwrap","#top")]; o0=other()
    drag(pg,"#evSplit",-100,0); e1=ew(); v1=vw()
    ok(abs(e1-(e0+100))<2 and abs((v0-v1)-100)<2 and noscroll(), f"drag left: events {e0:.0f}->{e1:.0f}, video {v0:.0f}->{v1:.0f}, no scrollbars")
    ok(other()==o0 and abs(evW()-e1)<1, f"nothing else changes size; the width is stored ({evW()})")
    drag(pg,"#evSplit",-3000,0); ok(abs(vw()-320)<1.5 and noscroll(), f"upper limit: the video keeps 320px ({vw():.0f}), events {ew():.0f}px")
    drag(pg,"#evSplit",3000,0); ok(abs(ew()-lo)<1 and noscroll(), f"lower limit = the measured minimum {lo}px: {ew():.0f}")
    drag(pg,"#evSplit",-80,0); ww=round(ew())
    pg.reload(); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length>5"); settle(pg)
    ok(abs(ew()-ww)<2, f"events width remembered: {ww} -> {ew():.0f}")
    below=lambda: pg.evaluate("document.getElementById('main').classList.contains('below')")
    ok(not below(), "1400x900: Events beside the video")
    pg.set_viewport_size({"width":1360,"height":900}); settle(pg)
    ok(not below() and abs(ew()-ww)<2 and noscroll(), f"a bit narrower: events keep their width, the video gives way ({ew():.0f}px, video {vw():.0f}px), no scrollbars")
    # tall windows (a portrait screen): beside the video the picture would be a strip with black bars, so Events go under
    # the timeline; the video is exactly as tall as its picture and Events take all the rest
    TALL="""(() => { const r=s=>document.querySelector(s).getBoundingClientRect(), v=document.getElementById('video'), m=document.getElementById('main');
      const st=r('#stage'), mb=m.getBoundingClientRect().bottom-parseFloat(getComputedStyle(m).paddingBottom);
      return {under: r('#evcol').top>=r('#tlwrap').bottom, order: r('#stage').bottom<=r('#transport').top+1 && r('#transport').bottom<=r('#filters').top,
              full: Math.abs(st.width-r('#tlwrap').width)<1, bars: Math.abs(st.height-st.width*v.videoHeight/v.videoWidth), fill: Math.abs(r('#evcol').bottom-mb),
              handle: getComputedStyle(document.getElementById('evSplit')).display, rows: Math.floor(r('#mlist2').height/30)}; })()"""
    for size in ((1100,1700),(1440,2400)):
        pg.set_viewport_size({"width":size[0],"height":size[1]}); settle(pg); t=pg.evaluate(TALL)
        ok(below() and t["under"] and t["order"] and t["full"] and t["handle"]=="none" and noscroll(),
           f"{size[0]}x{size[1]}: Events go under the timeline, the video is as wide as the timeline, no Events handle, no scrollbars ({t})")
        g=pg.evaluate(MARGINS); ok(set(g.values())=={16}, f"{size[0]}x{size[1]}: Events under the timeline: the same 16px margin on all four sides: {g}")
        ok(t["bars"]<1.5 and t["fill"]<1.5 and t["rows"]>=6, f"{size[0]}x{size[1]}: no black bars above/below the picture ({t['bars']:.1f}px off), Events fill the rest ({t['rows']} rows)")
    pg.screenshot(path=str(SHOTS / "ui_below.png"))
    pg.click("#mlist2 .mrow >> nth=2"); settle(pg); pg.hover("#mlist2 .mrow >> nth=2"); pg.click("#mlist2 .mrow >> nth=2 >> .cut"); settle(pg)
    ok(pg.is_visible("#clipPanel") and below() and noscroll() and pg.evaluate(TALL)["fill"]<1.5, "opening the clip panel leaves Events where they are")
    pg.click("#cpClose"); settle(pg)
    pg.set_viewport_size({"width":1400,"height":900}); settle(pg)
    ok(not below() and abs(ew()-ww)<2 and noscroll(), f"wide again: beside the video, at the chosen width {ew():.0f}")
    pg.hover("#mlist2 .mrow >> nth=2"); pg.click("#mlist2 .mrow >> nth=2 >> .cut"); settle(pg)
    ok(pg.is_visible("#clipPanel") and not below() and noscroll(), "opening the clip panel here leaves Events beside the video too")
    pg.click("#cpClose"); settle(pg)
    # dragging the window's edge slowly across the switch point: Events switch side once and stay there (before Dec 2026 the
    # hidden handle counted as 0px wide under the timeline and 14px beside the video, so near the switch every step flipped it)
    step=lambda Wd: (pg.set_viewport_size({"width":Wd,"height":1100}), pg.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"), below())[2]
    coarse=[(Wd, step(Wd)) for Wd in range(900, 1701, 25)]
    ws=next((Wd for Wd, b in coarse if not b), None)
    ok(coarse[0][1] and ws is not None, f"a 1100px high window: Events under the timeline at 900px wide, beside the video from about {ws}px")
    if ws:
        for name, rng in (("widened", range(ws-60, ws+61, 2)), ("narrowed", range(ws+60, ws-61, -2))):
            seq=[step(Wd) for Wd in rng]; flips=sum(1 for i in range(1,len(seq)) if seq[i]!=seq[i-1])
            ok(flips==1, f"{name} 2px at a time across that point: Events switch once and stay ({flips} switches)")
    for size, want in (((2560,1400),False),((1920,1040),False),((1366,700),False),((1440,2500),True),((1080,1850),True)):
        pg.set_viewport_size({"width":size[0],"height":size[1]}); settle(pg)
        ok(below()==want and noscroll(), f"{size[0]}x{size[1]} (a maximized window): Events {'under the timeline' if want else 'beside the video'}")
        if size==(2560,1400): pg.screenshot(path=str(SHOTS / "ui_wide.png"))
    pg.set_viewport_size({"width":1400,"height":900}); settle(pg)
    pg.focus("#evSplit"); pg.keyboard.press("ArrowLeft"); settle(pg); ok(abs(ew()-(ww+24))<2, "ArrowLeft on the handle widens it by 24px")
    pg.dblclick("#evSplit"); settle(pg); ok(abs(ew()-start)<1 and evW() is None, f"double-click: back to the starting width {ew():.0f}, nothing stored")
    # following still centers the current row whatever the window height
    pg.click("#tgOthers"); settle(pg); pg.evaluate("document.getElementById('video').pause()")
    for hgt in (520, 800, 1100):
        pg.set_viewport_size({"width":1400,"height":hgt}); settle(pg)
        pg.evaluate("(() => { const v=document.getElementById('video'); v.currentTime = 12.5 + S.cur.video.offset; })()"); settle(pg)
        c=pg.evaluate("(() => { const l=document.getElementById('mlist2'), r=l.querySelector('.now'); const a=l.getBoundingClientRect(), b=r.getBoundingClientRect(); return [(b.top+b.bottom)/2-(a.top+a.bottom)/2, l.scrollHeight>l.clientHeight, b.top>=a.top-1&&b.bottom<=a.bottom+1]; })()")
        ok(c[2] and noscroll(), f"window {hgt}px high: current event visible, offset from center {c[0]:.0f}px, no scrollbars")
    pg.set_viewport_size({"width":1400,"height":900}); settle(pg)
    # small windows
    pg.set_viewport_size({"width":1100,"height":600}); settle(pg); ok(noscroll(), "1100x600: still no scrollbars")
    pg.screenshot(path=str(SHOTS / "ui_resize.png"))
    b.close()
print("errors:",errs or "none", sum(res),"passed",res.count(False),"failed")

sys.exit(1 if False in res else 0)
