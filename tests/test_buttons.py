"""Buttons and text boxes, measured in real screen pixels: capitals in the middle at every zoom step and window height, two
heights, equal space left and right, nothing reacting to the pointer while greyed out.

The zoom is Edge's own (the same picture as Ctrl and +), never Playwright's device_scale_factor: that imitation places text
differently, and once passed buttons that were a pixel off on the owner's screen.

Parts, so that run_all can run them side by side: one per zoom step (the 100 % one also checks looks and behaviour).
    py test_buttons.py            # all of it
    py test_buttons.py 125        # one part"""
import base64
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SHOTS, BASE
from playwright.sync_api import sync_playwright
from web import settle, watch

res = []
def ok(c, m): res.append(c); print(("PASS " if c else "FAIL ") + m)

# While measuring: every label reads "HEH" (flat top and bottom, so "centred" means one thing), pure red frames, white
# letters on black. Only colours and words change, not the layout rules being checked.
PAINT = """(() => {
  const st = document.createElement('style'); st.id = 'measure';
  st.textContent = `.btn, .tog { border-color: #f00 !important; background: #000 !important; color: #fff !important; box-shadow: none !important; filter: none !important; opacity: 1 !important }
    #tabs button { border-bottom: 2px solid #f00 !important; background: #000 !important; color: #fff !important }`;
  st.textContent += ` .btn, .tog, #tabs button { outline: 0 !important }`;   // a focus ring would count as ink
  st.textContent += ` input { caret-color: transparent !important }`;   // so would the blinking text cursor
  st.textContent += ` input:not([type]), input[type=number], select { border-color: #f00 !important; background: #000 !important; color: #fff !important; outline: 0 !important }
    input::placeholder { color: #fff !important; opacity: 1 !important } input::-webkit-inner-spin-button { visibility: hidden }`;
  document.head.append(st);
  document.querySelectorAll('.btn .t, .tog .t, #tabs .t, select option').forEach(t => t.textContent = 'HEH');
  document.querySelectorAll('input:not([type])').forEach(i => { i.placeholder = 'HEH'; if (i.value) i.value = i.id === 'cpName' ? '' : 'HEH'; });
  document.querySelectorAll('input[type=number]').forEach(i => i.value = '111');
})()"""
# [name, x, y, width, height, label's left edge, label's right edge, is a tab] of every visible button with a word on it,
# and of every visible text box and dropdown (their name starts with "box:")
RECTS = """(() => { const dlg = [...document.querySelectorAll('dialog[open]')].pop(), top = dlg || document;
  const boxes = [...top.querySelectorAll('input:not([type]), input[type=number], select')].flatMap(e => { const r = e.getBoundingClientRect();
    if (!r.width || r.bottom > innerHeight || r.top < 0 || ![2, r.height - 2].every(dy => document.elementFromPoint(r.left + r.width / 2, r.top + dy) === e)) return [];
    return [['box:' + (e.id || e.type), r.x, r.y, r.width, r.height, r.left + 3, r.left + 42, false]]; });
  return boxes.concat([...top.querySelectorAll('.btn, .tog, #tabs button')].flatMap(b => {
    const t = [...b.querySelectorAll('.t')].find(e => getComputedStyle(e).visibility !== 'hidden'), r = b.getBoundingClientRect();
    if (!t || !r.width || getComputedStyle(b).visibility === 'hidden' || r.bottom > innerHeight || r.top < 0) return [];
    // only what can really be seen: not scrolled out of its list and not under something else
    if (![.5, r.height - .5].every(dy => [4, r.width / 2, r.width - 4].every(dx => b.contains(document.elementFromPoint(r.left + dx, r.top + dy))))) return [];
    const rg = document.createRange(); rg.selectNodeContents(t); const q = rg.getBoundingClientRect();
    return [[b.id || b.dataset.t || b.dataset.act || b.dataset.tab || b.className, r.x, r.y, r.width, r.height, q.left, q.right, !!b.closest('#tabs')]]; })); })()"""
