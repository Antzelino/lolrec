"""The big browser test, part 2: History tab, event rows, own player controls, deleting games, Settings.
(Part 1, test_ui.py, covers the timeline, test_clips.py clip export; they run side by side, each on its own copy of the library.)"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, SHOTS, BASE, UNWRITABLE, DESKTOP_LOG, ffmpeg
FFMPEG = ffmpeg()
import requests
import json
from pathlib import Path
from playwright.sync_api import sync_playwright
from web import settle, until, watch

errors, results = [], []
def ok(c, m):
    results.append(c); print(("PASS " if c else "FAIL ") + m)

with sync_playwright() as p:
    b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    pg = watch(b.new_page(viewport={"width": 1500, "height": 1000}))
    pg.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" and "Failed to load resource" not in m.text else None)
    def on_resp(r):
        if r.status >= 400 and not (r.url.endswith("/api/icon/champion/Brand") or r.url.endswith("/api/icon/game/nothing") or (r.url.endswith("/api/settings") and r.status == 400)):
            errors.append(f"HTTP {r.status} {r.url}")
    pg.on("response", on_resp)
    pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    pg.on("dialog", lambda d: errors.append(f"browser pop-up: {d.message}"))
    pg.goto(BASE + "/")
    pg.wait_for_selector("#glist .item[data-id]")
    pg.wait_for_function("document.getElementById('video').readyState >= 1 && document.querySelectorAll('#lanes .mk').length > 0")
    V = lambda expr: pg.evaluate(f"(() => {{ const v = document.getElementById('video'); return {expr}; }})()")

    # ---------- Moments is gone; the tab bar has only History + Clips; no min-multikill dropdown
    ok(pg.eval_on_selector_all("#tabs button", "e => e.map(x => x.textContent)") == ["History", "Clips"], "tabs: History, Clips (no Moments)")
    ok(pg.query_selector("#tier") is None and "Multikills at least" not in pg.content() and requests.get(BASE + "/api/moments").status_code == 404, "no 'Multikills at least' dropdown and no moments endpoint")

    # ---------- History tab: icons, prominent result + score, one badge, no Keep
    pg.click("#tabs [data-tab=games]"); pg.wait_for_selector("#glist .item.game")
    ok(pg.inner_text("#tabs button >> nth=0") == "History", "the first tab is called History")
    row = pg.locator("#glist .item.game >> nth=0")
    txt = row.inner_text()
    ok("Kai'Sa" in txt and "Win" in txt and "5/2/1" in txt, f"row shows champion, result and score: {txt!r}")
    ok(pg.evaluate("(() => { const r = document.querySelector('#glist .item.game'); const k = getComputedStyle(r.querySelector('.kda')).fontSize, s = getComputedStyle(r.querySelector('.r2 .sub')).fontSize; return parseFloat(k) > parseFloat(s); })()"), "score is larger than the secondary info")
    best = json.loads(next((PROJ / "library/games").glob("*KaiSa.json")).read_text(encoding="utf-8"))
    lbl = [m["label"] for m in best["markers"] if m["type"] == "multikill"][0].split(": ")[-1]
    ok(txt.count(lbl) == 1 and row.locator(".badge").count() == 1, f"the best multikill ({lbl}) appears exactly once in the row")
    ok(pg.query_selector("[data-act=keep]") is None and pg.query_selector("#btnKeep") is None and "kept" not in pg.inner_text("#side").lower(), "no Keep button or 'kept' label anywhere")
    ok(row.locator("img.ic").count() == 1 and pg.evaluate("document.querySelector('#glist .item.game .ic').getBoundingClientRect().width") == 44, "champion icon in the row is 44px")
    pg.wait_for_function("[...document.querySelectorAll('#glist img.ic')].every(i => i.complete && i.naturalWidth > 0)")
    ok(True, "all champion icons loaded (served through our server)")
    ok(pg.evaluate("document.querySelector('#titleIcon .ic')?.getBoundingClientRect().width") == 44, "the game header shows the champion icon too")
    pg.screenshot(path=str(SHOTS / "ui_history.png"))
    # the list is looked at again every 10 s: a click on a row at that moment still opens the game. (The rows were made anew
    # every time, and the browser dropped a click whose row was gone when the button came up.) Also right after another game
    # was opened, when only which row is selected has changed.
    for i in (1, 0):
        r = pg.locator("#glist .item.game").nth(i); want = r.get_attribute("data-id"); box = r.locator(".champ").bounding_box()
        pg.mouse.move(box["x"] + 5, box["y"] + 5); pg.mouse.down()
        pg.evaluate("loadGames()")       # (what the 10 s timer does)
        pg.mouse.up(); until(pg, "id => S.cur && S.cur.id === id", want); settle(pg)
        ok(pg.evaluate("S.cur && S.cur.id") == want and pg.locator("#glist .item.sel").get_attribute("data-id") == want,
           f"a click on a History row while the list is looked at again opens that game, and selects its row ({want})")

    # events under the timeline: icons for who/what; readable monster names
    pg.click("#glist .item.game >> nth=0"); settle(pg)
    evt = pg.inner_text("#mlist2")
    ok("Red Brambleback killed you" in evt and "You killed Ahri" in evt and "Killed" not in evt.replace("killed", ""), "event labels: 'You killed Ahri', 'Red Brambleback killed you'")
    ok("Kai'Sa: Penta Kill" in evt and "confirmed" not in evt, "multikill label is 'Kai'Sa: Penta Kill'; no '(confirmed by the game)'")
    rows = pg.eval_on_selector_all("#mlist2 .mrow", """els => els.map(r => { const k = [...r.querySelectorAll('.icons > *')].map(x => x.classList.contains('arrow') ? '>' : 'i'); return k.join(''); })""")
    ok(all(r.startswith("i>i") for r in rows), f"every event row shows killer > victim(s): {rows}")
    ok(any(r == "i>iiiii" for r in rows) and rows.count("i>i") >= 6, "multikill row: killer > five victims; single events: killer > victim")
    ok(pg.evaluate("document.querySelector('#mlist2 .mrow .icons img.ic, #mlist2 .mrow .icons .ic').getAttribute('title')") == "Kai'Sa", "on my own kill the left icon is my champion")
    pg.click("#tgOthers"); ok("A turret killed" in pg.inner_text("#mlist2"), "others' events: 'A turret killed ...'")
    tur = pg.locator("#mlist2 .mrow img.ic[title='Turret']")
    until(pg, "[...document.querySelectorAll(\"#mlist2 .mrow img.ic[title='Turret']\")].some(i => i.complete && i.naturalWidth > 0)")
    ok(tur.count() >= 1 and tur.first.get_attribute("src").endswith("/api/icon/game/turret-red") and tur.first.evaluate("i => i.complete && i.naturalWidth > 0"),
       "a turret that killed my teammate shows the game's red turret picture")
    pg.evaluate("""() => { const d = document.createElement('div'); d.id = 'offlineTurret';
      d.innerHTML = '<img class="ic s22" title="Gromp" data-k="monster" src="/api/icon/game/nothing">'; document.body.append(d); }""")
    ok(until(pg, "document.querySelector('#offlineTurret .ic.gl svg') && !document.querySelector('#offlineTurret img')"),
       "a game picture that cannot be had (offline) turns into the drawn symbol")
    pg.evaluate("document.getElementById('offlineTurret').remove()")
    tur.first.evaluate("i => i.closest('.mrow').scrollIntoView({block: 'center'})"); settle(pg)
    pg.locator("#mlist2").screenshot(path=str(SHOTS / "ui2_turret.png")); pg.click("#tgOthers")
    ok("SRU_" not in pg.content() and "sru_" not in pg.content().lower().replace("sru_ui", ""), "no raw monster IDs anywhere")
    ok(pg.locator("#mlist2 .mrow .ic").count() >= 8, f"event rows have icons ({pg.locator('#mlist2 .mrow .ic').count()})")
    ok(until(pg, "[...document.querySelectorAll(\"#mlist2 img.ic[title='Red Brambleback']\")].some(i => i.complete && i.naturalWidth > 0 && i.src.endsWith('/api/icon/game/monster-red'))"),
       "the monster killer gets the game's picture of it")
    ok(pg.locator("#mlist2 .ic.fb").count() >= 1, "a champion without art (mock has no Brand) falls back to initials: " + pg.inner_text("#mlist2 .ic.fb >> nth=0"))
    ok(pg.evaluate("document.querySelector('#mlist2 .mrow .ic').getBoundingClientRect().width") == 22, "event icons are 22px")
    pg.screenshot(path=str(SHOTS / "ui_events.png"), full_page=True)

    # ---------- own controls instead of the native ones
    ok(V("v.controls") is False and not pg.get_attribute("#video", "controls"), "the browser's native controls are off")
    pg.evaluate("document.getElementById('video').play()"); settle(pg)
    pg.click("#video", position={"x": 200, "y": 150}); settle(pg)
    ok(V("v.paused"), "clicking the video pauses it")
    pg.click("#video", position={"x": 200, "y": 150}); settle(pg)
    ok(V("!v.paused"), "clicking again plays it")
    pg.click("#video", button="right", position={"x": 200, "y": 150}); settle(pg)
    ok(V("v.controls") is False, "right-click does not bring up a menu that can turn controls back on")
    pg.click("#btnPlay"); settle(pg)
    ok(V("v.paused") and pg.inner_text("#btnPlay") == "Play", "our Play/Pause button pauses (label follows)")
    pg.fill("#vol", "0.3"); pg.dispatch_event("#vol", "input"); settle(pg)
    ok(abs(V("v.volume") - 0.3) < 0.01, "our volume slider sets the viewer volume")
    pg.click("#btnMute"); ok(V("v.muted") and pg.get_attribute("#btnMute", "aria-label") == "Unmute", "Mute works"); pg.click("#btnMute")
    ok(json.loads(pg.evaluate("localStorage.getItem('lolrec.prefs')"))["volume"] == 0.3, "volume is remembered in this browser")
    pg.keyboard.press("m"); ok(V("v.muted"), "M toggles mute"); pg.keyboard.press("m")
    pg.fill("#vol", "1"); pg.dispatch_event("#vol", "input")

    # the shortcuts: not a sentence under the timeline any more, but a list behind a button (or the ? key)
    ok("Click or drag on the timeline" not in pg.inner_text("body") and pg.query_selector("#help") is None, "the shortcuts sentence is gone from under the timeline")
    ok(pg.evaluate("(() => { const b = document.getElementById('btnKeys'), r = b.getBoundingClientRect(), t = document.getElementById('transport').getBoundingClientRect(); return b.querySelector('use').getAttribute('href') === '#i-keys' && !b.textContent.trim() && r.width === 24 && r.height === 24 && r.top >= t.top && r.bottom <= t.bottom; })()"),
       "a small keyboard button sits in the player controls")
    pg.click("#btnKeys"); pg.wait_for_selector("#dlgKeys[open]")
    keys = pg.inner_text("#dlgKeys").lower()     # (the headings are written in capitals)
    ok(all(w.lower() in keys for w in ("Shortcuts", "Timeline", "Clips and playback", "Shift", "Wheel", "Space", "Clip the highlighted event", "Full screen", "Next / previous event")), "it lists what the mouse and the keys do, in two groups")
    ok(pg.evaluate("(() => { const [a, b] = document.querySelectorAll('#dlgKeys .keys > section'); return Math.abs(a.getBoundingClientRect().top - b.getBoundingClientRect().top) < 1 && b.getBoundingClientRect().left > a.getBoundingClientRect().right; })()"), "...side by side")
    pg.screenshot(path=str(SHOTS / "ui2_shortcuts.png"))
    ring = lambda: pg.evaluate("[...document.querySelectorAll('#dlgKeys, #dlgKeys *')].filter(e => getComputedStyle(e).outlineStyle !== 'none').map(e => e.id || e.tagName)")
    pg.keyboard.press("m"); on_close = ring()
    pg.click("#dlgKeys .keys"); pg.keyboard.press("m"); on_window = ring()
    ok(on_close == [] and on_window == [], f"pressing a key in the list draws no focus outline, on Close or around the window: {on_close} {on_window}")
    pg.keyboard.press("Tab"); ok(ring() == ["keysClose"], f"Tab still shows where the keyboard is: {ring()}")
    pg.keyboard.press("Escape"); settle(pg); ok(not pg.is_visible("#dlgKeys"), "Esc closes it")
    pg.keyboard.press("?"); pg.wait_for_selector("#dlgKeys[open]"); ok(True, "the ? key opens it too")
    pg.keyboard.press("?"); settle(pg); ok(not pg.is_visible("#dlgKeys"), "...and ? closes it again")
    pg.keyboard.press("?"); pg.wait_for_selector("#dlgKeys[open]")
    pg.click("#keysClose"); settle(pg); ok(not pg.is_visible("#dlgKeys"), "Close closes it")

    # the focus ring is for moving around with Tab only: after a click, a key (a shortcut) never rings a button or a popup
    anyring = lambda: pg.evaluate("[...document.querySelectorAll('*')].filter(e => getComputedStyle(e).outlineStyle !== 'none').map(e => e.id || e.tagName + '.' + e.className)")
    rings = {}
    for name, act in [("a tab", lambda: pg.click("#tabs [data-tab=games]")), ("a zoom button", lambda: pg.click("#zfit")),
                      ("a redrawn toggle", lambda: (pg.click("#tgOthers"), pg.click("#tgOthers"))),
                      ("Settings, opened", lambda: pg.click("#btnSettings")), ("a tick box in Settings", lambda: pg.click("#dlgSettings input[type=checkbox] >> nth=0")),
                      ("Settings, after closing", lambda: (pg.click("#dlgSettings input[type=checkbox] >> nth=0"), pg.click("#stClose"))),
                      ("the Delete question", lambda: (pg.hover("#glist .item.game >> nth=1"), pg.click("#glist .item.game >> nth=1 >> [data-act=del]")))]:
        act(); settle(pg); pg.keyboard.press("x"); settle(pg); rings[name] = anyring()
    ok(all(r == [] for r in rings.values()), f"no focus ring after a click and a key anywhere: {rings}")
    pg.keyboard.press("Tab"); ok(anyring() != [], f"...but Tab shows where the keyboard is: {anyring()}")
    pg.keyboard.press("Escape"); settle(pg)
    pg.click("#zfit"); settle(pg); was = V("v.paused"); pg.keyboard.press(" "); settle(pg)
    ok(V("v.paused") != was, "Space after clicking a button plays/pauses (it does not click that button again)")
    if not V("v.paused"): pg.keyboard.press(" ")
    # ...but a typing field inside a label ("When I click an event, jump to [...] ms") keeps the focus a click gave it
    pg.click("#btnSettings"); settle(pg)
    held = {}
    for f in ("#stLead", "#stBefore", "#stMaxGames"):
        if pg.is_enabled(f): pg.click(f); settle(pg); held[f] = pg.evaluate("document.activeElement.id")
    ok(held and all(v == k[1:] for k, v in held.items()), f"a click into a Settings number field keeps the focus there: {held}")
    pg.keyboard.press("Escape"); settle(pg)

    # delete from the list, then the open one
    pg.hover("#glist .item.game >> nth=1"); gid = pg.get_attribute("#glist .item.game >> nth=1", "data-id")
    icon = pg.evaluate("""(() => { const b = document.querySelectorAll('#glist .item.game')[1].querySelector('[data-act=del]'), r = b.getBoundingClientRect();
        return [b.querySelector('use')?.getAttribute('href'), b.textContent.trim(), b.title, r.width, r.height]; })()""")
    ok(icon == ["#i-bin", "", "Delete", 24, 24], f"a row's Delete is a small bin icon, with its name as the tooltip: {icon}")
    pg.screenshot(path=str(SHOTS / "ui2_row_icons.png"), clip=pg.locator("#glist .item.game >> nth=1").bounding_box())
    pg.click("#glist .item.game >> nth=1 >> [data-act=del]"); pg.wait_for_selector("#dlgAsk[open]")
    ok("Recycle Bin" in pg.inner_text("#askText"), "it says the game goes to the Recycle Bin: " + pg.inner_text("#askText"))
    pg.screenshot(path=str(SHOTS / "ui2_ask.png"))
    pg.keyboard.press("Escape"); settle(pg)
    ok(not pg.is_visible("#dlgAsk") and (PROJ / "games" / f"{gid}.mp4").exists(), "Delete asks first, in the app's own box; Esc keeps the game")
    pg.hover("#glist .item.game >> nth=1"); pg.click("#glist .item.game >> nth=1 >> [data-act=del]")
    pg.click("#askOk"); until(pg, "document.querySelectorAll('#glist .item[data-id]').length === 2"); settle(pg)
    ok(len(pg.query_selector_all("#glist .item[data-id]")) == 2 and not (PROJ / "games" / f"{gid}.mp4").exists(), "Delete (with confirmation) removes the game")
    ok((DESKTOP_LOG.with_suffix(".bin") / f"{gid}.mp4").exists(), "its video is in the Recycle Bin")
    ok("game" in pg.inner_text("#storageText") and "free" in pg.inner_text("#storageText") and pg.is_hidden("#storageMeter"), f"storage line without a limit: {pg.inner_text('#storageText')!r}")
    cur = pg.evaluate("document.querySelector('#glist .item.sel')?.dataset.id")
    pg.click("#btnDelete"); pg.click("#askOk"); until(pg, "document.querySelectorAll('#glist .item[data-id]').length === 1"); settle(pg)
    ok(cur is None or not (PROJ / "games" / f"{cur}.mp4").exists(), f"deleting the currently open game works: {cur}")

    # ---------- settings
    pg.click("#btnSettings"); pg.wait_for_selector("#dlgSettings[open]"); settle(pg)
    ok(pg.input_value("#stLib").endswith("games"), f"settings show the games folder: {pg.input_value('#stLib')}")
    import re
    ok(re.fullmatch(r"v0\.\d+\+?", pg.inner_text("#stVersion")) is not None, f"the version is in the corner: {pg.inner_text('#stVersion')!r}")
    drive = pg.inner_text("#stLibDrive")
    ok(re.fullmatch(r"[\d.]+ [KMGT]B free", drive) is not None and pg.is_visible("#stLibDrive .meter") and pg.is_hidden("#stClipsDrive"),
       f"the games folder says only how much is free on its drive (the clips' drive is the same: not repeated): {drive!r}")
    ok("use" not in pg.inner_text("#dlgSettings").split("Clips folder")[0] and "stay in the old one" not in pg.inner_text("#dlgSettings"),
       "no long sentence about the games and the old folder")
    ok(pg.evaluate("getComputedStyle(document.getElementById('stLibDrive')).color") == "rgb(134, 134, 142)", "quiet while the drive has room")
    pg.evaluate("driveNote(document.getElementById('stLibDrive'), {free: 9e9, total: 1e12, drive: 'X:'})")
    ok(pg.evaluate("getComputedStyle(document.getElementById('stLibDrive')).color") == "rgb(224, 166, 60)" and "getting full" in pg.get_attribute("#stLibDrive", "title"),
       "it stands out when the drive is getting full")
    pg.screenshot(path=str(SHOTS / "ui_settings_full.png"), clip=pg.locator(".st-grid").bounding_box())
    pg.evaluate("showDrives(null)"); pg.click("#stClose"); pg.click("#btnSettings"); pg.wait_for_selector("#dlgSettings[open]"); settle(pg)
    ok(pg.is_disabled("#stSave"), "Save is greyed out while nothing has changed")
    ok(pg.is_checked("input[name=limit][value=none]") and pg.is_disabled("#stMaxGames") and pg.is_disabled("#stMaxGb"), "with no limit set: 'Keep everything' is selected, number fields are off")
    ok("Nothing is deleted" in pg.inner_text("#stUsageText") and pg.is_hidden("#stUsageMeter"), "usage line: " + pg.inner_text("#stUsageText"))
    ok(pg.input_value("#stLead") == "3000" and pg.input_value("#stBefore") == "4000" and pg.input_value("#stAfter") == "4000",
       "timings are shown in ms with the defaults 3000 / 4000 / 4000")
    ok(not pg.query_selector("#stLoading") and not pg.query_selector("#stModes") and "Recording" not in pg.inner_text("#dlgSettings"),
       "the Recording section is gone (always records from the loading screen, every mode)")
    widths = pg.evaluate("['#stMaxGames','#stMaxGb','#stLead','#stBefore','#stAfter'].map(s => document.querySelector(s).getBoundingClientRect().width)")
    ok(all(w == 66 for w in widths), f"the number fields are all the same compact size (5 digits): {widths}")
    pg.fill("#stLead", "88888"); fits = pg.evaluate("(() => { const e = document.getElementById('stLead'); return e.scrollWidth <= e.clientWidth; })()")
    ok(fits, "a 5-digit value fits in the field")
    pg.fill("#stLead", ""); pg.type("#stLead", "123456")
    ok(pg.input_value("#stLead") == "12345", f"a sixth digit is not taken: {pg.input_value('#stLead')}")
    pg.fill("#stLead", "3000")
    gap = pg.evaluate("""(() => { const [a, b] = document.querySelectorAll('.st-line > label');
        const r = document.createRange(); r.selectNodeContents(a); return b.getBoundingClientRect().left - r.getBoundingClientRect().right; })()""")
    ok(0 <= gap <= 10, f"no wide gap between 'before an event' and 'and ends' ({gap:.0f}px)")
    pg.screenshot(path=str(SHOTS / "ui_settings.png"))
    games = pg.input_value("#stLib")
    ok(pg.input_value("#stClips") == "" and pg.get_attribute("#stClips", "placeholder") == games + "\\clips",
       "the clips field is empty, showing the folder it follows: " + pg.get_attribute("#stClips", "placeholder"))
    pick = DESKTOP_LOG.with_suffix(".pick")
    pg.click("#stLibPick"); pg.wait_for_function("!document.getElementById('stLibPick').disabled")
    ok(pg.input_value("#stLib") == games and pg.is_disabled("#stSave"), "Browse, then closing the folder window, changes nothing")
    chosen = str(PROJ / "picked games"); pick.write_text(chosen, encoding="utf-8")
    pg.click("#stLibPick"); pg.wait_for_function("document.getElementById('stLib').value.endsWith('picked games')")
    ok(pg.is_enabled("#stSave") and pg.get_attribute("#stClips", "placeholder") == chosen + "\\clips",
       "the folder chosen with Browse is filled in, and the clips folder follows")
    until(pg, "!document.getElementById('stMove').hidden")
    ok("Saving moves your 1 game (" in pg.inner_text("#stMove") and "to the new folder" in pg.inner_text("#stMove"),
       "it says what saving would move: " + pg.inner_text("#stMove"))
    pg.screenshot(path=str(SHOTS / "ui_settings_move.png"), clip=pg.locator(".st-grid").bounding_box())
    pg.click("#stClipsPick"); pg.wait_for_function("document.getElementById('stClips').value.endsWith('picked games')")
    ok(True, "Browse fills in the clips folder too")
    pick.unlink(); pg.fill("#stClips", ""); pg.fill("#stLib", games)
    pg.screenshot(path=str(SHOTS / "ui_settings_viewer.png"), clip=pg.locator("#stLead").evaluate("""e => { const r = e.closest('.st-grid').getBoundingClientRect(), l = e.getBoundingClientRect();
        return {x: r.left, y: l.top - 70, width: r.width, height: 130}; }"""))
    look = "(s => { const c = getComputedStyle(document.querySelector(s)); return c.color + ' ' + c.backgroundColor; })"
    on_look = pg.evaluate(f"{look}('#stLead')"); off_look = pg.evaluate(f"{look}('#stMaxGames')")
    ok(off_look != on_look, f"a number field that is off looks greyed out (off {off_look}, on {on_look})")
    pg.screenshot(path=str(SHOTS / "ui_settings_limit_none.png"), clip=pg.locator("#stLimit").bounding_box())
    pg.check("input[name=limit][value=games]"); ok(pg.is_enabled("#stMaxGames") and pg.is_disabled("#stMaxGb") and pg.is_enabled("#stSave"), "choosing 'latest N games' enables only that number, and Save lights up")
    ok(pg.evaluate(f"{look}('#stMaxGames')") == on_look and pg.evaluate(f"{look}('#stMaxGb')") == off_look,
       "at once: the chosen rule's number looks like any field, the other one greyed out")
    pg.screenshot(path=str(SHOTS / "ui_settings_limit_games.png"), clip=pg.locator("#stLimit").bounding_box())
    pg.fill("#stMaxGames", "1")
    ok("of 1 games" in pg.inner_text("#stUsageText") and pg.is_visible("#stUsageMeter"), "usage line updates live: " + pg.inner_text("#stUsageText"))
    pg.fill("#stLead", "1000")
    pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.length > 0")
    ok(pg.is_visible("#dlgSettings") and "Saved." == pg.inner_text("#stMsg"), "Save keeps the dialog open and confirms: " + pg.inner_text("#stMsg"))
    ok(pg.is_disabled("#stSave"), "Save is greyed out again after saving")
    saved = json.loads((PROJ / "config.json").read_text())
    ok(saved["max_games"] == 1 and saved.get("max_total_gb", 0) == 0 and saved["seek_lead_seconds"] == 1, f"only one limit is stored: games={saved['max_games']} gb={saved.get('max_total_gb', 0)}")
    # after "Saved." the page still reloads its config and the sidebar; give that a moment (it is quick, but not instant under load)
    until(pg, "S.cfg.seekLead === 1 && document.getElementById('storageText').textContent.includes('of 1 games')")
    ok(pg.evaluate("S.cfg.seekLead") == 1, "new jump-back time applies immediately in the viewer")
    ok("of 1 games" in pg.inner_text("#storageText") , "sidebar shows usage against the limit: " + pg.inner_text("#storageText").replace("\n", " | "))
    pg.fill("#stMaxGames", "5"); ok(pg.is_enabled("#stSave") and pg.inner_text("#stMsg") == "", "editing re-enables Save and clears the 'Saved' note")
    pg.fill("#stMaxGames", "1"); ok(pg.is_disabled("#stSave"), "putting the value back greys Save out again")
    pg.check("input[name=limit][value=gb]"); pg.fill("#stMaxGb", "0.00001")
    ok("Over the limit" in pg.inner_text("#stUsageText") and pg.evaluate("document.getElementById('stUsageMeter').classList.contains('over')"), "an exceeded limit is called out in red: " + pg.inner_text("#stUsageText"))
    ok(pg.is_hidden("#stLimitWarn"), "a small size limit: no warning about the drive")
    settle(pg)   # (the page's own look at the drives must not land after the made-up one below)
    here = pg.evaluate("stDrive0.toUpperCase()")       # 50 GB free on the games' own drive (+ the small test games)
    pg.evaluate(f"showDrives({{games: {{free: 50e9, total: 1e12, drive: '{here}'}}}})")
    pg.fill("#stMaxGb", "99999"); warn = pg.inner_text("#stLimitWarn")
    ok(pg.is_visible("#stLimitWarn") and f"{here} only has room for about 47 GB of games (what they use now plus the free space" in warn
       and "47 GB or less" in warn,
       "a size limit bigger than the drive is warned about: " + warn)
    pg.screenshot(path=str(SHOTS / "ui_settings_limit_warn.png"), clip=pg.locator("#stLimit").bounding_box())
    pg.fill("#stMaxGb", "40"); ok(pg.is_hidden("#stLimitWarn"), "a limit that fits: the warning goes away")
    pg.fill("#stMaxGb", "99999"); pg.check("input[name=limit][value=games]")
    ok(pg.is_hidden("#stLimitWarn"), "only for the size limit"); pg.check("input[name=limit][value=gb]")
    pg.evaluate("showDrives({games: {free: 50e9, total: 1e12, drive: 'Q:'}})")    # the games folder would move to another drive
    ok("Q: only has room for about 47 GB of games (its free space" in pg.inner_text("#stLimitWarn"),
       "a new folder on another drive: only its free space counts: " + pg.inner_text("#stLimitWarn"))
    pg.click("#stClose"); pg.click("#btnSettings"); pg.wait_for_selector("#dlgSettings[open]"); settle(pg)
    pg.check("input[name=limit][value=gb]")
    pg.fill("#stMaxGb", "250"); pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")
    saved = json.loads((PROJ / "config.json").read_text()); ok(saved.get("max_games", 0) == 0 and saved["max_total_gb"] == 250, "switching to a size limit clears the games limit")
    ok(pg.is_hidden("#stUsageMeter") is False and "of 250 GB" in pg.inner_text("#stUsageText"), "size usage: " + pg.inner_text("#stUsageText"))
    # each rule keeps its own number: switching does not put the other one back to 50 games / 100 GB
    ok(pg.input_value("#stMaxGames") == "1" and saved.get("last_max_games") == 1 and saved.get("last_max_total_gb") == 250,
       f"after switching to GB, the games number stays 1 (field {pg.input_value('#stMaxGames')}, stored {saved.get('last_max_games')})")
    pg.click("#stClose"); pg.click("#btnSettings"); pg.wait_for_selector("#dlgSettings[open]"); settle(pg)
    ok(pg.input_value("#stMaxGames") == "1" and pg.input_value("#stMaxGb") == "250", "reopened: both numbers are as last typed")
    pg.check("input[name=limit][value=games]"); pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")
    ok(pg.input_value("#stMaxGb") == "250" and pg.input_value("#stMaxGames") == "1", "and back to games: the GB number stays 250")
    pg.check("input[name=limit][value=gb]"); pg.fill("#stMaxGb", "300"); pg.check("input[name=limit][value=games]")
    ok(pg.is_enabled("#stSave"), "a new number for the rule that is off still counts as a change (Save lights up)")
    pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")
    saved = json.loads((PROJ / "config.json").read_text(encoding="utf-8"))
    ok(saved["max_games"] == 1 and saved.get("max_total_gb", 0) == 0 and saved["last_max_total_gb"] == 300,
       "it is remembered, but only the chosen rule is on: " + str({k: saved.get(k) for k in ("max_games", "max_total_gb", "last_max_total_gb")}))
    pg.check("input[name=limit][value=gb]"); pg.fill("#stMaxGb", "250"); pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")
    pg.fill("#stLead", "2500"); pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")
    ok(json.loads((PROJ / "config.json").read_text(encoding="utf-8"))["seek_lead_seconds"] == 2.5 and pg.input_value("#stLead") == "2500",
       "2500 ms is stored as 2.5 s and shown as 2500 again")
    pg.fill("#stLead", "3000"); pg.click("#stSave"); pg.wait_for_function("document.getElementById('stMsg').textContent.startsWith('Saved')")
    # a new games folder: the games go with it, the open game plays on from there
    cur = pg.evaluate("S.cur.id"); moved = PROJ / "moved games"
    pg.fill("#stLib", str(moved)); until(pg, "document.getElementById('stMove').textContent.includes('Saving moves')")
    pg.click("#stSave")
    until(pg, "document.getElementById('toast').textContent.includes('Moved')", timeout=60000)
    ok("Moved 1 game to the new folder" in pg.inner_text("#toast"), "a toast says the games were moved: " + pg.inner_text("#toast"))
    # in the picture (the dark layer of an open dialog would dim it to about a third): its brightest letters are bright
    import base64
    png = base64.b64encode(pg.locator("#toast").screenshot()).decode()
    bright = pg.evaluate("""async b64 => { const i = new Image(); i.src = 'data:image/png;base64,' + b64; await i.decode();
        const c = document.createElement('canvas'); c.width = i.width; c.height = i.height; const x = c.getContext('2d'); x.drawImage(i, 0, 0);
        const d = x.getImageData(0, 0, c.width, c.height).data; let m = 0; for (let k = 0; k < d.length; k += 4) m = Math.max(m, d[k + 1]); return m; }""", png)
    ok(pg.evaluate("document.getElementById('dlgSettings').open") and bright > 180,
       f"the message is above the open Settings and its dark layer, not dimmed under them (brightest {bright})")
    pg.screenshot(path=str(SHOTS / "ui2_moved_toast.png"))
    ok((moved / f"{cur}.mp4").is_file() and not (PROJ / "games" / f"{cur}.mp4").exists() and json.loads((PROJ / "config.json").read_text(encoding="utf-8"))["library_dir"] == str(moved),
       "the video is in the new folder, which is now the games folder")
    until(pg, f"S.cur && S.cur.id === '{cur}' && document.getElementById('video').readyState >= 1")
    ok(pg.input_value("#stLib") == str(moved) and pg.is_hidden("#stMove") and pg.is_enabled("#stLib"), "Settings show the new folder; the note is gone")

    pg.fill("#stLib", UNWRITABLE); pg.click("#stSave"); until(pg, "document.getElementById('stMsg').textContent.includes('cannot write')")
    ok("cannot write" in pg.inner_text("#stMsg") and pg.is_visible("#dlgSettings"), "a bad folder is rejected with a message: " + pg.inner_text("#stMsg")[:70])
    pg.mouse.click(5, 5); settle(pg)
    ok(not pg.evaluate("document.getElementById('dlgSettings').open"), "clicking outside the settings closes them")
    pg.click("#btnSettings"); pg.wait_for_selector("#dlgSettings[open]")
    bx = pg.locator("#stLib").bounding_box(); pg.mouse.move(bx["x"] + 20, bx["y"] + 8); pg.mouse.down(); pg.mouse.move(5, 5, steps=5); pg.mouse.up(); settle(pg)
    ok(pg.evaluate("document.getElementById('dlgSettings').open"), "dragging out of a field and releasing outside does not close it")
    pg.click("#stClose")
    settle(pg)
    # ---------- an app, not a web page: no browser menu / shortcuts / dragging; selecting, copying and zooming stay
    blocked = pg.evaluate("""(keys) => keys.map(([key, mod]) => !document.body.dispatchEvent(
        new KeyboardEvent('keydown', {key, bubbles: true, cancelable: true, ...Object.fromEntries(mod.split('+').filter(Boolean).map(m => [m + 'Key', true]))})))""",
        [["p","ctrl"], ["s","ctrl"], ["f","ctrl"], ["u","ctrl"], ["r","ctrl"], ["I","ctrl+shift"], ["ArrowLeft","alt"], ["F3",""], ["F12",""],
         ["c","ctrl"], ["v","ctrl"], ["a","ctrl"], ["+","ctrl"], ["-","ctrl"], ["0","ctrl"], ["F5",""], ["ArrowLeft","ctrl"]])
    ok(blocked == [True] * 9 + [False] * 8, f"browser shortcuts are off; copy, paste, zoom and F5 still work: {blocked}")
    stopped = lambda sel, type: pg.evaluate("([s, t]) => !document.querySelector(s).dispatchEvent(new Event(t, {bubbles: true, cancelable: true}))", [sel, type])
    ok(all(stopped(s, "contextmenu") for s in ("body", "#glist .item", "#stLib", "#video")), "no browser right-click menu anywhere")
    ok(pg.evaluate("!document.querySelector('#glist').dispatchEvent(new MouseEvent('mousedown', {button: 1, bubbles: true, cancelable: true}))"),
       "pressing the wheel button does not start the browser's autoscroll")
    ok(stopped("#glist .item .ic", "dragstart") and stopped("body", "drop"), "pictures cannot be dragged around and dropped files do nothing")
    pg.dblclick("#clock", position={"x": 12, "y": 8})
    ok(pg.evaluate("String(getSelection()).trim().length > 0"), "text can still be selected: " + repr(pg.evaluate("String(getSelection())")))
    ok(pg.evaluate("[...document.querySelectorAll('input:not([type=radio],[type=checkbox],[type=range],[type=search])')].every(i => i.autocomplete === 'off' && !i.spellcheck)"),
       "text boxes have no suggestions or spell-check underlines")

    # ---------- a game that just finished is opened even if the list cannot be had at that moment (lolrec may be restarting)
    # From here on the test makes every look at lolrec's status itself (loadStatus), so the page's own look every 3 s is
    # held off, as in a window that is not on the screen: one of its own in between is a look more than the test counts on
    # (on a busy PC two came while the game could not be had, and after a third failed try the page gives it up, as it should).
    pg.evaluate("Object.defineProperty(document, 'hidden', {configurable: true, get: () => true})")
    settle(pg)                           # (a look of its own that is already on its way ends first)
    now = {"state": "recording", "list_fails": True}
    pg.route("**/api/status", lambda r: r.fulfill(json={"recorder": True, "state": now["state"]}))
    pg.route("**/api/games", lambda r: r.abort() if now["list_fails"] else r.continue_())
    pg.evaluate("clearGame(); S.games = []")   # as before your first game: nothing listed, nothing open
    pg.evaluate("loadStatus()")          # sees a game being recorded
    now["state"] = "waiting"
    pg.evaluate("loadStatus()")          # it is over, but the list does not come
    now["list_fails"] = False
    pg.evaluate("loadStatus()")          # the next look
    ok(until(pg, "S.cur !== null"), "a finished game is opened at the next look when its list failed to load the first time")
    one_game = lambda r: r.abort() if now["game_fails"] else r.continue_()
    pg.route("**/api/games/*", one_game)
    pg.evaluate("clearGame(); S.games = []")
    now.update(state="recording", game_fails=True)
    pg.evaluate("loadStatus()")
    now["state"] = "waiting"
    with pg.expect_event("requestfailed"):   # (the viewer does not wait for the game: wait until it has really failed)
        pg.evaluate("loadStatus()")      # the list comes, but the game does not
    settle(pg)
    ok(pg.evaluate("S.cur === null"), "(the game did fail to open)")
    now["game_fails"] = False
    pg.evaluate("loadStatus()")
    ok(until(pg, "S.cur !== null"), "... and also when the list came but the game itself did not")
    # lolrec restarting just after the game: its first answers have no state yet (the recorder is still starting up)
    pg.evaluate("clearGame(); S.games = []")
    now.update(state="recording", game_fails=False)
    pg.evaluate("loadStatus()")          # a game is being recorded
    now["state"] = None
    pg.evaluate("loadStatus()")          # lolrec has restarted: the recorder has not reported anything yet
    now["state"] = "waiting"
    pg.evaluate("loadStatus()")          # ... and now it says it waits for a game: the one before was over
    ok(until(pg, "S.cur !== null"), "a finished game is opened even if lolrec restarted and had not reported a state for a moment")

    # ---------- "Game saved - click to watch it": the open window switches to that game when the notification is clicked
    ids = pg.evaluate("S.games.map(g => g.id)")
    pg.evaluate(f"openGame('{ids[0]}')"); until(pg, f"S.cur && S.cur.id === '{ids[0]}'")
    show = {"id": ids[-1], "n": 7, "age": 400.0}          # a click from long ago: a window opened later ignores it
    pg.unroute("**/api/status")
    pg.route("**/api/status", lambda r: r.fulfill(json={"recorder": True, "state": "waiting", "show": show}))
    pg.evaluate("shownN = null; loadStatus()"); settle(pg)
    ok(pg.evaluate("S.cur.id") == ids[0], "an old click is not acted on by a window opened afterwards")
    show.update(n=8, age=0.2)                             # the notification is clicked: the window comes to the front
    pg.evaluate("dispatchEvent(new Event('focus'))")
    ok(until(pg, f"S.cur && S.cur.id === '{ids[-1]}'"), f"clicking the notification opens that game in the open window at once: {pg.evaluate('S.cur && S.cur.id')}")
    pg.evaluate(f"openGame('{ids[0]}')"); until(pg, f"S.cur && S.cur.id === '{ids[0]}'")
    pg.evaluate("loadStatus()"); settle(pg)
    ok(pg.evaluate("S.cur.id") == ids[0], "...once: the same click does not pull you back to it later")
    pg.evaluate("shownN = null"); show.update(n=9, age=1.0)
    pg.evaluate("loadStatus()")
    ok(until(pg, f"S.cur && S.cur.id === '{ids[-1]}'"), "a window opened by the click opens that game too")
    # a game that has just been saved comes to the front by itself, whatever was open: another game, the Clips tab
    pg.unroute("**/api/status")
    saved = {"show": None}
    pg.route("**/api/status", lambda r: r.fulfill(json={"recorder": True, "state": "waiting", **({"show": saved["show"]} if saved["show"] else {})}))
    pg.evaluate("shownN = null; loadStatus()"); settle(pg)
    pg.evaluate(f"openGame('{ids[0]}')"); until(pg, f"S.cur && S.cur.id === '{ids[0]}'")
    pg.click("#tabs button[data-tab=clips]"); settle(pg)
    saved["show"] = {"id": ids[-1], "n": 1, "age": 3600.0}   # (the window was minimised: it only looks an hour later)
    pg.evaluate("loadStatus()")
    ok(until(pg, f"S.cur && S.cur.id === '{ids[-1]}'"), "a game that was just saved opens by itself, also in a window that only looks much later")
    ok(pg.is_visible("#p-games") and pg.evaluate(f"document.querySelector('#glist .item.sel')?.dataset.id === '{ids[-1]}'"),
       "... with History in front and that game selected, as if it had been clicked")
    # ---------- a result that arrives later (asked of the League client) shows at once, in the list and the open game's header
    record = PROJ / "library" / "games" / f"{ids[-1]}.json"
    kept = record.read_text(encoding="utf-8")
    was = json.loads(kept)["result"]
    new = "Lose" if was == "Win" else "Win"
    record.write_text(json.dumps({**json.loads(kept), "result": None}), encoding="utf-8")
    pg.evaluate("loadGames()")               # listed as "?" first
    ok(pg.inner_text("#glist .item.sel .res") == "?", "a game without a result is listed with a question mark")
    record.write_text(json.dumps({**json.loads(kept), "result": new}), encoding="utf-8")
    pg.evaluate("""window.fades = []; document.addEventListener('animationstart', e => fades.push(
        `${e.animationName} ${getComputedStyle(e.target).animationDuration} ${e.target.closest('#title') ? 'header' : 'row'}`))""")
    pg.unroute("**/api/status")
    pg.route("**/api/status", lambda r: r.fulfill(json={"recorder": True, "state": "waiting", "library": 1}))
    pg.evaluate("loadStatus()")              # what the status stream sends when a record has changed (no click, no timer: the page counts as hidden)
    ok(until(pg, f"document.querySelector('#glist .item.sel .res').textContent === '{new}' && document.getElementById('title').textContent.endsWith('{new}')"),
       f"a result filled in later shows without doing anything ({was} -> {new}): {pg.inner_text('#title')!r}")
    until(pg, "fades.some(f => f.startsWith('came') && f.endsWith('header'))")
    got = pg.evaluate("fades")
    ok({"came 0.5s row", "came 0.5s header"} <= set(got), f"... and fades in, in the row and the header: {got}")
    record.write_text(kept, encoding="utf-8")
    pg.evaluate("delete document.hidden")    # (the page looks by itself again)
    b.close()

print("\nconsole/page errors:", errors or "none")
fails = results.count(False); print(f"{results.count(True)} passed, {fails} failed")
raise SystemExit(1 if fails or errors else 0)
