import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, SHOTS, BASE, ffmpeg
FFMPEG = ffmpeg()
import json, glob
from pathlib import Path
from playwright.sync_api import sync_playwright
from web import settle, watch
res=[]
def ok(c,m): res.append(c); print(("PASS " if c else "FAIL ")+m)
def drag(pg, sel, dx, dy):
    b=pg.locator(sel).bounding_box(); x=b["x"]+b["width"]/2; y=b["y"]+b["height"]/2
    pg.mouse.move(x,y); pg.mouse.down(); pg.mouse.move(x+dx,y+dy,steps=3); pg.mouse.up(); settle(pg)
W=lambda pg,s: pg.evaluate(f"document.querySelector('{s}').getBoundingClientRect().width")
CLIP_JS="""() => { const bad = [];
  const list = document.getElementById('glist'); if (list.scrollWidth > list.clientWidth) bad.push('list scrolls horizontally');
  for (const it of document.querySelectorAll('#glist .item.game')) {
    const r = it.querySelector('.r1'); if (r.scrollWidth > r.clientWidth + 0.5) bad.push('r1 overflows');
    const sb = it.querySelector('.r2 .sub'); if (sb.scrollWidth > sb.clientWidth + 0.5) bad.push('grey text truncated');
    const k = it.querySelector('.kda').getBoundingClientRect(), prev = [...it.querySelectorAll('.r1 > *')].filter(e => !e.classList.contains('kda')).pop().getBoundingClientRect();
    if (prev.right > k.left + 0.5) bad.push('score overlaps');
    const ir = it.getBoundingClientRect(); if (k.right > ir.right - 1) bad.push('score out of the row'); }
  const s = document.getElementById('side'); if (s.scrollWidth > s.clientWidth) bad.push('side scrolls');
  return bad; }"""