# empty rows (device pixels) above and below the capitals, inside the frame
GAPS = """async ([b64, rects, s]) => {   // s: the zoom of the page in the screenshot
  const img = new Image(); img.src = 'data:image/png;base64,' + b64; await img.decode();
  const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
  const x = c.getContext('2d', {willReadFrequently: true}); x.drawImage(img, 0, 0);
  return rects.map(([name, rx, ry, rw, rh, tx0, tx1, tab]) => {
    const x0 = Math.floor(rx * s) + 3, x1 = Math.ceil((rx + rw) * s) - 3, y0 = Math.round(ry * s) - 2, y1 = Math.round((ry + rh) * s) + 2;
    const t0 = Math.floor(tx0 * s), t1 = Math.ceil(tx1 * s);
    // only the pixels of this button are read out of the picture (all of it would be megabytes for every button)
    const ax = Math.max(0, Math.min(x0, t0)), bx = Math.min(c.width, Math.max(x1, t1)), ay = Math.max(0, y0), by = Math.min(c.height, y1);
    if (bx <= ax || by <= ay) return [name, null, null];
    const w = bx - ax, d = x.getImageData(ax, ay, w, by - ay).data;
    const red = [], ink = [];
    for (let j = ay; j < by; j++) {
      let r = 0, wh = 0;
      for (let i = x0; i < x1; i++) { const k = ((j - ay) * w + (i - ax)) * 4; if (d[k] > 120 && d[k + 1] < 80) r++; }
      for (let i = t0; i < t1; i++) if (d[((j - ay) * w + (i - ax)) * 4 + 1] > 110) wh++;
      if (r > (x1 - x0) / 2) red.push(j);
      if (wh) ink.push(j);
    }
    const top = tab ? Math.round(ry * s) - 1 : red.filter(j => j < (y0 + y1) / 2).pop(), bot = red.find(j => j > (y0 + y1) / 2);
    if (top === undefined || bot === undefined || !ink.length) return [name, null, null];   // not found = a failure, never a pass
    return [name, ink[0] - top - 1, bot - ink[ink.length - 1] - 1];
  });
}"""


# braces on purpose: ask() returns a promise that settles only when the box is answered, and evaluate() would wait for it
OPEN_ASK = "() => { document.getElementById('dlgSettings').close(); ask('Delete?', 'x'); }"


# The test library has no clips and nothing to clean up: hand the page one of each, so their buttons are there to measure
CLIP = {"id": "c1", "name": "Test clip", "duration": 12, "bytes": 5000000, "champion": "Ahri", "createdAt": "2026-12-01T20:00:00", "hasThumb": False}


def stand_ins(pg):
    pg.route("**/api/clips", lambda r: r.fulfill(json=[CLIP]))
    pg.route("**/api/cleanup/plan", lambda r: r.fulfill(json={"games": [{"id": "x"}], "bytes": 5000000}))


def states(pg):
    """Walk the page through everything that has buttons; yields a name each time there is something to measure."""
    yield "main"
    pg.add_style_tag(content=".item .acts{display:flex!important} .mrow .cut{visibility:visible!important} #btnFollow{display:inline-flex!important}")
    pg.evaluate("document.getElementById('btnFollow').classList.add('bottom')")
    yield "row buttons"
    pg.click("#mlist2 .mrow [data-cut]"); pg.wait_for_selector("#clipPanel:not([hidden])")
    yield "clip panel"
    pg.click("#btnSettings"); pg.wait_for_selector("#dlgSettings[open]"); settle(pg)
    yield "settings"
    pg.evaluate("document.querySelector('#dlgSettings .st-grid').scrollTop = 9999")
    yield "settings, scrolled down"
    pg.evaluate(OPEN_ASK); pg.wait_for_selector("#dlgAsk[open]")
    yield "confirm box"
    pg.evaluate("document.getElementById('dlgAsk').close(); document.getElementById('dlgClip').showModal()")
    yield "clip window"
    pg.click("#dcRename")
    yield "clip window, renaming"
    pg.evaluate("document.getElementById('dlgClip').close(); showKeys()")
    yield "shortcuts"
    pg.evaluate("document.getElementById('dlgKeys').close()")
    with pg.expect_response("**/api/clips"):   # opening the tab draws the list again: wait for that, or it redraws while we measure
        pg.click("#tabs button[data-tab=clips]")
    settle(pg)
    yield "clips tab"
    pg.evaluate("toast('Clip saved', false, [{label: 'Show in folder', fn() {}}, {label: 'Copy file', fn() {}}])")
    yield "pop-up message"


