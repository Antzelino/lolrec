import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, PROJ, SHOTS, BASE, ffmpeg, fresh_project
FFMPEG = ffmpeg()
import requests, time
from playwright.sync_api import sync_playwright
B=BASE; H={"X-LolRec":"1","Origin":B}
res=[]
def ok(c,m): res.append(c); print(("PASS " if c else "FAIL ")+m)
g=requests.get(B+"/api/games").json()[0]["id"]
j=requests.post(B+"/api/clips",headers=H,json={"gameId":g,"start":4,"end":8,"name":"Row delete","quality":"balanced"}).json()["jobId"]
while requests.get(f"{B}/api/jobs/{j}").json()["state"] not in("done","error"): time.sleep(.4)
with sync_playwright() as p:
    b=p.chromium.launch(); pg=b.new_page(viewport={"width":1500,"height":1000}); pg.goto(B)
    pg.click("#tabs [data-tab=clips]"); pg.wait_for_selector("#clist .clipitem")
    row=pg.locator("#clist .clipitem >> nth=0"); row.hover()
    ok(pg.is_visible("#clist .clipitem .acts [data-act=del]"), "clip rows show Delete on hover")
    row.click(position={"x":150,"y":20}); pg.wait_for_selector("#dlgClip[open]")
    ok(pg.query_selector("#dcDownload") is None and pg.query_selector("#dcDrag") is None and "Download" not in pg.inner_text("#dlgClip"), "no Download / Drag file in the clip window")
    pg.click("#dcClose"); row.hover()
    pg.once("dialog", lambda d: d.accept()); pg.click("#clist .clipitem .acts [data-act=del]"); pg.wait_for_timeout(800)
    ok(pg.locator("#clist .clipitem").count()==0 and requests.get(B+"/api/clips").json()==[], "Delete on the row removes the clip and its file")
    b.close()
print(sum(res),"passed",res.count(False),"failed")

sys.exit(1 if False in res else 0)