with sync_playwright() as p:
    b=p.chromium.launch(); pg=watch(b.new_page(viewport={"width":1400,"height":900})); errs=[]; pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.goto(BASE + "/"); pg.wait_for_selector("#glist .item.game"); settle(pg)
    drag(pg,"#sideSplit",-900,0); a=W(pg,"#side")
    ok(pg.evaluate(CLIP_JS)==[], f"normal content: at the minimum ({a:.0f}px) nothing is cut off, no horizontal scrollbar: {pg.evaluate(CLIP_JS)}")
    # exactness: one pixel narrower would cut something
    pg.evaluate(f"document.documentElement.style.setProperty('--side-w','{a-4}px')"); settle(pg)
    ok(pg.evaluate(CLIP_JS)!=[], "4px narrower than that WOULD cut something, so the minimum is as small as it can be")
    pg.evaluate("document.documentElement.style.removeProperty('--side-w')")
    # worst case: long champion, Lose, long multikill (x2), 3-digit score
    files=sorted(glob.glob(str(PROJ/"library"/"games"/"*.json")))
    f=[x for x in files if "KaiSa" in x][0]; g=json.loads(Path(f).read_text()); me=g["me"]["index"]
    g["players"][me]["champion"]="Nunu & Willump"; g["players"][me]["scores"]={"kills":888,"deaths":888,"assists":888}; g["result"]="Lose"
    g["markers"]=[m for m in g["markers"] if m["type"]!="multikill"]+[{"id":"x1","t":2,"tEnd":9,"tier":6,"type":"multikill","label":"Nunu & Willump: Penta Kill+","data":{}},{"id":"x2","t":20,"tEnd":29,"tier":6,"type":"multikill","label":"Nunu & Willump: Penta Kill+","data":{}}]
    Path(f).write_text(json.dumps(g))
    pg.reload(); pg.wait_for_selector("#glist .item.game"); settle(pg)
    row=pg.locator("#glist .item.game >> nth=0").inner_text(); print(" row:", row.replace("\n"," | "))
    drag(pg,"#sideSplit",-900,0); c=W(pg,"#side")
    ok(c>a+20, f"long content raises the minimum: {a:.0f}px -> {c:.0f}px")
    ok(pg.evaluate(CLIP_JS)==[], f"worst case at its minimum: nothing cut, score not covered: {pg.evaluate(CLIP_JS)}")
    pg.evaluate(f"document.documentElement.style.setProperty('--side-w','{c-4}px')"); settle(pg)
    ok(pg.evaluate(CLIP_JS)!=[], "and 4px narrower would cut or cover something")
    pg.screenshot(path=str(SHOTS / "ui_leftmin.png"), clip={"x":0,"y":0,"width":420,"height":260})
    # long grey text case: the mode string
    pg.evaluate("document.documentElement.style.removeProperty('--side-w')")
    g["players"][me]["champion"]="Ahri"; g["players"][me]["scores"]={"kills":1,"deaths":1,"assists":1}; g["result"]="Win"; g["markers"]=[m for m in g["markers"] if m["type"]!="multikill"]; g["gameMode"]="ARAM_WITH_A_VERY_LONG_MODE_NAME_FOR_TESTING"
    Path(f).write_text(json.dumps(g)); pg.reload(); pg.wait_for_selector("#glist .item.game"); settle(pg)
    drag(pg,"#sideSplit",-900,0); d=W(pg,"#side")
    ok(pg.evaluate(CLIP_JS)==[] and d>=300, f"long grey line sets the limit instead: {d:.0f}px, nothing truncated: {pg.evaluate(CLIP_JS)}")
    # clips tab / settings do not make a horizontal scrollbar either
    pg.click("#tabs [data-tab=clips]"); settle(pg)
    ok(pg.evaluate("(() => { const l = document.getElementById('clist'); return l.scrollWidth <= l.clientWidth; })()"), "Clips list: no horizontal scrollbar at the minimum width")
    # persisted width is clamped to the minimum on reload
    pg.evaluate("localStorage.setItem('lolrec.prefs', JSON.stringify({sideW: 100}))"); pg.reload(); pg.wait_for_selector("#glist .item.game"); settle(pg)
    ok(W(pg,"#side")>=d-1, f"a stored width below the minimum is raised to it: {W(pg,'#side'):.0f}")
    # --- chips order
    pg.click("#tabs [data-tab=games]")
    chips=pg.eval_on_selector_all("#chips .tog","e=>e.map(x=>x.textContent.replace(/[0-9\\s]+$/,'').trim())")
    ok(chips==["Kills","Deaths","Assists"], f"filter order follows K/D/A: {chips}")
    # --- events column at its minimum width: square, time, icons and the start of the text fit; the Clip button floats over
    #     the end of the text (never over the icons); the text is cut with "..." only at the right edge
    pg.click("#tgOthers"); pg.set_viewport_size({"width":1600,"height":900}); settle(pg)   # (wide enough for Events beside the video with this wide left column)
    drag(pg,"#evSplit",3000,0); ew=W(pg,"#evcol")
    ROWS="""() => { const l=document.getElementById('mlist2'), a=l.getBoundingClientRect(), right=a.left+l.clientWidth;
      return [...l.querySelectorAll('.mrow')].map(r => { const q=s=>r.querySelector(s).getBoundingClientRect(), lb=r.querySelector('.lb'), cut=q('.cut'), ic=q('.icons');
        return {n: r.querySelectorAll('.icons .ic').length, fixed: q('.sw').width>0 && q('.mt').right<=ic.left && ic.right<=lb.getBoundingClientRect().left+0.5,
                text: lb.getBoundingClientRect().width, cut: cut.left>=ic.right+4 && cut.right<=right+0.5 && cut.width>30,
                edge: Math.abs(lb.getBoundingClientRect().right-(r.getBoundingClientRect().right-10))<1, under: cut.left<lb.getBoundingClientRect().right,
                cutoff: lb.scrollWidth>lb.clientWidth+0.5, ell: getComputedStyle(lb).textOverflow, title: r.title===lb.textContent, tier: !!r.querySelector('.tier')}; }); }"""
    rows=pg.evaluate(ROWS)
    ok(all(r["fixed"] and r["cut"] and r["title"] and not r["tier"] for r in rows), f"at the minimum ({ew:.0f}px) every row keeps square, time and icons, a whole Clip button beside the icons, its full text as tooltip; no gold number")
    ok(all(r["edge"] and r["under"] for r in rows), "the text runs to the row's right edge (just before the scrollbar), under the Clip button")
    ok(pg.evaluate("getComputedStyle(document.querySelector('#mlist2 .mrow .cut')).boxShadow").endswith("-1px 0px 0px 0px"), "the text stops 1px before the Clip button's frame (the owner's choice)")
    ok(all(r["text"]>=30 for r in rows if r["n"]<=2), f"rows with one victim still show the start of their text: {[round(r['text']) for r in rows]}")
    ok(any(r["cutoff"] for r in rows) and all(r["ell"]=="ellipsis" for r in rows), "text that does not fit is cut off with '...'")
    ok(pg.evaluate("(() => { const l=document.getElementById('mlist2'); return l.scrollWidth<=l.clientWidth; })()"), "no sideways scrolling in the list")
    pg.hover("#mlist2 .mrow >> nth=1"); settle(pg)
    ok(pg.is_visible("#mlist2 .mrow >> nth=1 >> .cut") and pg.evaluate("getComputedStyle(document.querySelectorAll('#mlist2 .mrow')[1].querySelector('.cut')).visibility")=="visible", "hovering a row shows its Clip button")
    ok(pg.evaluate("document.querySelector('#lanes .mk.sp').textContent").isdigit(), "the timeline marker keeps its multikill number")
    pg.screenshot(path=str(SHOTS / "ui_evmin.png"), clip=pg.locator("#evcol").bounding_box())
    # at the starting width a typical row is not cut, and its Clip button sits beside its text, not on it
    pg.dblclick("#evSplit"); settle(pg)
    row=pg.locator("#mlist2 .mrow:has-text('You killed Ahri')"); row.hover(); settle(pg)
    r=row.evaluate("r => { const lb=r.querySelector('.lb'), c=r.querySelector('.cut').getBoundingClientRect(), rg=document.createRange(); rg.selectNodeContents(lb); return [lb.scrollWidth<=lb.clientWidth, rg.getBoundingClientRect().right<=c.left-6]; }")
    ok(r==[True,True], f"starting width: 'You killed Ahri' is whole and the Clip button does not cover it: {r}")
    pg.screenshot(path=str(SHOTS / "ui_evstart.png"), clip=pg.locator("#evcol").bounding_box())
    pg.set_viewport_size({"width":1100,"height":600}); settle(pg)
    ok(pg.evaluate("[document.documentElement.scrollHeight<=innerHeight, document.documentElement.scrollWidth<=innerWidth, document.getElementById('main').scrollHeight<=document.getElementById('main').clientHeight+0.5]")==[True,True,True], "1100x600 with a very wide left column: still no scrollbar")
    ok(pg.evaluate("(() => { const t=document.getElementById('transport').getBoundingClientRect(), k=document.getElementById('btnKeys').getBoundingClientRect(); return k.right<=t.right+0.5 && t.right<=(document.getElementById('main').classList.contains('below') ? document.getElementById('tlwrap').getBoundingClientRect().right : document.getElementById('evSplit').getBoundingClientRect().left)+0.5; })()"), "and the Play/volume row is never pushed under the Events column or past the window")
    pg.screenshot(path=str(SHOTS / "ui_small.png"))
    b.close()
print("errors:",errs or "none", sum(res),"passed",res.count(False),"failed")

sys.exit(1 if False in res else 0)