ZOOMS = {"100": 1, "110": 1.1, "125": 1.25, "150": 1.5, "175": 1.75}
parts = sys.argv[1:] or [*ZOOMS]

with sync_playwright() as p:
    launch = lambda **kw: p.chromium.launch(channel="msedge", **kw)   # what lolrec's own window is made of

    # ---- looks and behaviour
    if "100" in parts:
        b = launch()
        pg = watch(b.new_page(viewport={"width": 1500, "height": 900})); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/"); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length > 5")
        bare = pg.evaluate("""[...document.querySelectorAll('.btn, .tog, #tabs button')].filter(b => [...b.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())).map(b => b.outerHTML.slice(0, 60))""")
        ok(not bare, f"every button's word is in <span class=t> (otherwise it sits off-centre): {bare}")
        sizes = pg.evaluate("[...document.querySelectorAll('.btn, .tog')].filter(b => b.getBoundingClientRect().height).map(b => b.getBoundingClientRect().height)")
        ok(sizes and set(sizes) <= {24, 28}, f"buttons are 28 or 24 high: {sorted(set(sizes))}")
        pad = pg.evaluate("[...document.querySelectorAll('.tog')].map(b => { const t = b.querySelector('.t').getBoundingClientRect(), r = b.getBoundingClientRect(); return [t.left - r.left - 15, r.right - t.right - 1]; })")
        ok(all(abs(l - r) < 0.6 for l, r in pad), f"filter buttons have the same space before the square as after the number: {pad[:2]}")
        ok(pg.evaluate("['#zin', '#zout'].every(s => document.querySelector(s + ' svg.bi') && !document.querySelector(s).textContent.trim())"), "zoom out / in are drawn icons")
        # the rows' Delete / Copy file: small squares with an icon in the middle (exactly, at 100 %)
        pg.add_style_tag(content=".item .acts{display:flex!important}")
        sq = pg.evaluate("""[...document.querySelectorAll('.item .acts .btn')].map(b => { const r = b.getBoundingClientRect(), i = b.querySelector('svg').getBoundingClientRect();
            return [r.width, r.height, i.left - r.left - (r.right - i.right), i.top - r.top - (r.bottom - i.bottom)]; })""")
        ok(sq and all(q == [24, 24, 0, 0] for q in sq), f"the rows' icon buttons are 24 x 24, the icon centred: {sq[:2]}")
        look = "(() => { const c = getComputedStyle(document.getElementById('stSave')); return [c.borderTopColor, c.filter, c.cursor]; })()"
        pg.click("#btnSettings"); pg.wait_for_selector("#stSave:disabled"); settle(pg); pg.mouse.move(0, 0)
        idle = pg.evaluate(look); pg.hover("#stSave", force=True); over = pg.evaluate(look)
        ok(idle == over and idle[1:] == ["none", "default"], f"a greyed-out button does not react to the pointer: {idle} -> {over}")
        pg.evaluate(OPEN_ASK); pg.mouse.move(0, 0)
        red = pg.evaluate("[getComputedStyle(askOk).color, getComputedStyle(askOk).borderTopColor, getComputedStyle(btnDelete).color]")
        ok(red[0] == "rgb(238, 138, 133)" and red[1] == "rgb(201, 82, 77)" and red[2] == "rgb(217, 217, 220)",
           f"Delete is red at once in the confirmation box, but not in the game header: {red}")
        pg.screenshot(path=str(SHOTS / "buttons_confirm.png"))
        pg.keyboard.press("Tab")   # (the outline is for the keyboard: it does not show after a mouse click)
        ring = pg.evaluate("(() => { const c = getComputedStyle(document.activeElement); return [c.outlineStyle, c.outlineColor]; })()")
        ok(ring == ["solid", "rgb(200, 170, 110)"], f"the button the keyboard is on has the gold outline: {ring}")
        pg.evaluate("document.getElementById('dlgAsk').close(); document.getElementById('dlgSettings').showModal(); stLead.focus()")
        ring = pg.evaluate("(() => { const c = getComputedStyle(stLead); return [c.outlineStyle, c.outlineColor]; })()")
        ok(ring == ["solid", "rgb(200, 170, 110)"], f"so has the box you are typing in: {ring}")
        pg.evaluate("document.getElementById('dlgSettings').close()")
        pg.evaluate("document.getElementById('dlgAsk').close()")
        pg.screenshot(path=str(SHOTS / "buttons_main.png"))
        ok(not errs, f"no script errors: {errs}")
        pg.close()
        b.close()

    # ---- centring, in screen pixels, at every zoom step
    # rows above the capitals minus rows below them: positive = the text sits low. Everywhere: never low, at most half a pixel
    # high. 110 % cannot be that exact (a button is not a whole number of pixels there): half a pixel either way, 1 high.
    for scale in (ZOOMS[z] for z in parts if z in ZOOMS):
        low, high = (-2, 1) if scale == 1.1 else (-1, 0)
        zoomed = launch(args=[f"--force-device-scale-factor={scale}", "--window-size=1500,900"])
        ctx = watch(zoomed.new_context(no_viewport=True))
        count, boxes, bad, seen, static, every = 0, 0, [], set(), set(), []
        for height in (900, 903):   # another window height puts the buttons elsewhere
            pg = ctx.new_page(); stand_ins(pg)
            cdp = ctx.new_cdp_session(pg)
            cdp.send("Browser.setWindowBounds", {"windowId": cdp.send("Browser.getWindowForTarget")["windowId"], "bounds": {"width": 1500, "height": height}})
            pg.goto(BASE + "/"); pg.wait_for_function("document.querySelectorAll('#mlist2 .mrow').length > 5 && document.getElementById('video').readyState >= 1")
            settle(pg)
            assert abs(pg.evaluate("devicePixelRatio") - scale) < 0.01, "the browser did not zoom"
            static |= set(pg.evaluate("[...document.querySelectorAll('.btn[id]')].filter(b => b.querySelector('.t')).map(b => b.id)"))
            for state in states(pg):
                pg.evaluate(PAINT); pg.mouse.move(0, 0)
                rects = pg.evaluate(RECTS)
                # the same pixels as pg.screenshot(), without spending most of the time on squeezing the PNG small
                shot = cdp.send("Page.captureScreenshot", {"format": "png", "optimizeForSpeed": True})["data"]
                for name, top, bottom in pg.evaluate(GAPS, [shot, rects, scale]):
                    every.append((height, state, name, top, bottom))
                    box = name.startswith("box:")
                    seen |= {name, (state, name)}
                    count += not box
                    boxes += box
                    if top is None or bottom is None or not low <= top - bottom <= high:
                        bad.append((state, name, top, bottom, height))
            pg.close()
        zoomed.close()
        # (a fingerprint of every single measurement: when the measuring code is changed, it must stay the same - then the
        # change measures what the old one did)
        print(f"({len(every)} measurements, fingerprint {__import__('hashlib').sha1(repr(every).encode()).hexdigest()[:12]})")
        # nothing may drop out unnoticed: every fixed button of the page, and the ones made on the fly, were really measured
        need = static | {("pop-up message", "btn sm"), ("clip window, renaming", "box:dcName"), "stCleanNow"}
        missing = need - seen
        ok(not missing, f"at {int(scale * 100)}% zoom every button was measured, also in the Clips tab and the pop-up message: {sorted(map(str, missing))}")
        ok(count > 60 and boxes > 15 and not bad, f"at {int(scale * 100)}% zoom the text sits in the middle of all {count} measured buttons and {boxes} boxes: {len(bad)} off {sorted(set((s, n, t, bt) for s, n, t, bt, h in bad), key=str)[:6]}")

print(sum(res), "passed", res.count(False), "failed")
sys.exit(1 if False in res else 0)
