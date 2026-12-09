import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, PROJ, SHOTS, BASE, ffmpeg, fresh_project
FFMPEG = ffmpeg()
import json, re
from playwright.sync_api import sync_playwright
res=[]
def ok(c,m): res.append(c); print(("PASS " if c else "FAIL ")+m)
with sync_playwright() as p:
    b=p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"]); pg=b.new_page(viewport={"width":1500,"height":1000})
    errs=[]; pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.goto(BASE + "/"); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length>5 && document.getElementById('video').readyState>=1")
    pg.evaluate("document.getElementById('video').pause()")
    def seekg(g): pg.evaluate(f"(() => {{ const v=document.getElementById('video'); v.currentTime = {g} + S.cur.video.offset + 0.01; }})()"); pg.wait_for_timeout(300)
    now=lambda: pg.eval_on_selector_all("#mlist2 .mrow.now", "e=>e.map(x=>x.innerText.replace(/\\s+/g,' '))")
    seekg(0.5); ok(now()==[], "before the first event nothing is highlighted")
    seekg(8.5); n=now(); ok(len(n)==1 and "Zed killed you" in n[0], f"at game 8.5s the death at 8.0 is highlighted: {n}")
    seekg(9.5); n=now(); ok(len(n)==1 and "Assist" in n[0], f"at 9.5s the assist: {n}")
    seekg(13.5); n=now(); ok("Red Brambleback" in n[0], f"at 13.5s: {n}")
    ok(pg.is_visible("#mlist2 .mrow.now .cut"), "the highlighted row always shows its Clip button")
    # C clips the highlighted event
    pg.keyboard.press("c"); pg.wait_for_selector("#clipPanel:not([hidden])")
    A=pg.input_value("#cpA"); ok(A=="0:05.007" or A.startswith("0:0"), f"C opens a clip around the highlighted event: {A} -> {pg.input_value('#cpB')}")
    pg.click("#cpClose")
    # click row -> that row is the highlighted one while the lead-in plays
    row=pg.locator("#mlist2 .mrow:has-text('Zed killed you')"); row.click(); pg.wait_for_timeout(500)
    n=now(); ok(len(n)==1 and "Zed killed you" in n[0], f"clicking an event highlights it (not the previous one) during the 3 s lead-in: {n}")
    # scroll behaviour on a long list: shrink container to force scrolling
    pg.evaluate("document.getElementById('evwrap').style.cssText='flex:none;height:100px;min-height:0'"); pg.click("#tgOthers"); pg.wait_for_timeout(300)
    seekg(1.0); seekg(12.5); pg.wait_for_timeout(900)
    r=pg.evaluate("(() => { const l=document.getElementById('mlist2'), w=l.querySelector('.now'); const a=l.getBoundingClientRect(), b=w.getBoundingClientRect(); return [b.top>=a.top-1 && b.bottom<=a.bottom+1, Math.round(window.scrollY)]; })()")
    ok(r[0], "the highlighted row is scrolled into view inside the list (page itself does not scroll)")
    pg.mouse.move(*[ (pg.locator('#mlist2').bounding_box()[k]+d) for k,d in (("x",50),("y",20))]); pg.wait_for_timeout(100)
    top0=pg.evaluate("document.getElementById('mlist2').scrollTop"); seekg(2.5); pg.wait_for_timeout(800)
    ok(pg.evaluate("document.getElementById('mlist2').scrollTop")==top0, "while the pointer is over the list it does not scroll away from you")
    pg.mouse.wheel(0,400); pg.mouse.move(700,300); pg.wait_for_timeout(300)
    ok(pg.is_visible("#btnFollow") and pg.evaluate("document.getElementById('btnFollow').className.includes('top')") , "after you scroll away, a 'Follow video' button appears at the TOP (current event is above): " + pg.inner_text("#btnFollow"))
    bb=pg.locator("#btnFollow").bounding_box(); lb=pg.locator("#mlist2").bounding_box()
    ok(abs((bb["x"]+bb["width"]/2)-(lb["x"]+lb["width"]/2))<3 and bb["y"]-lb["y"]<20, "and it floats centered over the list")
    pg.evaluate("document.getElementById('mlist2').scrollTop=0"); pg.wait_for_timeout(200)
    pg.evaluate("document.getElementById('mlist2').scrollTop=0")
    pg.click("#btnFollow"); pg.wait_for_timeout(700); ok(pg.is_hidden("#btnFollow"), "Follow video resumes following")
    pg.screenshot(path=str(SHOTS / "ui_follow.png"))
    # drag
    pg.click("#tabs [data-tab=clips]")
    b.close()
print("errors:",errs or "none", sum(res),"passed",res.count(False),"failed")

sys.exit(1 if False in res else 0)
