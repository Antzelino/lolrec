import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, PROJ, SHOTS, BASE, ffmpeg, fresh_project
FFMPEG = ffmpeg()
import json, glob
from pathlib import Path
from playwright.sync_api import sync_playwright
res=[]
def ok(c,m): res.append(c); print(("PASS " if c else "FAIL ")+m)
def drag(pg, sel, dx, dy):
    b=pg.locator(sel).bounding_box(); x=b["x"]+b["width"]/2; y=b["y"]+b["height"]/2
    pg.mouse.move(x,y); pg.mouse.down(); pg.mouse.move(x+dx,y+dy,steps=8); pg.mouse.up(); pg.wait_for_timeout(250)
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
    b=p.chromium.launch(); pg=b.new_page(viewport={"width":1400,"height":900}); errs=[]; pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.goto(BASE + "/"); pg.wait_for_selector("#glist .item.game"); pg.wait_for_timeout(500)
    drag(pg,"#sideSplit",-900,0); a=W(pg,"#side")
    ok(pg.evaluate(CLIP_JS)==[], f"normal content: at the minimum ({a:.0f}px) nothing is cut off, no horizontal scrollbar: {pg.evaluate(CLIP_JS)}")
    # exactness: one pixel narrower would cut something
    pg.evaluate(f"document.documentElement.style.setProperty('--side-w','{a-4}px')"); pg.wait_for_timeout(100)
    ok(pg.evaluate(CLIP_JS)!=[], "4px narrower than that WOULD cut something, so the minimum is as small as it can be")
    pg.evaluate("document.documentElement.style.removeProperty('--side-w')")
    # worst case: long champion, Lose, long multikill (x2), 3-digit score
    files=sorted(glob.glob(str(PROJ/"games"/"*"/"game.json")))
    f=[x for x in files if "KaiSa" in x][0]; g=json.loads(Path(f).read_text()); me=g["me"]["index"]
    g["players"][me]["champion"]="Nunu & Willump"; g["players"][me]["scores"]={"kills":888,"deaths":888,"assists":888}; g["result"]="Lose"
    g["markers"]=[m for m in g["markers"] if m["type"]!="multikill"]+[{"id":"x1","t":2,"tEnd":9,"tier":6,"type":"multikill","label":"Nunu & Willump: Penta Kill+","data":{}},{"id":"x2","t":20,"tEnd":29,"tier":6,"type":"multikill","label":"Nunu & Willump: Penta Kill+","data":{}}]
    Path(f).write_text(json.dumps(g))
    pg.reload(); pg.wait_for_selector("#glist .item.game"); pg.wait_for_timeout(600)
    row=pg.locator("#glist .item.game >> nth=0").inner_text(); print(" row:", row.replace("\n"," | "))
    drag(pg,"#sideSplit",-900,0); c=W(pg,"#side")
    ok(c>a+20, f"long content raises the minimum: {a:.0f}px -> {c:.0f}px")
    ok(pg.evaluate(CLIP_JS)==[], f"worst case at its minimum: nothing cut, score not covered: {pg.evaluate(CLIP_JS)}")
    pg.evaluate(f"document.documentElement.style.setProperty('--side-w','{c-4}px')"); pg.wait_for_timeout(100)
    ok(pg.evaluate(CLIP_JS)!=[], "and 4px narrower would cut or cover something")
    pg.screenshot(path=str(SHOTS / "ui_leftmin.png"), clip={"x":0,"y":0,"width":420,"height":260})
    # long grey text case: the mode string
    pg.evaluate("document.documentElement.style.removeProperty('--side-w')")
    g["players"][me]["champion"]="Ahri"; g["players"][me]["scores"]={"kills":1,"deaths":1,"assists":1}; g["result"]="Win"; g["markers"]=[m for m in g["markers"] if m["type"]!="multikill"]; g["gameMode"]="ARAM_WITH_A_VERY_LONG_MODE_NAME_FOR_TESTING"
    Path(f).write_text(json.dumps(g)); pg.reload(); pg.wait_for_selector("#glist .item.game"); pg.wait_for_timeout(600)
    drag(pg,"#sideSplit",-900,0); d=W(pg,"#side")
    ok(pg.evaluate(CLIP_JS)==[] and d>=300, f"long grey line sets the limit instead: {d:.0f}px, nothing truncated: {pg.evaluate(CLIP_JS)}")
    # clips tab / settings do not make a horizontal scrollbar either
    pg.click("#tabs [data-tab=clips]"); pg.wait_for_timeout(300)
    ok(pg.evaluate("(() => { const l = document.getElementById('clist'); return l.scrollWidth <= l.clientWidth; })()"), "Clips list: no horizontal scrollbar at the minimum width")
    # persisted width is clamped to the minimum on reload
    pg.evaluate("localStorage.setItem('lolrec.prefs', JSON.stringify({sideW: 100}))"); pg.reload(); pg.wait_for_selector("#glist .item.game"); pg.wait_for_timeout(500)
    ok(W(pg,"#side")>=d-1, f"a stored width below the minimum is raised to it: {W(pg,'#side'):.0f}")
    # --- chips order
    pg.click("#tabs [data-tab=games]")
    chips=pg.eval_on_selector_all("#chips .tog","e=>e.map(x=>x.textContent.replace(/[0-9\\s]+$/,'').trim())")
    ok(chips==["My kills","My deaths","My assists"], f"filter order follows K/D/A: {chips}")
    # --- events minimum: exactly three rows, separator lines visible
    pg.click("#tgOthers"); pg.wait_for_timeout(200)
    drag(pg,"#evSplit",0,3000); hh=pg.evaluate("document.getElementById('evwrap').getBoundingClientRect().height")
    rows=pg.evaluate("document.querySelector('.mrow').getBoundingClientRect().height")
    ok(hh==3*rows+1 and rows==30, f"minimum list height = 3 rows + the top line ({hh}px, row {rows}px)")
    for pos in (0, 17, 45, 100, 9999):
        pg.evaluate(f"document.getElementById('mlist2').scrollTop={pos}"); pg.wait_for_timeout(120)
        r=pg.evaluate("""() => { const l=document.getElementById('mlist2'), a=l.getBoundingClientRect(); const full=[...l.children].filter(e=>{const b=e.getBoundingClientRect(); return b.top>=a.top-0.5 && b.bottom<=a.bottom+0.5}).length;
          return [getComputedStyle(l).borderTopWidth, full]; }""")
        ok(r[0]=="1px", f"scrollTop {pos}: top separator line is always there (border {r[0]}), whole rows visible: {r[1]}")
    pg.evaluate("document.getElementById('mlist2').scrollTop=0")
    pg.evaluate("document.getElementById('video').currentTime = 12.5 + S.cur.video.offset"); pg.wait_for_timeout(1000)
    r=pg.evaluate("""() => { const l=document.getElementById('mlist2'), a=l.getBoundingClientRect(); return [...l.children].map(e=>{const b=e.getBoundingClientRect(); return [Math.round(b.top-a.top), Math.round(b.bottom-a.top)]}).filter(x=>x[1]>0&&x[0]<a.height); }""")
    ok(len([x for x in r if x[0]>=0 and x[1]<=91])==3 and r[-1][1]==91, f"while following at the minimum, exactly 3 whole rows are shown: {r}")
    pg.screenshot(path=str(SHOTS / "ui_evmin.png"), clip={"x":300,"y":700,"width":1100,"height":200})
    pg.set_viewport_size({"width":1100,"height":600}); pg.wait_for_timeout(500)
    print(pg.evaluate("(() => { const q=s=>Math.round(document.querySelector(s).getBoundingClientRect().height); return {main: document.getElementById('main').clientHeight, sh: document.getElementById('main').scrollHeight, stage:q('#stage'), ev:q('#evwrap'), head:q('#gameHead'), tr:q('#transport'), f:q('#filters'), tl:q('#tlwrap'), sp:q('#evSplit'), sec:q('.sectionhead')}; })()"))
    ok(pg.evaluate("[document.documentElement.scrollHeight<=innerHeight, document.getElementById('main').scrollHeight<=document.getElementById('main').clientHeight+0.5]")==[True,True], "1100x600 with the 3-row minimum: still no scrollbar")
    b.close()
print("errors:",errs or "none", sum(res),"passed",res.count(False),"failed")

sys.exit(1 if False in res else 0)
