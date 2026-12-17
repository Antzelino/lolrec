import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SHOTS, BASE, ffmpeg
FFMPEG = ffmpeg()
from playwright.sync_api import sync_playwright
from web import settle, until, watch
res=[]
def ok(c,m): res.append(c); print(("PASS " if c else "FAIL ")+m)
with sync_playwright() as p:
    b=p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"]); pg=watch(b.new_page(viewport={"width":1500,"height":1000}))
    errs=[]; pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.goto(BASE + "/"); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length>5 && document.getElementById('video').readyState>=1")
    pg.evaluate("document.getElementById('video').pause()")
    # the playhead, the highlighted event and the clock follow the video at every frame only while it plays (or jumps, or
    # is dragged): drawn at every frame all the time, the window cost ~1.5% of a processor core just being on screen
    pg.evaluate("""(() => { window.__frames = 0; const raf = window.requestAnimationFrame.bind(window);
      window.requestAnimationFrame = cb => { if (cb === tick) window.__frames++; return raf(cb); }; })()""")
    settle(pg)
    idle = pg.evaluate("(async () => { const n = window.__frames; await new Promise(r => setTimeout(r, 1000)); return window.__frames - n; })()")
    playing = pg.evaluate("""(async () => { const v = document.getElementById('video'); v.muted = true; await v.play();
      const n = window.__frames; await new Promise(r => setTimeout(r, 500)); v.pause(); return window.__frames - n; })()""")
    settle(pg)
    ok(idle == 0 and playing > 0, f"while nothing moves, no frame is drawn for the playhead ({idle} in 1 s); while the video plays, every one is ({playing} in 0.5 s)")
    def seekg(g): pg.evaluate(f"(() => {{ const v=document.getElementById('video'); v.currentTime = {g} + S.cur.video.offset + 0.01; }})()"); settle(pg)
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
    row=pg.locator("#mlist2 .mrow:has-text('Zed killed you')"); row.click(); settle(pg)
    n=now(); ok(len(n)==1 and "Zed killed you" in n[0], f"clicking an event highlights it (not the previous one) during the 3 s lead-in: {n}")
    # pressing a marker on the timeline again: while the button is down, the time under the pointer is not where the video
    # is (a quadra kill's bar is long), so the list used to scroll to whatever is under the pointer and back
    pg.evaluate("video.muted = true"); pg.mouse.move(700,300)
    pos=pg.evaluate("""(() => { const k = S.hits.findIndex(h => h.m.label === 'Zed killed you'), h = S.hits[k];
      const r = document.querySelector(`#lanes [data-k='${k}']`).getBoundingClientRect(), L = document.getElementById('lanes').getBoundingClientRect();
      const x = (13.6 - S.v0) / (S.v1 - S.v0) * L.width; h.x1 = x + 2;     // as long as a multikill's bar: over later events
      return [L.left + x, r.top + 5]; })()""")
    pg.mouse.click(*pos); settle(pg); pg.evaluate("video.pause()"); settle(pg)
    was=pg.evaluate("S.activeIdx"); n=now()
    ok(len(n)==1 and "Zed killed you" in n[0], f"clicking a marker on the timeline highlights its event: {n}")
    pg.evaluate("""(() => { window.__seen = new Set(); window.__look = true;
      (function f() { window.__seen.add(S.activeIdx); if (window.__look) requestAnimationFrame(f); })(); })()""")
    pg.mouse.move(*pos); pg.mouse.down(); pg.evaluate("new Promise(r => { let n = 8; (function f() { --n ? requestAnimationFrame(f) : r(); })(); })")
    pg.mouse.up(); settle(pg)
    seen=pg.evaluate("window.__look = false, [...window.__seen]"); pg.evaluate("video.pause()"); settle(pg)
    ok(seen==[was], f"clicking the same marker again: the list stays on that event the whole time (rows it followed: {seen}, expected [{was}])")
    # scroll behaviour on a long list: shrink container to force scrolling
    pg.evaluate("document.getElementById('evwrap').style.cssText='flex:none;height:100px;min-height:0'"); pg.click("#tgOthers"); settle(pg)
    seekg(1.0); seekg(12.5); settle(pg)
    r=pg.evaluate("(() => { const l=document.getElementById('mlist2'), w=l.querySelector('.now'); const a=l.getBoundingClientRect(), b=w.getBoundingClientRect(); return [b.top>=a.top-1 && b.bottom<=a.bottom+1, Math.round(window.scrollY)]; })()")
    ok(r[0], "the highlighted row is scrolled into view inside the list (page itself does not scroll)")
    pg.mouse.move(*[ (pg.locator('#mlist2').bounding_box()[k]+d) for k,d in (("x",50),("y",20))]); settle(pg)
    top0=pg.evaluate("document.getElementById('mlist2').scrollTop"); seekg(2.5); settle(pg)
    ok(pg.evaluate("document.getElementById('mlist2').scrollTop")==top0, "while the pointer is over the list it does not scroll away from you")
    pg.mouse.wheel(0,400); pg.mouse.move(700,300); settle(pg)
    ok(pg.is_visible("#btnFollow") and pg.evaluate("document.getElementById('btnFollow').className.includes('top')") , "after you scroll away, a 'Follow video' button appears at the TOP (current event is above): " + pg.inner_text("#btnFollow"))
    bb=pg.locator("#btnFollow").bounding_box(); lb=pg.locator("#mlist2").bounding_box()
    ok(abs((bb["x"]+bb["width"]/2)-(lb["x"]+lb["width"]/2))<3 and bb["y"]-lb["y"]<20, "and it floats centered over the list")
    # pointing at the button while the video plays, more than 6 s after the last scroll: the button belongs to the list, so it
    # stays put (it used to count as leaving the list: hidden, then the pointer was over the list again, shown, and so on)
    bb=pg.locator("#btnFollow").bounding_box(); pg.mouse.move(bb["x"]+bb["width"]/2, bb["y"]+bb["height"]/2); settle(pg)
    pg.evaluate("manualUntil = 0; video.muted = true; video.play()")
    flips=pg.evaluate("""new Promise(res => { const b=document.getElementById('btnFollow'); let last=b.hidden, n=0; const t0=performance.now();
      (function tick() { if (b.hidden!==last) { n++; last=b.hidden; } if (performance.now()-t0<1500) requestAnimationFrame(tick); else res([n, b.hidden]); })(); })""")
    ok(flips==[0, False], f"pointing at 'Follow video' while the video plays: it stays shown, no flicker ({flips[0]} changes in 1.5 s)")
    # a human click: pressed on the words, held a few frames (the label was redrawn every frame, so the pressed word was gone
    # by the time the button was let go and the browser dropped the click: it only worked when pressed beside the words)
    pg.evaluate("window.__fol = 0; document.getElementById('btnFollow').addEventListener('click', () => window.__fol++)")
    tb=pg.locator("#btnFollow .t").bounding_box(); pg.mouse.move(tb["x"]+tb["width"]/2, tb["y"]+tb["height"]/2)
    pg.mouse.down(); pg.evaluate("new Promise(r => setTimeout(r, 150))"); pg.mouse.up()
    pg.evaluate("video.pause()"); settle(pg)
    ok(pg.evaluate("window.__fol") == 1 and pg.is_hidden("#btnFollow"), f"Follow video works when pressed on its words and held like a person does ({pg.evaluate('window.__fol')} clicks)")
    # before the first event and after the last one the list follows too: to its top / its end, with the button when you
    # scrolled elsewhere (nothing is highlighted before the first event)
    LST="(() => { const l=document.getElementById('mlist2'); return [Math.round(l.scrollTop), Math.round(l.scrollHeight-l.clientHeight)]; })()"
    atTop="document.getElementById('mlist2').scrollTop < 1"
    atEnd="(() => { const l=document.getElementById('mlist2'); return l.scrollTop + l.clientHeight >= l.scrollHeight - 1; })()"
    def scrolled(dy):   # scroll the list by hand, then take the pointer off it
        lb=pg.locator("#mlist2").bounding_box(); pg.mouse.move(lb["x"]+50, lb["y"]+20); pg.mouse.wheel(0, dy); pg.mouse.move(700,300); settle(pg)
    pg.mouse.move(700,300)
    first, last, vend = pg.evaluate("[S.shown[0].t, S.shown[S.shown.length-1].t, video.duration - S.cur.video.offset]")
    pg.evaluate("manualUntil = 0"); seekg(max(0.05, first - 0.5)); until(pg, atTop)
    ok(now()==[] and pg.evaluate(atTop), f"before the first event ({first:.1f} s) the list follows to its top, nothing highlighted: {pg.evaluate(LST)}")
    scrolled(400)
    ok(pg.is_visible("#btnFollow") and "top" in pg.get_attribute("#btnFollow", "class") and "↑" in pg.inner_text("#btnFollow"),
       f"scrolled away before the first event: '↑ Follow video' at the top ({pg.evaluate(LST)})")
    pg.click("#btnFollow"); until(pg, atTop); ok(pg.is_hidden("#btnFollow") and now()==[], "and it takes you back to the top (no event is played or highlighted)")
    ok(vend > last + 0.3, f"(the test video goes on after the last event: {last:.1f} s < {vend:.1f} s)")
    seekg(min(last + 1, vend - 0.2)); until(pg, atEnd)
    ok(pg.evaluate(atEnd), f"after the last event the list follows to its end: {pg.evaluate(LST)}")
    scrolled(-400)
    ok(pg.is_visible("#btnFollow") and "bottom" in pg.get_attribute("#btnFollow", "class") and "↓" in pg.inner_text("#btnFollow"),
       f"scrolled away after the last event: '↓ Follow video' at the bottom ({pg.evaluate(LST)})")
    pg.click("#btnFollow"); until(pg, atEnd); ok(pg.is_hidden("#btnFollow"), "and it takes you to the end of the list")
    pg.screenshot(path=str(SHOTS / "ui_follow.png"))
    # a short fade at the top / bottom edge while there are more events that way (and none over the scrollbar)
    pg.mouse.move(700,300)
    FADE="""(() => { const w=document.getElementById('evwrap'), l=document.getElementById('mlist2'), f=p=>{ const c=getComputedStyle(w,p); return c.opacity==='1' ? Math.round(parseFloat(c.height)) : 0; };
      return {up: f('::before'), down: f('::after'), gut: getComputedStyle(w,'::after').right, bar: (l.offsetWidth-l.clientWidth)+'px'}; })()"""
    REST="""new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => { const w=document.getElementById('evwrap');
      done(!w.getAnimations({subtree: true}).length && ['::before','::after'].every(p => ['0','1'].includes(getComputedStyle(w,p).opacity))); })))"""   # (the fade comes and goes in 0.15 s, and starts a frame after what causes it)
    def fades(top):
        pg.evaluate(f"document.getElementById('mlist2').scrollTo({{top: {top}, behavior: 'instant'}})"); settle(pg); until(pg, REST)
        return pg.evaluate(FADE)
    f0=fades(0); fm=fades(60); fe=fades(100000)
    ok((f0["up"],f0["down"])==(0,8) and (fm["up"],fm["down"])==(8,8) and (fe["up"],fe["down"])==(8,0),
       f"fades: at the top only below ({f0}), in the middle both ({fm}), at the end only above ({fe}); 8px")
    ok(f0["gut"]==f0["bar"], f"the fade stops at the scrollbar ({f0['gut']} = the scrollbar's room {f0['bar']})")
    fades(60); pg.screenshot(path=str(SHOTS / "ui_fades.png"), clip=pg.locator("#evcol").bounding_box())
    pg.evaluate("document.getElementById('evwrap').style.cssText=''"); pg.click("#tgOthers"); settle(pg); until(pg, REST)
    fs=pg.evaluate(FADE); ok((fs["up"],fs["down"])==(0,0), f"a list that fits has no fade: {fs}")
    # the same fade in the History and Clips lists (the panel squeezed so that even a single row has to scroll)
    pg.evaluate("refreshLists = async () => {}")   # (the page's 10 s refresh would take the added rows away again)
    for tab, panel, lst in (("games","p-games","glist"), ("clips","p-clips","clist")):
        pg.click(f"#tabs [data-tab={tab}]"); pg.mouse.move(700,300)
        pg.wait_for_function(f"document.querySelector('#{lst} .item')")
        def side(top=None):
            if top is not None: pg.evaluate(f"document.getElementById('{lst}').scrollTo({{top: {top}, behavior: 'instant'}})")
            settle(pg); until(pg, REST.replace("evwrap", panel))
            return pg.evaluate(FADE.replace("evwrap", panel).replace("mlist2", lst))
        pg.evaluate(f"document.getElementById('{panel}').style.cssText='flex:none;height:24px'")
        f0=side(0); fm=side(6); fe=side(100000)
        ok((f0["up"],f0["down"])==(0,8) and (fm["up"],fm["down"])==(8,8) and (fe["up"],fe["down"])==(8,0),
           f"{tab}: the same fades as Events ({f0}, {fm}, {fe})")
        ok(f0["gut"]==f0["bar"], f"{tab}: the fade stops at the scrollbar ({f0['gut']} = {f0['bar']})")
        pg.evaluate(f"document.getElementById('{panel}').style.cssText=''")
        pg.evaluate(f"(() => {{ const l=document.getElementById('{lst}'), r=l.firstElementChild; for (let i=0;i<20;i++) l.appendChild(r.cloneNode(true)); }})()")
        f=side(30); ok((f["up"],f["down"])==(8,8), f"{tab}: a list filled anew gets its fade by itself ({f})")
        pg.screenshot(path=str(SHOTS / f"ui_fades_{tab}.png"), clip=pg.locator("#side").bounding_box())
        pg.evaluate(f"document.getElementById('{lst}').replaceChildren(document.getElementById('{lst}').firstElementChild)")
        f=side(0); ok((f["up"],f["down"])==(0,0), f"{tab}: a list that fits has no fade ({f})")
    b.close()
print("errors:",errs or "none", sum(res),"passed",res.count(False),"failed")

sys.exit(1 if False in res else 0)
