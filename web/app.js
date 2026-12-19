"use strict";
/* ============================================================ helpers */
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const enc = encodeURIComponent;
const label = s => `<span class="t">${s}</span>`;   // every button's text (see .btn in style.css)
// a small square button with only an icon (the rows' Delete / Copy file): what it does is its tooltip
// (ic may be two icons, "copy check": the second shows while the button has the class "alt")
const iconBtn = (act, ic, title, cls = "") => `<button class="btn sm icbtn icon-only${cls}" data-act="${act}" title="${title}" aria-label="${title}">${ic.split(" ").map(i => `<svg class="bi bi-lg" aria-hidden="true"><use href="#i-${i}"/></svg>`).join("")}</button>`;
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function api(path, opts = {}) {
  const o = {...opts, headers: {"X-LolRec": "1", ...(opts.headers || {})}};
  if (o.body && typeof o.body !== "string") { o.body = JSON.stringify(o.body); o.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, o);
  let data = null; try { data = await r.json(); } catch {}
  if (!r.ok) throw new Error((data && data.error) || `${path} -> ${r.status}`);
  return data;
}

// what goes wrong in this page is written to lolrec's log (the same message once)
const reported = new Set();
function report(message) {
  if (reported.has(message) || reported.size >= 20) return;
  reported.add(message);
  api("/api/log", {method: "POST", body: {message}}).catch(() => {});
}
window.addEventListener("error", e => e.message && report(`script error: ${e.message} (${String(e.filename).split("/").pop()}:${e.lineno})`));
window.addEventListener("unhandledrejection", e => report(`unhandled error: ${e.reason && (e.reason.stack || e.reason)}`));

let toastTimer = null;
function toast(msg, bad = false, actions = []) {
  const t = $("#toast"); t.className = bad ? "bad" : ""; t.textContent = "";
  const m = document.createElement("span"); m.className = "grow"; m.textContent = msg; t.append(m);
  for (const a of actions) {
    const b = document.createElement("button"); b.className = "btn sm"; b.innerHTML = label(esc(a.label));
    b.onclick = () => { a.fn(); }; t.append(b);
  }
  // (shown again = put on top again, also over a dialog that was opened since)
  if (t.matches(":popover-open")) t.hidePopover();
  t.showPopover(); clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.hidePopover(), bad ? 7000 : actions.length ? 12000 : 3500);
}

function fmtClock(sec, dec = 0) {
  const neg = sec < 0; sec = Math.abs(sec);
  const scale = 10 ** dec, units = Math.round(sec * scale);
  const whole = Math.floor(units / scale), frac = units % scale;
  const h = Math.floor(whole / 3600), m = Math.floor(whole % 3600 / 60), s = whole % 60;
  let out = h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
  if (dec) out += "." + String(frac).padStart(dec, "0");
  return (neg ? "-" : "") + out;
}
function parseClock(s) {
  s = (s || "").trim(); if (!s) return NaN;
  if (/^\d+(\.\d+)?$/.test(s)) return parseFloat(s);
  const m = s.match(/^(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$/);
  return m ? (+(m[1] || 0)) * 3600 + (+m[2]) * 60 + parseFloat(m[3]) : NaN;
}
function fmtBytes(n) {
  if (n == null) return "?";
  if (n >= 1e12) return (n / 1e12).toFixed(1) + " TB";
  if (n >= 1e9) return (n / 1e9).toFixed(1) + " GB";
  if (n >= 1e6) return Math.round(n / 1e6) + " MB";
  return (n ? Math.max(1, Math.round(n / 1e3)) : 0) + " KB";
}

/* ============================================================ preferences (this browser only) */
const PREF_KEY = "lolrec.prefs";
const prefs = Object.assign({showOthers: false, hidden: [], quality: "balanced", custom: 15,
  sideW: 320, volume: 1, muted: false}, (() => {
  try { return JSON.parse(localStorage.getItem(PREF_KEY)) || {}; } catch { return {}; } })());
function savePrefs() { try { localStorage.setItem(PREF_KEY, JSON.stringify(prefs)); } catch {} }

/* ============================================================ icons
   Champions get their square art (served by our own server, which caches Riot's Data Dragon files). If an
   image is unavailable the tile shows the champion's first letters instead. Turrets, minions and monsters get the game's
   own picture the same way (which one: names.picture; from Community Dragon), else (unknown, offline) a small glyph. */
const GLYPHS = {
  turret:    '<path d="M7 20V10L5 7h14l-2 3v10M9 20v-4h6v4M10 7V4h4v3"/>',
  monster:   '<path d="M5 6c0 5 3 7 7 7s7-2 7-7M8 13l-2 6M16 13l2 6M9.5 9.5h.01M14.5 9.5h.01"/>',
  minion:    '<path d="M12 3l7 4v5c0 4-3 7-7 9-4-2-7-5-7-9V7z"/>',
  inhibitor: '<path d="M12 3l8 9-8 9-8-9z"/>',
  other:     '<circle cx="12" cy="12" r="6"/>',
};
const noArt = new Set();    // champions whose icon could not be loaded (do not ask again until the page is reloaded)
const initials = n => String(n || "?").replace(/[^A-Za-z0-9]/g, "").slice(0, 2) || "?";
function icon(name, kind, size = 22, picture) {
  const t = esc(name || "");
  if (picture && kind && kind !== "champion")
    return `<img class="ic s${size}" alt="" title="${t}" draggable="false" data-k="${esc(kind)}" src="/api/icon/game/${enc(picture)}">`;
  if (!kind || kind === "champion") {
    if (!name) return `<span class="ic fb s${size}">?</span>`;
    if (noArt.has(name)) return `<span class="ic fb s${size}" title="${t}">${esc(initials(name))}</span>`;
    return `<img class="ic s${size}" alt="" title="${t}" draggable="false" data-n="${t}" src="/api/icon/champion/${enc(name)}">`;
  }
  return `<span class="ic gl s${size}" title="${t}"><svg viewBox="0 0 24 24">${GLYPHS[kind] || GLYPHS.other}</svg></span>`;
}
// a broken image (offline, unknown champion) turns into an initials tile (a turret, minion or monster into its glyph)
document.addEventListener("error", e => {
  const el = e.target;
  if (!(el instanceof HTMLImageElement) || !el.classList.contains("ic")) return;
  if (el.dataset.k) {     // the game's picture of a turret/minion/monster: its glyph instead
    el.outerHTML = `<span class="${el.className} gl" title="${esc(el.title)}"><svg viewBox="0 0 24 24">${GLYPHS[el.dataset.k] || GLYPHS.other}</svg></span>`;
    return;
  }
  noArt.add(el.dataset.n);
  const sp = document.createElement("span");
  sp.className = el.className + " fb"; sp.title = el.title; sp.textContent = initials(el.dataset.n);
  el.replaceWith(sp);
}, true);
const iconList = (names, size, kind = "champion") => (names || []).map(n => icon(n, kind, size)).join("");
// always: the one who did it, an arrow, then who/what it was done to (one or several)
function markerIcons(m, size = 22) {
  const d = m.data || {};
  if (!d.killer && !d.victim && !(d.victims && d.victims.length)) return "";
  const victims = d.victims ? d.victims.map(n => icon(n, "champion", size)) : [icon(d.victim, d.victimKind, size, d.victimPicture)];
  return `<span class="icons">${icon(d.killer, d.killerKind || "champion", size, d.killerPicture)}<span class="arrow">&rsaquo;</span>${victims.join("")}</span>`;
}

/* ============================================================ state */
// Marker types the viewer knows how to draw. Unknown types still work (grey, "mine" group, lane 2).
const TYPE_META = {
  kill:            {label: "Kills",         color: "#5cb676", lane: 1, group: "mine"},
  multikill:       {label: "Multikills", color: "#e0a63c", lane: 0, group: "mine"},
  death:           {label: "Deaths",        color: "#d4605a", lane: 2, group: "mine"},
  assist:          {label: "Assists",       color: "#5aa5d2", lane: 2, group: "mine"},
  multikill_other: {label: "Others' multikills", color: "#9a8bd0", lane: 3, group: "others"},
  kill_other:      {label: "Others' kills", color: "#7a808c", lane: 3, group: "others"},
};
const meta = t => TYPE_META[t] || {label: t, color: "#94a3b8", lane: 2, group: "mine"};
const LANE_H = 19;

const S = {
  cfg: {seekLead: 3, clipBefore: 8, clipAfter: 4, ffmpeg: true},
  games: [], cur: null, shown: [], hits: [], hot: null,
  v0: 0, v1: 1,          // visible window of the timeline, in game seconds
  clip: null,            // {a, b} in game seconds
  drag: null, ovdrag: null, pendingSeek: null, lastJob: null,
};
const video = $("#video");
let scrubTarget = null, previewEnd = null, lastClock = "";

/* ------------------------------------------------ time mapping
   Everything is stored in *game time* (what the in-game clock shows). The video file has its own clock:
   video time = game time + offset. (offset > 0 when recording began on the loading screen.) */
const offset = () => (S.cur && S.cur.video && S.cur.video.offset) || 0;
const fps = () => (S.cur && S.cur.video && S.cur.video.fps) || 60;
const v2g = v => v - offset();
function vidDur() { return (S.cur && S.cur.video && isFinite(video.duration) && video.duration > 0) ? video.duration : null; }
function domain() {
  const off = offset(), d0 = Math.max(0, -off), vd = vidDur();
  const d1 = vd != null ? vd - off : ((S.cur && S.cur.duration) || 1);
  return [d0, Math.max(d1, d0 + 1)];
}
// the time of the video frame nearest to game time g (what you will actually land on)
function snapG(g) { const f = fps(), off = offset(); return Math.round((g + off) * f) / f - off; }
function firstFrameG() { const f = fps(), off = offset(); return Math.ceil((Math.max(0, -off) + off) * f - 1e-6) / f - off; }
function startV() { const f = fps(); return (Math.ceil(offset() * f - 1e-6) + 0.5) / f; }
function frameCenter(v) { const f = fps(); return (Math.floor(Math.max(0, v) * f + 1e-6) + 0.5) / f; }

function clampView() {
  const [d0, d1] = domain(), minW = Math.min(0.4, d1 - d0);
  let w = clamp(S.v1 - S.v0, minW, d1 - d0);
  if (S.v0 < d0) S.v0 = d0;
  if (S.v0 + w > d1) S.v0 = d1 - w;
  S.v1 = S.v0 + w;
}
function fitView() { [S.v0, S.v1] = domain(); }
function zoomed() { const [d0, d1] = domain(); return S.v1 - S.v0 < (d1 - d0) - 0.01; }

/* ============================================================ games list / storage */
let glistHtml = null;
async function loadGames() {
  const before = S.games || [];
  S.games = await api("/api/games");
  // games whose Win / Lose arrived just now, after they were listed as "?": it fades in
  const came = S.games.filter(g => g.result && before.some(o => o.id === g.id && !o.result && o.status !== "recording")).map(g => g.id);
  const html = S.games.map(g => {
    const cls = g.result === "Win" ? "win" : g.result === "Lose" ? "lose" : "";
    const status = g.status === "recording" ? "Recording..." : g.status === "interrupted" ? "Interrupted" : (g.result || "?");
    const badge = g.bestTier >= 2 ? `<span class="badge">${esc(g.bestLabel)}${g.pentas > 1 ? " x" + g.pentas : ""}</span>` : "";
    const second = [g.mode, (g.startedAt || "").replace("T", " ").slice(0, 16), g.duration ? fmtClock(g.duration) : "", g.hasVideo ? fmtBytes(g.sizeBytes) : "no video"]
      .filter(Boolean).map(esc).join(" &middot; ");
    return `<div class="item game" data-id="${esc(g.id)}">
      ${icon(g.champion || "", "champion", 44)}
      <div class="body">
        <div class="r1"><span class="champ">${esc(g.champion || "Unknown")}</span><span class="res ${cls}">${esc(status)}</span>${badge}<span class="kda">${esc(g.kda || "")}</span></div>
        <div class="r2"><span class="sub">${second}</span><span class="acts">${iconBtn("del", "bin", "Delete", " danger")}</span></div>
      </div></div>`;
  }).join("") || '<div class="item sub">No games recorded yet.</div>';
  // the rows are made anew only when something in them changed: made anew every 10 s, they took away a click that was
  // being made on one of them (the row pressed was gone by the time the button came up)
  if (html !== glistHtml || !$("#glist").childElementCount) {
    glistHtml = html; $("#glist").innerHTML = html;
    if (typeof refitSide === "function") refitSide();
  }
  const id = S.cur && S.cur.id;
  document.querySelectorAll("#glist .item").forEach(e => e.classList.toggle("sel", e.dataset.id === id));
  // the header says what the row says (a game's result can arrive later, see lolrec/clientresult.py)
  if (id && S.games.some(g => g.id === id)) renderHeader(came.includes(id));
  document.querySelectorAll("#glist .item").forEach(e => { if (came.includes(e.dataset.id)) fadeIn(e.querySelector(".res")); });
}

// the same half second as the copy button's tick takes to fade (style.css)
function fadeIn(el) {
  el.classList.add("came");
  setTimeout(() => el.classList.remove("came"), 500);
}

function setMeter(el, frac) {
  if (frac == null) { el.hidden = true; return; }
  el.hidden = false; el.firstElementChild.style.width = clamp(frac * 100, 0, 100) + "%";
  el.classList.toggle("over", frac > 1); el.classList.toggle("near", frac <= 1 && frac >= 0.9);
}

async function loadStorage() {
  const u = await api("/api/storage"), n = u.games, parts = [], fracs = [];
  if (u.maxGames) { parts.push(`${n} of ${u.maxGames} games`); fracs.push(n / u.maxGames); }
  else parts.push(`${n} game${n === 1 ? "" : "s"}`);
  if (u.maxGb) { parts.push(`${fmtBytes(u.usedBytes)} of ${u.maxGb} GB`); fracs.push(u.usedBytes / (u.maxGb * 1e9)); }
  else parts.push(fmtBytes(u.usedBytes));
  $("#storageText").innerHTML = esc(parts.join(" · ")) + (u.freeBytes != null ? `<br>${esc(fmtBytes(u.freeBytes))} free on disk` : "");
  const frac = fracs.length ? Math.max(...fracs) : null;
  setMeter($("#storageMeter"), frac);
  $("#storage").title = frac != null && frac > 1 ? "Over your limit - the oldest games are deleted after the next recorded game (or use Settings > Clean up now)." : "";
}

async function refreshLists() { await loadGames(); await loadStorage(); }

/* ============================================================ recorder status (when lolrec runs with its recorder)
   lolrec sends it the moment it changes (an event stream that the browser keeps open, and opens again by itself after
   lolrec restarts); loadStatus() looks once (when the window comes to the front). One at a time, in the order they came. */
let recWas = null, openTries = 0, libSeen = 0, shownN = null, showTries = 0, showing = false, statusQueue = Promise.resolve();
const gotStatus = s => (statusQueue = statusQueue.then(() => useStatus(s)).catch(() => {}));
async function loadStatus() { let s; try { s = await api("/api/status"); } catch { return; } return gotStatus(s); }
function followStatus() {
  const es = new EventSource("/api/status/events");
  es.onmessage = e => { let s; try { s = JSON.parse(e.data); } catch { return; } gotStatus(s); };
  // (the browser opens it again by itself when the connection is lost, but not after an error answer: then this does)
  es.onerror = () => { if (es.readyState === EventSource.CLOSED) setTimeout(followStatus, 3000); };
}
async function useStatus(s) {
  // A game was just saved, or its "Game saved" notification was clicked: that game comes to the front, as if it had been
  // clicked in History. Each request is acted on once; one from before this window was opened only while it is fresh.
  // (shownN: null = not looked yet, "" = looked and there was none, so whatever comes later is new however late we see it.)
  const ask = s.show ? `${s.show.n}:${s.show.id}` : "";
  if (!s.show) { if (shownN === null) shownN = ""; }
  else if (ask !== shownN && !showing) {
    const fresh = shownN !== null || s.show.age < 30;
    showing = true;
    try {
      let done = !fresh;
      if (fresh) {
        try { await refreshLists(); } catch {}
        const id = s.show.id;
        if (S.games.some(g => g.id === id)) {
          if ($("#dlgClip").open) $("#dlgClip").close();
          showTab("games");
          if (S.cur?.id !== id) await openGame(id);
          done = S.cur?.id === id;
          if (done) [...document.querySelectorAll("#glist .item")].find(e => e.dataset.id === id)?.scrollIntoView({block: "nearest"});
        }
      }
      if (done || ++showTries >= 3) { shownN = ask; showTries = 0; }   // (lolrec may be restarting: else again at the next look)
    } finally { showing = false; }
  }
  // a game's record changed in the background (its Win / Lose arrived): the list and the header show it at once
  if ((s.library || 0) !== libSeen) {
    try { await refreshLists(); libSeen = s.library || 0; } catch {}
  }
  const box = $("#recStatus"), warn = $("#recWarn"), st = s.state;
  box.hidden = !s.recorder;
  warn.hidden = !(s.recorder && s.warning); warn.textContent = s.warning || "";
  if (s.recorder) {
    const what = st === "recording" ? `Recording ${s.champion || "a game"}${s.mode ? " · " + s.mode : ""}`
      : st === "loading" ? "Recording · loading screen" : st === "saving" ? "Saving the game..."
      : st === "waiting" ? "Recorder on · waiting for a game" : "The recorder is not running - see the log (tray menu)";
    $("#recText").textContent = what; box.title = what;
    box.classList.toggle("rec", st === "recording" || st === "loading"); box.classList.toggle("off", !st);
  }
  // a game just finished: show it in the list right away (and open it if nothing else is open)
  if (recWas && recWas !== "waiting" && st === "waiting") {
    try { await refreshLists(); } catch { return; }   // (lolrec may be restarting: try again at the next look)
    if (!S.cur && S.games.length) {
      await openGame(S.games[0].id);
      if (!S.cur && ++openTries < 3) return;          // (the same for the game itself, but not for ever)
    }
  }
  openTries = 0;
  if (st) recWas = st;     // (no state = lolrec has just restarted and its recorder has not reported yet: what it was doing before still counts)
}

function unloadVideo() { video.pause(); video.removeAttribute("src"); video.load(); }

// Ask before deleting, in the app's own style. Resolves true only for the Delete button (Esc, Cancel, outside = no).
function ask(title, text) {
  const dlg = $("#dlgAsk");
  if (dlg.open) return Promise.resolve(false);
  $("#askTitle").textContent = title; $("#askText").textContent = text;
  dlg.returnValue = ""; dlg.showModal();
  return new Promise(done => dlg.addEventListener("close", () => done(dlg.returnValue === "ok"), {once: true}));
}

async function deleteGame(id) {
  const g = S.games.find(x => x.id === id); if (!g) return;
  const what = g.hasVideo ? `(${fmtBytes(g.sizeBytes)}) and its video will be moved to the Recycle Bin` : "will be deleted";
  if (!await ask("Delete game?", `This ${g.champion || ""} game ${what}. Clips you made from it are kept.`)) return;
  const wasCurrent = S.cur && S.cur.id === id;
  if (wasCurrent) { unloadVideo(); await sleep(300); }  // Windows will not delete a file that is still open
  try { await api(`/api/games/${enc(id)}`, {method: "DELETE"}); }
  catch (e) { toast(e.message, true); if (wasCurrent) await openGame(id); return; }
  toast(g.hasVideo ? "Game moved to the Recycle Bin" : "Game deleted");
  await refreshLists();
  if (wasCurrent) { S.games.length ? await openGame(S.games[0].id) : clearGame(); }
}

function clearGame() {
  S.cur = null; S.shown = []; S.clip = null;
  $("#title").textContent = "No games yet"; $("#meta").textContent = "Play a game while lolrec is running; it shows up here when it ends."; $("#meta").title = "";
  $("#gameActions").hidden = true; $("#clipPanel").hidden = true; $("#titleIcon").innerHTML = "";
  $("#lanes").innerHTML = ""; $("#ruler").innerHTML = ""; $("#mlist2").innerHTML = ""; $("#chips").innerHTML = ""; $("#mcount").textContent = "";
  $("#ovlayer").innerHTML = ""; $("#clock").textContent = "";
  syncControls();
}

// without a game there is nothing to filter or zoom, and without a video nothing to play: those controls are greyed out
function syncControls() {
  const game = !!S.cur, playable = game && !!video.getAttribute("src") && !video.error;
  $("#main").classList.toggle("nogame", !game);
  for (const id of ["#btnPlay", "#btnMute", "#vol"]) $(id).disabled = !playable;
  for (const id of ["#zin", "#zout", "#zfit"]) $(id).disabled = !game;
}

/* ============================================================ opening a game */
function renderHeader(resultCame = false) {
  const g = S.games.find(x => x.id === S.cur.id) || {};
  const name = g.champion || "Game", title = $("#title");
  if (title.textContent !== name + (g.result ? " - " + g.result : "")) {   // (left alone otherwise: it may be fading in)
    title.textContent = name;
    if (g.result) {
      const res = document.createElement("span"); res.textContent = " - " + g.result; title.append(res);
      if (resultCame) fadeIn(res);
    }
  }
  const about = [g.mode, (S.cur.startedAt || "").replace("T", " ").slice(0, 16), g.duration ? fmtClock(g.duration) : "", g.kda, g.hasVideo ? fmtBytes(g.sizeBytes) : "no video"].filter(Boolean).join(" · ");
  $("#meta").textContent = about; $("#meta").title = about;   // (the title: a narrow window cuts the line off)
  $("#gameActions").hidden = false;
  $("#titleIcon").innerHTML = g.champion ? icon(g.champion, "champion", 44) : "";
}

async function openGame(id, seekG) {
  previewEnd = null; scrubTarget = null; S.clip = null;
  let g;
  try { g = await api(`/api/games/${enc(id)}`); } catch (e) { toast(e.message, true); return; }
  S.cur = g; S.pendingSeek = seekG ?? null;
  document.querySelectorAll("#glist .item").forEach(e => e.classList.toggle("sel", e.dataset.id === id));
  renderHeader();
  const nv = $("#novideo");
  if (g.video && moveBusy) {
    unloadVideo(); video.style.display = "none"; nv.hidden = false;
    nv.textContent = "Your videos are being moved to the new folder. This one plays again when that is done.";
    fitView();
  } else if (g.video) {
    nv.hidden = true; video.style.display = "";
    video.src = `/api/games/${enc(id)}/video`;
    [S.v0, S.v1] = [0, Math.max(1, g.duration || 1)]; S.fitPending = true;
  } else {
    unloadVideo(); video.style.display = "none"; nv.hidden = false;
    nv.textContent = g.status === "recording" ? "This game is still being recorded." : "No video for this game (events only).";
    fitView();
  }
  syncControls(); renderAll();
  if (!g.video && S.pendingSeek != null) { ensureVisible(S.pendingSeek); S.pendingSeek = null; }
}

function onVideoMeta() {
  if (!S.cur) return;
  if (S.fitPending || !zoomed()) { fitView(); S.fitPending = false; }  // fit once the real video length is known
  clampView(); renderTimeline();
  if (S.pendingSeek != null) { const g = S.pendingSeek; S.pendingSeek = null; seekToG(g - S.cfg.seekLead, g); }
  else if (offset() > 0 && video.currentTime < offset() - 0.02) video.currentTime = startV();  // skip the loading screen
}
video.addEventListener("loadedmetadata", onVideoMeta);
video.addEventListener("durationchange", onVideoMeta);
video.addEventListener("error", () => {
  if (!video.getAttribute("src")) return;
  const err = video.error || {};
  report(`video did not play: ${video.getAttribute("src")} (error ${err.code}: ${err.message})`);
  const nv = $("#novideo"); nv.hidden = false; video.style.display = "none";
  nv.textContent = "This video file could not be played. It may be damaged (for example if lolrec or Windows stopped while it was being recorded).";
  syncControls();
});

/* ============================================================ filters */
function isVisible(m) {
  const mt = meta(m.type);
  if (mt.group === "others" && !prefs.showOthers) return false;
  if (mt.group !== "others" && prefs.hidden.includes(m.type)) return false;
  return true;
}
function renderFilters() {
  const counts = {}; S.cur.markers.forEach(m => counts[m.type] = (counts[m.type] || 0) + 1);
  const order = Object.keys(TYPE_META);   // kills (with multikills), deaths, assists - the same order as K / D / A
  const rank = t => { const i = order.indexOf(t); return i < 0 ? 99 : i; };
  const mine = Object.keys(counts).filter(t => meta(t).group !== "others").sort((a, b) => rank(a) - rank(b));
  const chip = t => `<button class="tog${prefs.hidden.includes(t) ? "" : " on"}" data-t="${esc(t)}" style="--c:${meta(t).color}">${label(`${esc(meta(t).label)} <small>${counts[t]}</small>`)}</button>`;
  // kills and multikills are one split button: two halves, each switched on its own
  const split = counts.kill && counts.multikill;
  $("#chips").innerHTML = mine.map(t => !split ? chip(t) : t === "kill" ? `<span class="split">${chip("kill")}${chip("multikill")}</span>` : t === "multikill" ? "" : chip(t)).join("")
    || '<span class="sub">No events in this game</span>';
  const others = Object.keys(counts).filter(t => meta(t).group === "others").reduce((n, t) => n + counts[t], 0);
  const tg = $("#tgOthers");
  tg.innerHTML = label(`Others' events <small>${others}</small>`); tg.classList.toggle("on", prefs.showOthers); tg.disabled = !others;
}
function applyFilters() { S.shown = S.cur.markers.filter(isVisible); renderFilters(); renderTimeline(); renderList(); }
function renderAll() { if (!S.cur) return; applyFilters(); renderClipPanel(); }

function renderList() {
  $("#mcount").textContent = `${S.shown.length} shown`;
  // (no gold multikill number here: the text already says "Penta Kill"; the timeline markers keep it)
  $("#mlist2").innerHTML = S.shown.map((m, i) => `<div class="mrow" data-i="${i}" title="${esc(m.label)}">
    <span class="sw" style="background:${meta(m.type).color}"></span><span class="mt">${fmtClock(m.t)}</span>
    ${markerIcons(m, 22) || '<span class="icons"></span>'}
    <span class="lb">${esc(m.label)}</span>
    ${S.cur.video ? '<button class="btn sm cut" data-cut title="Make a clip around this"><span class="t">Clip</span></button>' : ""}</div>`).join("");
  S.activeIdx = -2; S.needsCenter = true; wake();
}

/* ------------------------------------------------ "now playing" event, like live captions
   The event the video has reached is highlighted. The list follows it (centered) unless you are using the list:
   the pointer is over it, or you scrolled it by hand (then a "Follow video" button appears).
   Before the first event nothing is highlighted, but the list still follows the video: to its top (the first row);
   after the last event, the last row is the current one, which puts the list at its end. */
const evList = $("#mlist2");
let listHover = false, manualUntil = 0;
const canFollow = () => !listHover && performance.now() > manualUntil;
function activeIndex(g) {
  if (g == null || !S.shown.length) return -1;
  const p = S.pin;                 // you just clicked an event: it counts as "current" while the lead-in plays
  if (p) {
    const i = S.shown.indexOf(p);
    if (i >= 0 && g < p.t && g >= p.t - S.cfg.seekLead - 1) return i;
    S.pin = null;
  }
  let k = -1; for (let i = 0; i < S.shown.length; i++) if (S.shown[i].t <= g + 0.02) k = i;
  return k;
}
// the row the list follows: the current event, or the first row before the first event (-2 = not worked out yet)
const followRow = () => evList.children[S.activeIdx === -1 ? 0 : S.activeIdx];
function centerActive(smooth = true) {
  const row = followRow(); if (!row) return;
  const top = row.offsetTop - (evList.clientHeight - row.offsetHeight) / 2;
  evList.scrollTo({top: Math.max(0, Math.round(top)), behavior: smooth ? "smooth" : "auto"});
  S.needsCenter = false;
}
function updateActive(g) {
  const i = activeIndex(g);
  if (i !== S.activeIdx) {
    const old = evList.children[S.activeIdx], nw = evList.children[i];
    if (old) old.classList.remove("now");
    if (nw) nw.classList.add("now");
    S.activeIdx = i; S.needsCenter = true;
  }
  if (S.needsCenter && canFollow()) centerActive();
  updateFollowBtn();
}
// when the current event is out of view and you are not being followed, a button at the edge of the list (the side the
// video's position is on) brings you back
function updateFollowBtn() {
  const btn = $("#btnFollow"), row = followRow();
  if (!row || canFollow()) { btn.hidden = true; return; }
  const top = row.offsetTop - evList.scrollTop, bottom = top + row.offsetHeight;
  const above = bottom <= 4, below = top >= evList.clientHeight - 4;
  btn.hidden = !(above || below);
  // only touch the button when its side changes: this runs every frame, and a label rebuilt while it was being pressed
  // made the browser drop the click (it only worked when pressed beside the words)
  const side = above ? "top" : "bottom";
  if (!btn.hidden && btn.dataset.side !== side) {
    btn.dataset.side = side; btn.className = "btn " + side; btn.innerHTML = label((above ? "\u2191 " : "\u2193 ") + "Follow video");
  }
}
// a short fade at a list's top / bottom edge while there are more rows that way (History, Clips, Events)
function updateFades(list) {
  const w = list.parentElement, t = list.scrollTop;
  w.classList.toggle("up", t > 1);
  w.classList.toggle("down", t + list.clientHeight < list.scrollHeight - 1);
  w.style.setProperty("--gut", (list.offsetWidth - list.clientWidth) + "px");
  const last = list.lastElementChild;
  w.classList.toggle("full", !!last && last.offsetTop + last.offsetHeight >= list.clientHeight);
}
// looked at again whenever a list is scrolled, resized (or shown) or filled anew
for (const list of [evList, $("#glist"), $("#clist")]) {
  const update = () => updateFades(list);
  list.addEventListener("scroll", update, {passive: true});
  new ResizeObserver(update).observe(list);
  new MutationObserver(update).observe(list, {childList: true});
}
evList.addEventListener("scroll", () => updateFollowBtn(), {passive: true});
// "over the list" includes the Follow video button floating on it: counted on the list alone, pointing at the button was
// leaving the list, so (more than 6 s after a scroll, video playing) the button hid, the pointer was over the list again,
// the button came back, and so on - a fast flicker
$("#evwrap").addEventListener("mouseenter", () => { listHover = true; wake(); });
$("#evwrap").addEventListener("mouseleave", () => { listHover = false; wake(); });
const userScrolled = () => { manualUntil = performance.now() + 6000; };
evList.addEventListener("wheel", userScrolled, {passive: true});
evList.addEventListener("touchmove", userScrolled, {passive: true});
evList.addEventListener("pointerdown", e => { if (e.target === evList) userScrolled(); });   // the scrollbar itself
$("#btnFollow").onclick = () => { manualUntil = 0; listHover = false; S.needsCenter = true; centerActive(); $("#btnFollow").hidden = true; };

/* ============================================================ timeline rendering */
const laneOf = m => { const mt = meta(m.type); return mt.group === "others" ? 3 : mt.lane; };
const viewW = () => $("#lanes").clientWidth || 800;
const pct = g => ((g - S.v0) / (S.v1 - S.v0)) * 100;

function renderTimeline() {
  if (!S.cur) return;
  clampView(); renderRuler(); renderLanes(); renderBand(); renderOverview(); placePlayhead(currentG());
}

function renderRuler() {
  const el = $("#ruler"), W = viewW(), span = S.v1 - S.v0, pps = W / span;
  const steps = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
  const step = steps.find(s => s * pps >= 90) || 3600;
  const dec = step >= 1 ? 0 : Math.ceil(-Math.log10(step) - 1e-9);
  let html = "";
  const sub = step / 5;
  if (sub * pps >= 7) {
    for (let i = Math.ceil(S.v0 / sub); i <= Math.floor(S.v1 / sub); i++) {
      if (i % 5 === 0) continue;
      html += `<i class="tk" style="left:${pct(i * sub)}%"></i>`;
    }
  }
  for (let i = Math.ceil(S.v0 / step - 1e-9); i <= Math.floor(S.v1 / step + 1e-9); i++) {
    const t = i * step;
    const text = fmtClock(t, dec), end = pct(t) / 100 * W + 3 + text.length * 6.1 > W;   // (6.1px: a digit of the ruler's font)
    html += `<i class="tk maj" style="left:${pct(t)}%"></i><span class="tl${end ? " end" : ""}" style="left:${pct(t)}%">${text}</span>`;
  }
  el.innerHTML = html;
}

function renderLanes() {
  const el = $("#lanes"), W = viewW(), span = S.v1 - S.v0;
  S.hits = []; S.hot = null; let html = "";
  for (const m of S.shown) {
    const t1 = m.tEnd ?? m.t;
    if (t1 < S.v0 - 2 || m.t > S.v1 + 2) continue;
    const mt = meta(m.type), lane = laneOf(m);
    const x0 = (m.t - S.v0) / span * W, x1 = (t1 - S.v0) / span * W;
    let left, w;
    if (m.tier) { left = x0; w = Math.max(x1 - x0, 14); } else { w = 5; left = x0 - 2.5; }
    const k = S.hits.length;
    S.hits.push({m, x0: left, x1: left + w, lane});
    html += `<div class="mk${m.tier ? " sp" : ""}${mt.group === "others" ? " oth" : ""}" data-k="${k}" style="left:${left}px;width:${w}px;top:${lane * LANE_H + 4}px;background:${mt.color}">${m.tier || ""}</div>`;
  }
  el.innerHTML = html;
}

function renderBand() {
  const band = $("#clipband");
  if (!S.clip) { band.hidden = true; return; }
  const {a, b} = S.clip;
  band.hidden = false;
  const l = clamp(pct(a), 0, 100), r = clamp(pct(b), 0, 100);
  band.style.left = l + "%"; band.style.width = Math.max(0, r - l) + "%";
  band.querySelector(".a").style.display = (a >= S.v0 && a <= S.v1) ? "" : "none";
  band.querySelector(".b").style.display = (b >= S.v0 && b <= S.v1) ? "" : "none";
  band.style.display = (b < S.v0 || a > S.v1) ? "none" : "";
}

function renderOverview() {
  const [d0, d1] = domain(), span = d1 - d0;
  const p = g => clamp((g - d0) / span * 100, 0, 100);
  $("#ovlayer").innerHTML = S.shown.map(m => `<i style="left:${p(m.t)}%;background:${meta(m.type).color}"></i>`).join("");
  const w = $("#ovwin"); w.style.left = p(S.v0) + "%"; w.style.width = Math.max(0.5, p(S.v1) - p(S.v0)) + "%";
  const c = $("#ovclip");
  if (S.clip) { c.hidden = false; c.style.left = p(S.clip.a) + "%"; c.style.width = Math.max(0.3, p(S.clip.b) - p(S.clip.a)) + "%"; } else c.hidden = true;
}

function currentG() {
  // (a press on a marker is not a scrub until the pointer moves: the video stays where it is, and so do playhead and list)
  if (S.drag && S.drag.kind === "scrub" && S.drag.moved && S.drag.g != null) return S.drag.g;
  return S.cur && S.cur.video ? v2g(video.currentTime || 0) : null;
}
function placePlayhead(g) {
  const ph = $("#playhead"), op = $("#ovplay");
  if (g == null || !S.cur) { ph.style.display = "none"; op.style.display = "none"; return; }
  // game second 0's frame centre can sit a hair before second 0 (e.g. 2.392 vs offset 2.394): keep it on the timeline
  const [d0, d1] = domain(); g = clamp(g, d0, d1);
  const inView = g >= S.v0 && g <= S.v1;
  ph.style.display = inView ? "" : "none"; if (inView) ph.style.left = pct(g) + "%";
  op.style.display = ""; op.style.left = clamp((g - d0) / (d1 - d0) * 100, 0, 100) + "%";
}

function ensureVisible(g) {
  if (g >= S.v0 && g <= S.v1) return;
  const w = S.v1 - S.v0; S.v0 = g - w / 2; S.v1 = S.v0 + w; clampView(); renderTimeline();
}

/* ============================================================ timeline interaction */
const tl = $("#tl");
const xToG = cx => { const r = $("#lanes").getBoundingClientRect(); return S.v0 + clamp((cx - r.left) / r.width, 0, 1) * (S.v1 - S.v0); };

function hitAt(cx, cy) {
  const r = $("#lanes").getBoundingClientRect();
  if (cy < r.top - 1) return null;  // the ruler is for scrubbing, not for marker tooltips
  const x = cx - r.left, lane = Math.floor((cy - r.top - 4) / LANE_H);
  let best = null, bs = 1e9;
  for (const h of S.hits) {
    const dx = x < h.x0 ? h.x0 - x : x > h.x1 ? x - h.x1 : 0;
    if (dx > 6) continue;
    const sc = dx + (h.lane === lane ? 0 : 8);
    if (sc < bs) { bs = sc; best = h; }
  }
  return best;
}
function setHot(h) {
  const el = $("#lanes");
  if (S.hot != null) { const o = el.querySelector(`[data-k="${S.hot}"]`); if (o) o.classList.remove("hot"); }
  S.hot = h ? S.hits.indexOf(h) : null;
  if (S.hot != null && S.hot >= 0) { const n = el.querySelector(`[data-k="${S.hot}"]`); if (n) n.classList.add("hot"); }
}

function updateHover(e) {
  const gs = snapG(xToG(e.clientX)), line = $("#hoverline"), tip = $("#tip");
  const hit = S.drag ? null : hitAt(e.clientX, e.clientY);
  setHot(hit);
  line.hidden = false; line.style.left = pct(gs) + "%";
  if (hit) {
    const m = hit.m, d = m.data || {};
    const second = d.victims ? `${d.kills} kills: ${d.victims.join(", ")}` : `click: jump ${S.cfg.seekLead} s before`;
    tip.innerHTML = `${markerIcons(m, 20)}<b>${esc(m.label)}</b> <span class="mono">${fmtClock(m.t, 1)}</span><span class="s">${esc(second)}</span>`;
  } else {
    tip.innerHTML = `<b>${fmtClock(gs, 3)}</b>` + (S.drag ? "" : '<span class="s">click to jump here</span>');
  }
  tip.hidden = false;
  const W = $("#tlin").clientWidth, x = pct(gs) / 100 * W, w = tip.offsetWidth;
  tip.style.left = (x + 14 + w > W ? Math.max(0, x - 14 - w) : x + 14) + "px";
  tl.style.cursor = clipHandleAt(e.clientX) ? "ew-resize" : "pointer";
}
function hideHover() { $("#hoverline").hidden = true; $("#tip").hidden = true; setHot(null); }

function clipHandleAt(cx) {
  if (!S.clip) return null;
  const r = $("#lanes").getBoundingClientRect(), span = S.v1 - S.v0;
  const xa = r.left + (S.clip.a - S.v0) / span * r.width, xb = r.left + (S.clip.b - S.v0) / span * r.width;
  const da = Math.abs(cx - xa), db = Math.abs(cx - xb);
  if (Math.min(da, db) > 7) return null;
  return da <= db ? "a" : "b";
}

function scrubTo(g) {
  if (!S.cur || !S.cur.video) return;
  S.drag.g = g; scrubTarget = frameCenter(g + offset()); placePlayhead(g); wake();
}

tl.addEventListener("pointerdown", e => {
  if (e.button !== 0 || !S.cur) return;
  tl.setPointerCapture(e.pointerId);
  const g = xToG(e.clientX), which = clipHandleAt(e.clientX);
  if (which) { S.drag = {kind: "clip", which}; return; }
  const hit = hitAt(e.clientX, e.clientY);
  S.drag = {kind: "scrub", x0: e.clientX, hit, moved: !hit, g};
  previewEnd = null;
  if (!hit) scrubTo(g);   // seek immediately on press, then keep following while dragging
  updateHover(e);
});
tl.addEventListener("pointermove", e => {
  if (!S.cur) return;
  const d = S.drag;
  if (d) {
    const g = xToG(e.clientX);
    if (d.kind === "clip") setClipEdge(d.which, snapG(g));
    else if (d.moved || Math.abs(e.clientX - d.x0) >= 4) { d.moved = true; scrubTo(g); }
  }
  updateHover(e);
});
function endDrag() {
  const d = S.drag; S.drag = null; if (!d || d.kind !== "scrub" || !S.cur) return;
  if (d.hit && !d.moved) seekToMarker(d.hit.m);
  else if (d.g != null && S.cur.video) { scrubTarget = null; video.currentTime = frameCenter(d.g + offset()); }
}
tl.addEventListener("pointerup", endDrag);
tl.addEventListener("pointercancel", endDrag);
tl.addEventListener("pointerleave", () => { if (!S.drag) hideHover(); });
tl.addEventListener("wheel", e => {
  if (!S.cur || e.ctrlKey) return;                                    // Ctrl + wheel zooms the window, as everywhere
  e.preventDefault();
  const [d0, d1] = domain(), w = S.v1 - S.v0, unit = e.deltaMode === 1 ? 33 : 1;
  if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
    const d = (e.deltaX || e.deltaY) * unit / viewW() * w; S.v0 += d; S.v1 += d;
  } else zoomAt(xToG(e.clientX), Math.exp(e.deltaY * unit * 0.0015));
  clampView(); renderTimeline();
}, {passive: false});

function zoomAt(gc, factor) {
  const [d0, d1] = domain(), w = S.v1 - S.v0, nw = clamp(w * factor, Math.min(0.4, d1 - d0), d1 - d0), f = (gc - S.v0) / w;
  S.v0 = gc - f * nw; S.v1 = S.v0 + nw; clampView(); renderTimeline();
}
function zoomButton(factor) { const g = currentG(); zoomAt(g != null && g >= S.v0 && g <= S.v1 ? g : (S.v0 + S.v1) / 2, factor); }
$("#zin").onclick = () => zoomButton(0.5);
$("#zout").onclick = () => zoomButton(2);
$("#zfit").onclick = () => { fitView(); renderTimeline(); };

// overview strip: drag the window to pan, click elsewhere to centre it there
const ov = $("#overview");
const ovToG = cx => { const [d0, d1] = domain(), r = ov.getBoundingClientRect(); return d0 + clamp((cx - r.left) / r.width, 0, 1) * (d1 - d0); };
function moveView(v0) { const w = S.v1 - S.v0; S.v0 = v0; S.v1 = v0 + w; clampView(); renderTimeline(); }
ov.addEventListener("pointerdown", e => {
  if (!S.cur) return; ov.setPointerCapture(e.pointerId);
  const g = ovToG(e.clientX), w = S.v1 - S.v0;
  if (g >= S.v0 && g <= S.v1) S.ovdrag = {off: g - S.v0}; else { S.ovdrag = {off: w / 2}; moveView(g - w / 2); }
});
ov.addEventListener("pointermove", e => { if (S.ovdrag) moveView(ovToG(e.clientX) - S.ovdrag.off); });
ov.addEventListener("pointerup", () => S.ovdrag = null);
ov.addEventListener("pointercancel", () => S.ovdrag = null);
window.addEventListener("resize", () => { if (S.cur) renderTimeline(); });

/* ============================================================ playback + our own controls
   The <video> has no native controls. Click it to play/pause; the right-click menu is disabled so the browser's
   "Show all controls" cannot bring them back. Volume only affects this viewer - exported clips are cut from the file. */
function togglePlay() { video.paused ? video.play().catch(() => {}) : video.pause(); }
function toggleFullscreen() {
  if (document.fullscreenElement) document.exitFullscreen(); else $("#stage").requestFullscreen && $("#stage").requestFullscreen().catch(() => {});
}
function setMuted(m) {
  // unmuting after the slider was dragged to 0: bring back the last volume you had (not 0)
  if (!m && video.volume === 0) { video.volume = clamp(Number(prefs.lastVolume) || 1, 0.01, 1); prefs.volume = video.volume; }
  video.muted = m; prefs.muted = m; savePrefs(); syncVolumeUI();
}
const toggleMute = () => setMuted(!(video.muted || video.volume === 0));
function syncVolumeUI() {
  const lv = video.muted ? 0 : video.volume;
  $("#vol").value = lv; $("#vol").style.setProperty("--v", lv);
  // Mute shows the current state (unlike Play): speaker with waves = sound on, speaker with X = silent (muted or volume 0)
  const silent = video.muted || video.volume === 0, mb = $("#btnMute");
  mb.classList.toggle("alt", silent); mb.title = silent ? "Unmute (M)" : "Mute (M)"; mb.setAttribute("aria-label", silent ? "Unmute" : "Mute");
  $("#btnPlay").classList.toggle("alt", !video.paused);                      // alt = "Pause" + two bars
}
video.addEventListener("click", togglePlay);
video.addEventListener("play", syncVolumeUI); video.addEventListener("pause", syncVolumeUI);
video.addEventListener("volumechange", syncVolumeUI);
$("#btnPlay").onclick = e => { togglePlay(); e.currentTarget.blur(); };
$("#btnMute").onclick = e => { toggleMute(); e.currentTarget.blur(); };
$("#vol").addEventListener("input", e => {
  const v = +e.target.value; video.volume = v; video.muted = v === 0 ? true : false;
  prefs.volume = v; prefs.muted = video.muted; savePrefs();
});
// remember the volume you settled on (where you let go, or where a drag to 0 started), for Unmute
$("#vol").addEventListener("pointerdown", () => { if (!video.muted && video.volume > 0) { prefs.lastVolume = video.volume; savePrefs(); } });
$("#vol").addEventListener("change", e => { if (+e.target.value > 0) { prefs.lastVolume = +e.target.value; savePrefs(); } e.target.blur(); });
// let go of focus when the mouse button comes up, even if the value didn't change (a click on the knob alone):
// the gold focus outline is only for while you drag (keyboard Tab focus still keeps it)
$("#vol").addEventListener("pointerup", e => e.target.blur());
$("#vol").addEventListener("lostpointercapture", e => e.target.blur());
// saved prefs can be anything (old versions, hand edits): fall back to sane values instead of breaking the player
const volPref = (x, dflt) => { const n = Number(x); return x !== null && x !== "" && Number.isFinite(n) ? clamp(n, 0, 1) : dflt; };
prefs.volume = volPref(prefs.volume, 1); prefs.lastVolume = volPref(prefs.lastVolume, undefined); prefs.muted = prefs.muted === true; savePrefs();
video.volume = prefs.volume; video.muted = prefs.muted; syncVolumeUI();

// mouse wheel over the slider: 5% per notch; never scrolls the page or zooms the timeline
function setVolume(v) {
  v = Math.round(clamp(v, 0, 1) * 100) / 100;
  video.volume = v; video.muted = v === 0;
  prefs.volume = v; prefs.muted = video.muted; savePrefs(); syncVolumeUI();
}
let lastWheel = 0;
$("#vol").addEventListener("wheel", e => {
  if (e.ctrlKey) return;
  e.preventDefault(); e.stopPropagation();
  const cur = video.muted ? 0 : video.volume;
  // notches less than 0.6 s apart are one scroll; remember where it started, so Unmute after wheeling to 0 goes back there
  if (performance.now() - lastWheel > 600 && cur > 0) prefs.lastVolume = cur;
  lastWheel = performance.now();
  setVolume(cur + (e.deltaY < 0 ? 0.05 : e.deltaY > 0 ? -0.05 : 0));
}, {passive: false});


function seekToG(g, ensureG) {
  if (!S.cur || !S.cur.video) return;
  const [d0] = domain(); g = Math.max(d0, g);
  ensureVisible(Math.min(g, ensureG ?? g));
  video.currentTime = frameCenter(g + offset());
  video.play().catch(() => {});
}
function seekToMarker(m) { S.pin = m; seekToG(m.t - S.cfg.seekLead, m.t); }

function stops() {
  const [d0] = domain(), off = offset(), st = [d0 + off];
  for (const m of S.shown) st.push(Math.max(d0, m.t - S.cfg.seekLead) + off);
  const vd = vidDur(); if (vd) st.push(vd);
  st.sort((a, b) => a - b);
  return st.filter((v, i) => i === 0 || v - st[i - 1] > 0.05);
}
function jump(dir) {
  if (!S.cur || !S.cur.video) return;
  const now = video.currentTime, st = stops(), vd = vidDur();
  let target = null;
  if (dir > 0) target = st.find(v => v > now + 0.5) ?? null;
  else { for (const v of st) if (v < now - 1.5) target = v; if (target == null) target = st[0]; }
  if (target == null) return;
  const atEnd = vd != null && target >= vd - 0.05;
  ensureVisible(v2g(target));
  video.currentTime = atEnd ? vd : frameCenter(target);
  if (!atEnd) video.play().catch(() => {});
}
function stepFrame(dir) {
  if (!S.cur || !S.cur.video) return;
  video.pause(); const f = fps(), k = Math.floor(video.currentTime * f + 1e-6);
  video.currentTime = Math.max(0, (k + dir + 0.5) / f);
}

/* The playhead, the highlighted event and the clock follow the video: at every frame while something moves (the video
   plays or jumps, the timeline is dragged), else a few times a second. (At every frame all the time, lolrec's window cost
   about 1.5% of a processor core just being on screen - next to a game, on a second monitor.) */
let tickFrame = 0, tickTimer = 0;
function nextTick(moving) {
  if (moving) { clearTimeout(tickTimer); tickTimer = 0; if (!tickFrame) tickFrame = requestAnimationFrame(tick); }
  else if (!tickFrame && !tickTimer) tickTimer = setTimeout(tick, 250);
}
const wake = () => nextTick(true);
for (const type of ["play", "seeking", "seeked", "pause", "loadedmetadata"]) video.addEventListener(type, wake);
function tick() {
  tickFrame = tickTimer = 0;
  if (S.cur && S.cur.video) {
    if (scrubTarget != null && !video.seeking) { video.currentTime = scrubTarget; scrubTarget = null; }
    let g = currentG();
    if (!S.drag && scrubTarget == null && !video.seeking && !video.paused && g < domain()[0] - 0.05) {  // playing into the loading screen
      video.currentTime = domain()[0] > 0 ? frameCenter(domain()[0] + offset()) : startV(); g = domain()[0];
    }
    placePlayhead(g); updateActive(g);
    if (previewEnd != null && video.currentTime >= previewEnd) { video.pause(); previewEnd = null; }
    if (!video.paused && !S.drag && zoomed()) {
      const w = S.v1 - S.v0;
      if (g > S.v1 - 0.05 * w || g < S.v0) { S.v0 = g - 0.1 * w; S.v1 = S.v0 + w; clampView(); renderTimeline(); }
    }
    const txt = `Game ${fmtClock(g > -0.05 ? Math.max(0, g) : g, 2)} · Video ${fmtClock(video.currentTime || 0, 2)} · ${fps().toFixed(fps() % 1 ? 2 : 0)} FPS`;
    if (txt !== lastClock) { lastClock = txt; $("#clock").textContent = txt; }
  } else if (S.cur && lastClock !== "x") { lastClock = "x"; $("#clock").textContent = "No video - events are shown on game time"; }
  nextTick(S.cur && S.cur.video && (!video.paused || video.seeking || S.drag || scrubTarget != null));
}

/* ============================================================ behave like an app, not a web page
   Switched off: the browser's right-click menu, its shortcuts (print, save, find, view source, back/forward...),
   dragging things around and dropping files in. Kept: selecting text, copy/paste, zoom, F5. (Edge's pop-up over selected
   text is a setting of the window's own profile: see lolrec/winsys.py. Ctrl+N/T/W cannot be blocked by a page.) */
document.addEventListener("contextmenu", e => e.preventDefault());
// clips are meant to be dragged out (onto Discord, a folder); nothing else is
document.addEventListener("dragstart", e => { const el = e.target.closest ? e.target : e.target.parentElement; if (!el.closest(".clipitem[draggable=true]")) e.preventDefault(); });
for (const type of ["dragover", "drop"]) document.addEventListener(type, e => e.preventDefault());   // a dropped file would replace the app
// the wheel button (the browser's drifting "autoscroll") and the mouse "back" / "forward" side buttons
for (const type of ["mousedown", "mouseup"]) document.addEventListener(type, e => { if (e.button === 1 || e.button === 3 || e.button === 4) e.preventDefault(); });
const CTRL_KEEP = new Set(["c", "x", "v", "a", "z", "y", "+", "-", "=", "0", "insert", "backspace", "delete", "arrowleft", "arrowright", "arrowup", "arrowdown", "home", "end"]);
function browserShortcut(e) {
  const k = (e.key || "").toLowerCase();
  if (e.getModifierState("AltGraph")) return false;                   // AltGr types characters (it reads as Ctrl+Alt)
  if (e.ctrlKey || e.metaKey) return e.shiftKey ? !["z", "+", "arrowleft", "arrowright", "home", "end"].includes(k) : !CTRL_KEEP.has(k);
  if (e.altKey) return ["arrowleft", "arrowright", "home", "d", "e", "f"].includes(k);   // back / forward / home / menus
  return ["f1", "f3", "f7", "f11", "f12", "browserback", "browserforward"].includes(k);
}
document.addEventListener("keydown", e => { if (browserShortcut(e)) e.preventDefault(); }, true);

// The gold focus ring shows only while you move around with Tab, as in Windows itself (its focus frames stay hidden until
// you use the keyboard to get around). Chromium would also show it on any key pressed after a click: M for mute rang the
// button you had clicked last. And a clicked button or tick box lets go of the focus, so Space and Enter belong to the
// player again (Space plays; it does not click that button once more); inside a popup the focus goes to the popup itself.
const html = document.documentElement, CONTROLS = "button, input[type=checkbox], input[type=radio]";
document.addEventListener("keydown", e => { if (e.key === "Tab") html.classList.add("kbd"); }, true);
document.addEventListener("pointerdown", () => html.classList.remove("kbd"), true);
function letGo(el) { const d = el.closest("dialog[open]"); if (d) d.focus(); else el.blur(); }
document.addEventListener("click", e => {
  if (!e.detail) return;                              // (0 = Enter or Space clicked it: that is keyboard use, keep the focus)
  const path = e.composedPath();                      // (not e.target.closest: a handler may have redrawn the button's label already)
  // (a label's control only when that is a button/tick box: a typing field inside a label, e.g. "Name [....]", keeps the focus)
  const lc = path.find(n => n.tagName === "LABEL")?.control;
  const typing = path.some(n => n.matches?.("input, select, textarea") && !n.matches(CONTROLS));
  const el = path.find(n => n.matches?.(CONTROLS)) || (!typing && lc?.matches(CONTROLS) ? lc : null);
  if (!el) return;
  setTimeout(() => { if (document.activeElement === el) letGo(el); });   // (after its own handler, which may move the focus on purpose)
});
for (const d of document.querySelectorAll("dialog")) {
  d.tabIndex = -1;                                    // (a popup can hold the focus; style.css draws no ring around it)
  // a closed popup gives the focus back to what had it, e.g. the Settings button you clicked: not after a click, see above
  d.addEventListener("close", () => { const a = document.activeElement; if (!html.classList.contains("kbd") && a && a.matches(CONTROLS)) a.blur(); });
}

const k0 = e => (e.key || "").toLowerCase();
document.addEventListener("keydown", e => {
  const isText = ["SELECT", "TEXTAREA"].includes(e.target.tagName) || (e.target.tagName === "INPUT" && e.target.type !== "range");
  if (isText || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "?" && $("#dlgKeys").open) { e.preventDefault(); return $("#dlgKeys").close(); }
  if (e.key === "?" && !document.querySelector("dialog[open]")) { e.preventDefault(); return showKeys(); }
  if (e.target.id === "vol" && k0(e) !== "m") return;          // on the volume slider only M is ours (arrows/Home/End move it)
  if (document.querySelector("dialog[open]") && !e.target.closest("dialog")) return;
  if (document.querySelector("dialog[open]")) return;
  const k = e.key;
  if (e.target.tagName === "BUTTON" && (k === " " || k === "Enter")) return;   // let a focused button act
  if (k === " ") { e.preventDefault(); togglePlay(); }
  else if (k === "f" || k === "F") toggleFullscreen();
  else if (k === "c" || k === "C") { const m = S.shown[S.activeIdx]; if (m && S.cur && S.cur.video) clipFromMarker(m); else toast("No event reached yet - press I / O to set the clip range yourself."); }
  else if (k === "m" || k === "M") toggleMute();
  else if (k === "ArrowRight") { e.preventDefault(); video.currentTime += 5; }
  else if (k === "ArrowLeft") { e.preventDefault(); video.currentTime -= 5; }
  else if (k === "n" || k === "N") jump(1);
  else if (k === "p" || k === "P") jump(-1);
  else if (k === ",") stepFrame(-1);
  else if (k === ".") stepFrame(1);
  else if (k === "i" || k === "I") markClip("a");
  else if (k === "o" || k === "O") markClip("b");
});

// the shortcuts list (a button by the player controls, or the ? key)
function showKeys() { $("#dlgKeys").showModal(); $("#dlgKeys").focus(); }   // (not Close: any key would then ring it)
$("#btnKeys").onclick = e => { e.currentTarget.blur(); showKeys(); };
$("#keysClose").onclick = () => $("#dlgKeys").close();

/* ============================================================ clips: range + export */
function minGap() { return Math.max(0.1, 2 / fps()); }
function setClip(a, b) {
  const [d0, d1] = domain();
  a = Math.max(snapG(clamp(a, d0, d1)), firstFrameG()); b = snapG(clamp(b, d0, d1));
  if (b - a < minGap()) { b = Math.min(d1, a + minGap()); if (b - a < minGap()) a = Math.max(d0, b - minGap()); }
  S.clip = {a, b}; S.lastJob = null; renderBand(); renderOverview(); renderClipPanel();
}
function setClipEdge(which, g) {
  if (!S.clip) return;
  const [d0, d1] = domain(), gap = minGap();
  if (which === "a") S.clip.a = clamp(Math.max(g, firstFrameG()), d0, S.clip.b - gap); else S.clip.b = clamp(g, S.clip.a + gap, d1);
  renderBand(); renderOverview(); renderClipPanel(true);
}
function markClip(which) {
  if (!S.cur || !S.cur.video) return;
  const g = snapG(v2g(video.currentTime)), [d0, d1] = domain();
  if (!S.clip) { which === "a" ? setClip(g, Math.min(d1, g + 10)) : setClip(Math.max(d0, g - 10), g); }
  else if (which === "a") { S.clip.a = Math.min(g, S.clip.b - minGap()); setClip(S.clip.a, S.clip.b); }
  else { S.clip.b = Math.max(g, S.clip.a + minGap()); setClip(S.clip.a, S.clip.b); }
}
function clipFromMarker(m) {
  ensureVisible(m.t);
  setClip(m.t - S.cfg.clipBefore, (m.tEnd ?? m.t) + S.cfg.clipAfter);
  $("#clipPanel").scrollIntoView({block: "nearest", behavior: "smooth"});
}

function renderClipPanel(keepInputs = false) {
  const p = $("#clipPanel"); p.hidden = !S.clip || !S.cur || !S.cur.video;
  if (p.hidden) return;
  if (!keepInputs || document.activeElement !== $("#cpA")) $("#cpA").value = fmtClock(S.clip.a, 3);
  if (!keepInputs || document.activeElement !== $("#cpB")) $("#cpB").value = fmtClock(S.clip.b, 3);
  $("#cpLen").textContent = `${(S.clip.b - S.clip.a).toFixed(2)} s`;
  const busy = S.lastJob && (S.lastJob.state === "queued" || S.lastJob.state === "running");
  $("#cpCreate").disabled = !S.cfg.ffmpeg || !!busy;
  if (!S.cfg.ffmpeg) { $("#cpStatus").hidden = false; $("#cpMsg").textContent = "ffmpeg is missing - restart lolrec (it installs it)."; }
}
for (const [id, which] of [["#cpA", "a"], ["#cpB", "b"]]) {
  $(id).addEventListener("change", e => {
    const v = parseClock(e.target.value);
    if (isNaN(v) || !S.clip) { renderClipPanel(); return; }
    const g = snapG(v);
    if (which === "a") setClip(g, Math.max(S.clip.b, g + minGap())); else setClip(Math.min(S.clip.a, g - minGap()), g);
  });
}
$("#cpQuality").addEventListener("change", e => {
  $("#cpCustomWrap").hidden = e.target.value !== "custom"; prefs.quality = e.target.value; savePrefs();
});
$("#cpCustom").addEventListener("change", e => { prefs.custom = parseFloat(e.target.value) || 15; savePrefs(); });
function closeClip() { S.clip = null; S.lastJob = null; $("#cpStatus").hidden = true; renderBand(); renderOverview(); renderClipPanel(); }
$("#cpClose").onclick = closeClip;
$("#cpPreview").onclick = () => {
  if (!S.clip) return;
  seekToG(S.clip.a, S.clip.a); previewEnd = S.clip.b + offset();
};
$("#cpCreate").onclick = createClip;

async function createClip() {
  if (!S.clip || !S.cur || !S.cur.video) return;
  const mine = S.clip, f = fps(), off = offset(), toV = g => Math.round((g + off) * f) / f;
  const sel = $("#cpQuality").value;
  const quality = sel === "custom" ? "size:" + (parseFloat($("#cpCustom").value) || 10) : sel;
  $("#cpStatus").hidden = false; $("#cpFill").style.width = "0%"; $("#cpMsg").textContent = "Starting...";
  S.lastJob = {state: "queued"}; renderClipPanel(true);
  try {
    const {jobId} = await api("/api/clips", {method: "POST", body: {gameId: S.cur.id, start: toV(mine.a), end: toV(mine.b), name: $("#cpName").value, quality}});
    for (;;) {
      await sleep(400);
      const j = await api(`/api/jobs/${jobId}`); S.lastJob = j;
      $("#cpFill").style.width = Math.round((j.progress || 0) * 100) + "%";
      $("#cpMsg").textContent = j.state === "queued" ? "Waiting for another clip to finish..." : `Encoding ${Math.round((j.progress || 0) * 100)}%`;
      if (j.state === "done") {
        const c = j.clip; $("#cpName").value = "";
        if (S.clip === mine) closeClip();     // done: the panel goes away; make another clip any time
        else S.lastJob = null;
        loadClips();
        toast(`Clip saved: "${c.name}" (${fmtBytes(c.bytes).replace(" ", "\u00a0")})` + (c.overTarget ? " - could not get under the size target; try a shorter clip or a bigger size" : ""), false, [
          {label: "Show in folder", fn: () => api(`/api/clips/${enc(c.id)}/reveal`, {method: "POST"}).catch(e => toast(e.message, true))},
          {label: "Copy file", fn: () => copyClip(c.id)},
        ]);
        break;
      }
      if (j.state === "error") { $("#cpMsg").textContent = "Failed: " + j.error; toast(j.error, true); S.lastJob = null; break; }
    }
  } catch (e) { $("#cpMsg").textContent = "Failed: " + e.message; toast(e.message, true); S.lastJob = null; }
  renderClipPanel(true);
}
async function copyClip(id, btn) {
  if (!id) return;
  try { await api(`/api/clips/${enc(id)}/copy`, {method: "POST"}); }
  catch (e) { return toast(e.message, true); }
  if (!btn) return toast("Copied - paste it into Discord with Ctrl+V");   // from the "Clip saved" message
  btn.classList.remove("back"); btn.classList.add("alt");   // the button itself says it worked, where you are looking
  clearTimeout(btn.copiedTimer);
  btn.copiedTimer = setTimeout(() => {
    btn.classList.replace("alt", "back");   // "back": fading into what it was (style.css; the time there is the same)
    btn.copiedTimer = setTimeout(() => btn.classList.remove("back"), 500);
  }, 1600);
}

/* ============================================================ sidebar: tabs, clips */
function showTab(name) {
  document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === name));
  for (const t of ["games", "clips"]) $("#p-" + t).hidden = t !== name;
  if (name === "clips") loadClips();
}
$("#tabs").onclick = e => { const b = e.target.closest("button[data-tab]"); if (b) showTab(b.dataset.tab); };

$("#glist").onclick = async e => {
  const it = e.target.closest(".item[data-id]"); if (!it) return;
  const act = e.target.closest("[data-act]");
  if (act) { e.stopPropagation(); return deleteGame(it.dataset.id); }
  openGame(it.dataset.id);
};
$("#btnDelete").onclick = () => S.cur && deleteGame(S.cur.id);
$("#btnFolder").onclick = () => S.cur && api(`/api/games/${enc(S.cur.id)}/reveal`, {method: "POST"}).catch(e => toast(e.message, true));

$("#chips").onclick = e => {
  const b = e.target.closest("[data-t]"); if (!b) return;
  const t = b.dataset.t, i = prefs.hidden.indexOf(t); i >= 0 ? prefs.hidden.splice(i, 1) : prefs.hidden.push(t);
  savePrefs(); applyFilters();
};
$("#tgOthers").onclick = () => { prefs.showOthers = !prefs.showOthers; savePrefs(); applyFilters(); };
$("#mlist2").onclick = e => {
  const r = e.target.closest(".mrow"); if (!r) return;
  const m = S.shown[+r.dataset.i];
  if (e.target.closest("[data-cut]")) clipFromMarker(m); else seekToMarker(m);
};

// ---- clips tab + player dialog
let clipsCache = [], openClipId = null;
async function loadClips() {
  try { clipsCache = await api("/api/clips"); } catch { return; }
  $("#clist").innerHTML = clipsCache.map((c, i) => `<div class="item clipitem" data-i="${i}" draggable="true">
    ${c.hasThumb ? `<img alt="" draggable="false" src="/api/clips/${enc(c.id)}/thumb">` : '<div class="noimg"></div>'}
    <div><div class="champ">${esc(c.name)}</div>
    <div class="sub">${fmtClock(Math.floor(c.duration))} &middot; ${fmtBytes(c.bytes)}${c.champion ? " &middot; " + esc(c.champion) : ""}</div>
    <div class="sub">${esc((c.createdAt || "").replace("T", " ").slice(0, 16))}</div></div>
    <span class="acts">${iconBtn("copy", "copy check", "Copy file")}${iconBtn("del", "bin", "Delete", " danger")}</span></div>`).join("")
    || '<div class="item sub">No clips yet. Pick an event and press "Clip", or press I / O while watching.</div>';
  refitSide();
}
async function deleteClip(id) {
  const clip = clipsCache.find(c => c.id === id);
  if (!await ask("Delete clip?", `${clip ? `"${clip.name}"` : "This clip"} will be moved to the Recycle Bin.`)) return;
  if (openClipId === id && $("#dlgClip").open) { const v = $("#dcVideo"); v.pause(); v.removeAttribute("src"); v.load(); await sleep(250); }
  try { await api(`/api/clips/${enc(id)}`, {method: "DELETE"}); if ($("#dlgClip").open) $("#dlgClip").close(); toast("Clip moved to the Recycle Bin"); loadClips(); }
  catch (e) { toast(e.message, true); }
}
$("#clist").onclick = e => {
  const it = e.target.closest(".item[data-i]"); if (!it) return;
  const act = e.target.closest("[data-act]");
  if (act) { const id = clipsCache[+it.dataset.i].id; return act.dataset.act === "del" ? deleteClip(id) : copyClip(id, act); }
  const c = clipsCache[+it.dataset.i]; openClipId = c.id;
  const quality = String(c.quality || ""), named = quality.startsWith("size:") ? `Fit under ${quality.slice(5)} MB` : quality === "best" ? "Best" : quality === "balanced" ? "Balanced" : quality;
  endRename(); $("#dcTitle").textContent = c.name; $("#dcMeta").textContent = [fmtClock(Math.floor(c.duration)), fmtBytes(c.bytes), named].filter(Boolean).join(" · ");
  video.pause(); previewEnd = null;                                       // the game video does not play on behind the clip
  clipVideo.volume = video.volume; clipVideo.muted = video.muted;          // one volume for lolrec
  clipVideo.src = `/api/clips/${enc(c.id)}/video`;
  $("#dlgClip").showModal();
};
// ... in both directions: what you set on the clip's own controls holds for the game video too
const clipVideo = $("#dcVideo");
clipVideo.addEventListener("volumechange", () => {
  if (!$("#dlgClip").open) return;
  video.volume = clipVideo.volume; video.muted = clipVideo.muted;
  prefs.volume = video.volume; prefs.muted = video.muted; savePrefs();
});

// renaming a clip, in the dialog: the title turns into a text field
function endRename() {
  $("#dcForm").hidden = true; $("#dcTitle").hidden = false; $("#dcRename").hidden = false; $("#dcMsg").textContent = "";
}
$("#dcRename").onclick = () => {
  $("#dcTitle").hidden = true; $("#dcRename").hidden = true; $("#dcForm").hidden = false;
  const box = $("#dcName"); box.value = $("#dcTitle").textContent; box.focus(); box.select();
};
$("#dcCancel").onclick = endRename;
$("#dcName").onkeydown = e => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); endRename(); } };   // (not: close the dialog)
$("#dcForm").onsubmit = async e => {
  e.preventDefault();
  const id = openClipId, name = $("#dcName").value.trim(), v = $("#dcVideo");
  if (!name || name === $("#dcTitle").textContent) return endRename();
  const at = v.currentTime, playing = !v.paused;
  v.pause(); v.removeAttribute("src"); v.load();   // Windows cannot rename a file that is being played
  await sleep(250);
  try {
    const c = await api(`/api/clips/${enc(id)}/rename`, {method: "POST", body: {name}});
    if (openClipId === id) { $("#dcTitle").textContent = c.name; endRename(); }
    await loadClips();
  } catch (err) { $("#dcMsg").textContent = err.message; }
  if (openClipId === id && $("#dlgClip").open) {   // back to where you were
    v.src = `/api/clips/${enc(id)}/video`;
    v.addEventListener("loadedmetadata", () => { v.currentTime = at; if (playing) v.play().catch(() => {}); }, {once: true});
  }
};
// drag a clip out of the page onto Discord / a folder / the desktop (Chrome and Edge support dragging a download out)
function dragClip(e, c) {
  if (!c) return;
  const url = `${location.origin}/api/clips/${enc(c.id)}/video?download=1`, name = (c.name || "clip").replace(/[\\/:*?"<>|]/g, "_") + ".mp4";
  e.dataTransfer.effectAllowed = "copy";
  e.dataTransfer.setData("DownloadURL", `video/mp4:${name}:${url}`);
  e.dataTransfer.setData("text/uri-list", url);
}
$("#clist").addEventListener("dragstart", e => { const it = e.target.closest(".item[data-i]"); if (it) dragClip(e, clipsCache[+it.dataset.i]); });
$("#dcClose").onclick = () => $("#dlgClip").close();
$("#dlgClip").addEventListener("close", () => { const v = $("#dcVideo"); v.pause(); v.removeAttribute("src"); v.load(); });
$("#dcFolder").onclick = () => openClipId && api(`/api/clips/${enc(openClipId)}/reveal`, {method: "POST"}).catch(e => toast(e.message, true));
$("#dcCopy").onclick = () => copyClip(openClipId, $("#dcCopy"));
$("#dcDelete").onclick = () => openClipId && deleteClip(openClipId);

/* ============================================================ settings */
const LIMIT_DEFAULT = {games: 50, gb: 100};
let stSnap = null, stUsage = null, stBoth = false, stDrives = null, stDrive0 = "";
const stMode = () => (document.querySelector('#stLimit input[name=limit]:checked') || {}).value || "none";

const msField = sel => Math.round(Number($(sel).value) || 0) / 1000;   // the fields show milliseconds, config stores seconds
const toMs = s => Math.round((Number(s) || 0) * 1000);
function stRead() {
  const mode = stMode();
  return {
    lib: $("#stLib").value.trim(), clips: $("#stClips").value.trim(),
    limit: mode === "games" ? {mode, n: Number($("#stMaxGames").value) || 0} : mode === "gb" ? {mode, gb: Number($("#stMaxGb").value) || 0} : {mode},
    nums: [$("#stMaxGames").value, $("#stMaxGb").value],      // both rules' numbers (each is remembered, also while off)
    before: msField("#stBefore"), after: msField("#stAfter"), lead: msField("#stLead"),   // seconds (the fields show ms)
    autostart: $("#stAutostart").checked,
  };
}
function stFill(s) {
  $("#stLib").value = s.library_dir; $("#stClips").value = s.clips_dir;
  stBoth = s.max_games > 0 && s.max_total_gb > 0;
  const mode = s.max_games > 0 ? "games" : s.max_total_gb > 0 ? "gb" : "none";
  document.querySelector(`#stLimit input[value=${mode}]`).checked = true;
  // each rule keeps its own number, also while another one is chosen (last_*: what was typed for it last)
  $("#stMaxGames").value = s.max_games || s.last_max_games || LIMIT_DEFAULT.games;
  $("#stMaxGb").value = s.max_total_gb || s.last_max_total_gb || LIMIT_DEFAULT.gb;
  $("#stAutostart").checked = s.start_with_windows;
  $("#stBefore").value = toMs(s.clip_before_seconds); $("#stAfter").value = toMs(s.clip_after_seconds); $("#stLead").value = toMs(s.seek_lead_seconds);
  stUsage = s.usage; stDrive0 = ((s.drives && s.drives.games && s.drives.games.drive) || "").toLowerCase();
  showDrives(s.drives); stPlan = null;
  const v = s.version || {};       // which lolrec this is (for bug reports), quietly in the corner
  $("#stVersion").textContent = v.version ? `v${v.version}` : "version unknown";
  $("#stVersion").title = v.version ? [v.commit && `commit ${v.commit}`, v.built && `built ${v.built}`, v.changed && "with changes not committed yet"].filter(Boolean).join(", ") : "";
  $("#stFfmpeg").textContent = s.ffmpeg ? "" : "ffmpeg was not found - clips cannot be made. Restart lolrec (Quit in its tray menu, then start it again): it installs it.";
  if (moveRunning(s.move)) {    // a move is on its way: the fields show where to, and wait for it
    const m = s.move, follows = m.clipsDir.toLowerCase() === (m.library.replace(/[\\/]+$/, "") + "\\clips").toLowerCase();
    $("#stLib").value = m.library; $("#stClips").value = follows ? "" : m.clipsDir;
  }
  stSnap = stRead(); stSync(); showMove(moveRunning(s.move) ? s.move : null);
  if (moveRunning(s.move)) folderChanged();     // (the free space where they go)
}
// enable only the field that belongs to the chosen limit, redraw the "currently used" line, grey out Save when nothing changed
function stSync() {
  const f = stRead(), m = f.limit.mode;
  $("#stClips").placeholder = f.lib ? `${f.lib.replace(/[\\/]+$/, "")}\\clips` : "";    // where clips go while the field is empty
  $("#stMaxGames").disabled = m !== "games"; $("#stMaxGb").disabled = m !== "gb";
  const u = stUsage, used = fmtBytes(u.usedBytes), n = u.games, games = `${n} game${n === 1 ? "" : "s"}`;
  let frac = null, text;
  if (m === "games" && f.limit.n > 0) { frac = n / f.limit.n; text = `Using ${n} of ${f.limit.n} games (${used}).`; }
  else if (m === "gb" && f.limit.gb > 0) { frac = u.usedBytes / (f.limit.gb * 1e9); text = `Using ${used} of ${f.limit.gb} GB (${games}).`; }
  else text = `Using ${games}, ${used}. Nothing is deleted automatically.`;
  if (frac != null && frac > 1) text += " Over the limit: the oldest games are deleted after your next recording.";
  if (stBoth && JSON.stringify(f.limit) === JSON.stringify(stSnap && stSnap.limit)) text += " (config.json sets both limits and whichever is reached first applies; choosing one here replaces that.)";
  $("#stUsageText").textContent = text; setMeter($("#stUsageMeter"), frac);
  limitWarn(f);
  const dirty = !stSnap || JSON.stringify(f) !== JSON.stringify(stSnap);
  $("#stSave").disabled = !dirty;
  if (dirty) $("#stMsg").textContent = "";
}
$("#dlgSettings").addEventListener("input", e => {
  const f = e.target;   // five digits are plenty (and all the box shows): a sixth is not taken
  if (f.type === "number" && Number(f.value) > Number(f.max)) f.value = f.value.slice(0, 5);
  stSync();
});
$("#dlgSettings").addEventListener("change", stSync);

/* ------------------------------------------------ the folders: free space by each one, and moving what is in them
   Changing a folder moves lolrec's games / clips there when you save (lolrec/move.py). While you type, the note under the
   fields says what would move and whether it fits; while it moves, how far it is (here and under the list on the left). */
const near = d => d.free < 20e9, full = d => d.free < 3e9;      // (a game takes about 2 GB an hour)
function driveNote(el, d, show = true) {
  if (!show || !d || d.free == null) { el.hidden = true; return; }
  el.hidden = false; el.className = "drive" + (full(d) ? " full" : near(d) ? " near" : "");
  el.querySelector(".v").textContent = `${fmtBytes(d.free)} free`;
  const bar = el.querySelector(".meter");
  bar.firstElementChild.style.width = clamp((d.total ? 1 - d.free / d.total : 0) * 100, 0, 100) + "%";
  bar.classList.toggle("over", full(d)); bar.classList.toggle("near", near(d) && !full(d));
  el.title = `${fmtBytes(d.free)} free of ${fmtBytes(d.total)}${d.drive ? " on " + d.drive : ""}` +
    (near(d) ? ". The drive is getting full: a game takes about 2 GB an hour." : "");
}
function showDrives(dr) {
  if (!dr) return;
  stDrives = dr; if (stUsage) limitWarn(stRead());
  driveNote($("#stLibDrive"), dr.games);
  // the clips' drive only when it is another one than the games'
  driveNote($("#stClipsDrive"), dr.clips, !!dr.clips && (dr.clips.drive || "").toLowerCase() !== (dr.games && dr.games.drive || "").toLowerCase());
}
// a size limit bigger than the drive can hold: the drive would fill up before any old game is deleted. Only a warning
// (other files on the drive come and go); the room is what the games use now plus what is free (if the games folder
// moves to another drive: what is free there), less 3 GB for the game being recorded - clean-up runs after a game.
const LIMIT_SPARE = 3e9;
function limitWarn(f) {
  const el = $("#stLimitWarn"), d = stDrives && stDrives.games;
  if (f.limit.mode !== "gb" || !(f.limit.gb > 0) || !d || d.free == null) { el.hidden = true; return; }
  const here = (d.drive || "").toLowerCase() === stDrive0;
  const room = Math.max(0, d.free + (here ? stUsage.usedBytes : 0) - LIMIT_SPARE);
  if (f.limit.gb * 1e9 <= room) { el.hidden = true; return; }
  const gb = Math.floor(room / 1e9), where = d.drive || "this drive";
  el.textContent = `${where} only has room for about ${gb} GB of games (${here ? "what they use now plus the free space" : "its free space"}, ` +
    `minus 3 GB for the game being recorded). It would fill up before old games are deleted: choose ${Math.max(1, gb)} GB or less.`;
  el.hidden = false;
}
const moveRunning = m => !!m && (m.state === "waiting" || m.state === "moving");
const nWhat = (g, c) => [g ? `${g} game${g === 1 ? "" : "s"}` : "", c ? `${c} clip${c === 1 ? "" : "s"}` : ""].filter(Boolean).join(" and ");
let stPlan = null, folderAsk = 0, folderTimer = 0;
function folderChanged() {      // (a moment after the last key, so that typing a path does not ask at every letter)
  clearTimeout(folderTimer);
  folderTimer = setTimeout(async () => {
    const f = stRead(), mine = ++folderAsk;
    let r; try { r = await api(`/api/folders?library_dir=${enc(f.lib)}&clips_dir=${enc(f.clips)}`); } catch { return; }
    if (mine !== folderAsk || !$("#dlgSettings").open) return;
    showDrives(r.drives); stPlan = r.plan;
    if (!moveRunning(r.move)) showMove(null);
  }, 250);
}
for (const id of ["#stLib", "#stClips"]) $(id).addEventListener("input", folderChanged);
// what saving would move (or how far the move is)
function showMove(m) {
  const box = $("#stMove"), text = $("#stMoveText"), bar = $("#stMoveMeter");
  const running = moveRunning(m), busyNow = running;
  for (const id of ["#stLib", "#stClips", "#stLibPick", "#stClipsPick"]) $(id).disabled = busyNow;
  box.classList.remove("bad"); bar.hidden = true;
  if (running) {
    const what = nWhat(m.games, m.clips);
    if (m.state === "waiting") text.textContent = `Waiting for the game to end (or the clip to be made), then lolrec moves your ${what} to the new folder.`;
    else {
      text.textContent = `Moving ${what} to the new folder... ${fmtBytes(m.done)} of ${fmtBytes(m.bytes)}`;
      bar.hidden = false; bar.firstElementChild.style.width = clamp(m.bytes ? m.done / m.bytes * 100 : 0, 0, 100) + "%";
    }
    box.hidden = false; return;
  }
  if (m && m.state === "error") { text.textContent = "Could not move the videos: " + m.error; box.classList.add("bad"); box.hidden = false; return; }
  const p = stPlan;
  if (!p || p.error || !(p.games || p.clips)) { box.hidden = true; return; }
  box.hidden = false;
  if (p.short) {
    box.classList.add("bad");
    text.textContent = `Not enough room there for your ${nWhat(p.games, p.clips)}: they need ${fmtBytes(p.short.need)} (with room for the next game), and ${fmtBytes(p.short.free)} is free.`;
    return;
  }
  text.textContent = `Saving moves your ${nWhat(p.games, p.clips)} (${fmtBytes(p.bytes)}) to the new folder.` +
    (p.copyBytes ? " It is another drive, so this can take a few minutes; it waits while a game is being recorded." : "");
}
// the move runs on in the background: follow it until it is done (also with Settings closed)
let movePoll = 0, moveBusy = false;
function followMove() {
  if (movePoll) return;
  const step = async () => {
    let m; try { m = await api("/api/move"); } catch { movePoll = setTimeout(step, 2000); return; }
    const line = $("#moveStatus");
    if (moveRunning(m)) {
      if (m.state === "moving" && !moveBusy) {        // let go of the videos: Windows cannot move a file that is open
        moveBusy = true;
        if ($("#dlgClip").open) $("#dlgClip").close();
        if (S.cur) openGame(S.cur.id);
      }
      line.hidden = false;
      line.textContent = m.state === "waiting" ? "Moving the videos after this game..." : `Moving the videos... ${Math.round(m.bytes ? m.done / m.bytes * 100 : 0)}%`;
      if ($("#dlgSettings").open) showMove(m);
      movePoll = setTimeout(step, 500); return;
    }
    movePoll = 0; line.hidden = true; moveBusy = false;
    if (m.state === "done") toast(`Moved ${nWhat(m.games, m.clips)} to the new folder.` + (m.leftover ? ` ${m.leftover} could not be deleted from the old folder (in use): you can delete them there yourself.` : ""), !!m.leftover);
    else if (m.state === "error") toast("Could not move the videos: " + m.error, true);
    await afterMove(m);
  };
  movePoll = setTimeout(step, 300);
}
async function afterMove(m) {
  const id = S.cur && S.cur.id;
  if ($("#dlgSettings").open) { try { stFill(await api("/api/settings")); } catch {} if (m.state === "error") showMove(m); }
  try { S.cfg = Object.assign(S.cfg, await api("/api/config")); await refreshLists(); } catch {}
  loadClips();
  if (S.games.some(g => g.id === id)) await openGame(id); else if (S.games.length) await openGame(S.games[0].id); else clearGame();
}

// "Browse...": Windows' own folder window (opened by lolrec on this PC - a web page cannot get a folder's path itself)
async function pickFolder(what) {
  const field = $(what === "clips" ? "#stClips" : "#stLib"), buttons = [$("#stLibPick"), $("#stClipsPick")];
  buttons.forEach(b => b.disabled = true);
  try {
    const {path} = await api("/api/pick-folder", {method: "POST", body: {what, start: field.value.trim() || field.placeholder}});
    if (path) { field.value = path; stSync(); folderChanged(); }
  } catch (e) { $("#stMsg").textContent = e.message; }
  buttons.forEach(b => b.disabled = false);
}
$("#stLibPick").onclick = () => pickFolder("games");
$("#stClipsPick").onclick = () => pickFolder("clips");

async function openSettings() {
  let s; try { s = await api("/api/settings"); } catch (e) { return toast(e.message, true); }
  stFill(s);
  $("#stMsg").textContent = ""; $("#stPlan").hidden = true;
  $("#dlgSettings").showModal(); showCleanupPlan();
  if (moveRunning(s.move)) followMove();
}
async function showCleanupPlan() {
  try {
    const p = await api("/api/cleanup/plan"), box = $("#stPlan");
    if (!p.games.length) { box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = `With the saved limit, <b>${p.games.length}</b> old game${p.games.length === 1 ? "" : "s"} (${fmtBytes(p.bytes)}) would be deleted. This happens automatically after your next recorded game. <button class="btn sm" id="stCleanNow">${label("Clean up now")}</button>`;
    $("#stCleanNow").onclick = async () => {
      if (!await ask("Delete old games?", `${p.games.length} old game(s), ${fmtBytes(p.bytes)}, will be deleted for good (not to the Recycle Bin: this is to free space). Your clips are not touched.`)) return;
      if (S.cur && p.games.some(g => g.id === S.cur.id)) { unloadVideo(); await sleep(300); }
      const r = await api("/api/cleanup", {method: "POST"});
      toast(`Deleted ${r.deleted} game(s), freed ${fmtBytes(r.freedBytes)}`);
      await refreshLists(); box.hidden = true;
      try { stUsage = (await api("/api/storage")); stSync(); } catch {}
      if (S.cur && !S.games.some(g => g.id === S.cur.id)) S.games.length ? openGame(S.games[0].id) : clearGame();
    };
  } catch {}
}
$("#btnSettings").onclick = openSettings;
$("#stClose").onclick = () => $("#dlgSettings").close();

// clicking the dark area outside a dialog closes it (but not when a text selection merely ends out there)
function closeOnBackdrop(dlg) {
  let downOutside = false;
  const outside = e => { const r = dlg.getBoundingClientRect(); return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom; };
  dlg.addEventListener("mousedown", e => { downOutside = e.target === dlg && outside(e); });
  dlg.addEventListener("mouseup", e => { if (downOutside && e.target === dlg && outside(e)) dlg.close(); downOutside = false; });
}
closeOnBackdrop($("#dlgSettings")); closeOnBackdrop($("#dlgClip")); closeOnBackdrop($("#dlgAsk")); closeOnBackdrop($("#dlgKeys"));

$("#stSave").onclick = async () => {
  const f = stRead(), body = {
    ...($("#stLib").disabled ? {} : {library_dir: f.lib, clips_dir: f.clips}),     // (not while they are being moved)
    clip_before_seconds: f.before, clip_after_seconds: f.after, seek_lead_seconds: f.lead,
    start_with_windows: f.autostart,
  };
  if (JSON.stringify(f.limit) !== JSON.stringify(stSnap.limit) || !stBoth) {
    if (f.limit.mode !== "none" && !(f.limit.n > 0 || f.limit.gb > 0)) { $("#stMsg").textContent = "Enter a number above 0 for the limit."; return; }
    body.max_games = f.limit.mode === "games" ? Math.round(f.limit.n) : 0;
    body.max_total_gb = f.limit.mode === "gb" ? f.limit.gb : 0;
  }
  const n = Math.round(Number($("#stMaxGames").value)), gb = Number($("#stMaxGb").value);   // both numbers, whichever rule is on
  if (n > 0 && n <= 100000) body.last_max_games = n;
  if (gb > 0 && gb <= 1e6) body.last_max_total_gb = gb;
  $("#stSave").disabled = true;
  const moves = !$("#stLib").disabled && (f.lib !== stSnap.lib || f.clips !== stSnap.clips) && !(stPlan && stPlan.short);
  if (moves) { unloadVideo(); await sleep(300); }     // Windows will not move a file that is still open
  try {
    const s = await api("/api/settings", {method: "POST", body});
    stPlan = null;
    stFill(s);                                     // shows what is really stored; Save stays grey until you change something
    $("#stMsg").textContent = moveRunning(s.move) ? "Saved. The folders change when the videos are there." : "Saved.";
    if (moveRunning(s.move)) followMove();
    else if (moves && S.cur) await openGame(S.cur.id);
    S.cfg = Object.assign(S.cfg, await api("/api/config"));
    await refreshLists(); loadClips(); showCleanupPlan();
    if (S.cur && !S.games.some(g => g.id === S.cur.id)) S.games.length ? openGame(S.games[0].id) : clearGame();
  } catch (e) {
    $("#stMsg").textContent = e.message; stSync(); $("#stMsg").textContent = e.message;
    if (moves && S.cur) await openGame(S.cur.id);
  }
};
/* ============================================================ start */
(async () => {
  try { S.cfg = Object.assign(S.cfg, await api("/api/config")); } catch {}
  $("#cpQuality").value = prefs.quality; $("#cpCustomWrap").hidden = prefs.quality !== "custom"; $("#cpCustom").value = prefs.custom;
  syncControls();
  await refreshLists(); loadClips();
  if (S.games.length) await openGame(S.games[0].id);
  wake();
  setInterval(() => { if (!document.hidden) refreshLists().catch(() => {}); }, 10000);
  followStatus();
  addEventListener("focus", () => loadStatus());      // (brought to the front by a notification click: act at once)
  api("/api/move").then(m => moveRunning(m) && followMove()).catch(() => {});   // (a move started before the page was opened)
})();


/* ============================================================ resizable panes
   Left column: drag the thin bar between it and the main area. Events column: drag the handle between the video and
   Events. The video always takes whatever width is left (and the top part whatever height is left), so the window never
   needs a scrollbar. Both widths are remembered in this browser (lolrec's window keeps its profile in the data folder). */
const rootEl = document.documentElement;
const sideMax = () => Math.min(560, Math.round(innerWidth * 0.5));
let sideLo = 240;   // the narrowest the column may be: the width at which its widest row still fits completely
// Measure both lists as if they had unlimited width; whatever the widest row needs (plus the column's own borders and
// scrollbar space) is the minimum, so nothing is ever cut off and no horizontal scrollbar is needed.
function updateSideMin() {
  const side = $("#side"), shown = side.querySelector(".panel:not([hidden])");
  const chrome = side.getBoundingClientRect().width - shown.getBoundingClientRect().width;   // border etc.
  const gl = shown.querySelector(".list"), gutter = gl.offsetWidth - gl.clientWidth;   // space the scrollbar takes
  let need = gutter;
  for (const p of side.querySelectorAll(".panel")) {
    const was = p.hidden; p.hidden = false; p.classList.add("measure");
    need = Math.max(need, p.getBoundingClientRect().width + gutter);
    p.classList.remove("measure"); p.hidden = was;
  }
  const foot = side.querySelector("#btnSettings").getBoundingClientRect().width + 24 + 70;   // Settings button + padding + some text
  sideLo = Math.max(200, Math.ceil(need + chrome), Math.ceil(foot));
  return sideLo;
}
function setSideW(w, save) {
  w = clamp(Math.round(w), sideLo, Math.max(sideLo, sideMax()));
  rootEl.style.setProperty("--side-w", w + "px");
  if (save) { prefs.sideW = w; savePrefs(); }
  return w;
}
function refitSide() { updateSideMin(); setSideW(prefs.sideW, false); renderTimelineSoon(); }
// Events column: measured on a stand-in row (square, time, killer icon, arrow, victim icon, text, Clip button), so it
// holds at every zoom and font. The Clip button floats over the end of the text. Minimum: the start of the text still
// shows, and the button fits beside the icons. Starting width (until the user drags it): a typical row's text and the
// button side by side.
const VID_MIN_W = 320;            // the video never gets narrower than this
let evLo = 240, evStart = 360;
function measureEv() {
  const list = $("#mlist2"), probe = document.createElement("div");
  probe.className = "mrow"; probe.style.cssText = "position:fixed;left:0;top:0;visibility:hidden;width:max-content";
  const ic = '<span class="ic s22 fb">AB</span>';
  probe.innerHTML = `<span class="sw"></span><span class="mt">88:88</span><span class="icons">${ic}<span class="arrow">&rsaquo;</span>${ic}</span>`
    + '<span class="lb" style="flex:none">You killed Miss Fortune</span><button class="btn sm cut"><span class="t">Clip</span></button>';
  list.appendChild(probe);
  const gutter = list.offsetWidth - list.clientWidth + $("#evcol").offsetWidth - $("#evcol").clientWidth;   // the scrollbar's room and the frame
  const lb = probe.querySelector(".lb"), cut = probe.querySelector(".cut"), room = cut.offsetWidth + 10;   // (10: the row's gap)
  evStart = Math.ceil(probe.getBoundingClientRect().width + room + gutter);
  lb.textContent = "You killed";                             // "the start of the text": about "You kill..."
  lb.style.minWidth = room + "px";                           // and room for the button without covering the icons
  evLo = Math.ceil(probe.getBoundingClientRect().width + gutter);
  probe.remove();
  rootEl.style.setProperty("--ev-min", evLo + "px");
}
const mainW = () => { const m = $("#main"), c = getComputedStyle(m); return m.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight); };
const evMax = () => Math.max(evLo, mainW() - $("#evSplit").offsetWidth - VID_MIN_W);
function setEvW(w, save) {
  w = clamp(Math.round(w), evLo, Math.max(evLo, evMax()));
  rootEl.style.setProperty("--ev-w", w + "px");
  if (save) { prefs.evW = w; savePrefs(); }
  return w;
}
const evPref = () => prefs.evW > 0 ? prefs.evW : evStart;
function refitEv() { measureEv(); setEvW(evPref(), false); }
function dragBar(el, axis, start, move, done) {
  el.addEventListener("pointerdown", e => {
    if (e.button !== 0) return;
    e.preventDefault(); el.setPointerCapture(e.pointerId);
    const s = start(); el.classList.add("drag"); document.body.classList.add("dragging", axis === "x" ? "dx" : "dy");
    const mv = ev => move(s, axis === "x" ? ev.clientX - e.clientX : ev.clientY - e.clientY);
    const up = () => { el.removeEventListener("pointermove", mv); el.removeEventListener("pointerup", up); el.removeEventListener("pointercancel", up);
      el.classList.remove("drag"); document.body.classList.remove("dragging", "dx", "dy"); done(); };
    el.addEventListener("pointermove", mv); el.addEventListener("pointerup", up); el.addEventListener("pointercancel", up);
  });
}
dragBar($("#sideSplit"), "x", () => { updateSideMin(); return {w: $("#side").getBoundingClientRect().width}; }, (s, d) => setSideW(s.w + d, false),
  () => { prefs.sideW = Math.round($("#side").getBoundingClientRect().width); savePrefs(); renderTimelineSoon(); });
dragBar($("#evSplit"), "x", () => ({w: $("#evcol").getBoundingClientRect().width}), (s, d) => setEvW(s.w - d, false),
  () => setEvW($("#evcol").getBoundingClientRect().width, true));
$("#sideSplit").addEventListener("dblclick", () => { setSideW(320, true); renderTimelineSoon(); });
$("#evSplit").addEventListener("dblclick", () => { delete prefs.evW; savePrefs(); setEvW(evStart, false); });   // back to the starting width
$("#sideSplit").addEventListener("keydown", e => {
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return; e.preventDefault();
  setSideW($("#side").getBoundingClientRect().width + (e.key === "ArrowRight" ? 24 : -24), true); renderTimelineSoon();
});
$("#evSplit").addEventListener("keydown", e => {
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return; e.preventDefault();
  setEvW($("#evcol").getBoundingClientRect().width + (e.key === "ArrowLeft" ? 24 : -24), true);
});
let tlSoon = 0; function renderTimelineSoon() { cancelAnimationFrame(tlSoon); tlSoon = requestAnimationFrame(() => S.cur && renderTimeline()); }
// the timeline is as wide as the main area, so redraw when that changes; keep the highlighted event centered when the list is resized
new ResizeObserver(() => renderTimelineSoon()).observe($("#tlwrap"));
new ResizeObserver(() => { if (canFollow()) centerActive(false); updateFollowBtn(); }).observe(evList);
window.addEventListener("resize", () => { setSideW(prefs.sideW, false); measureEv(); });   // (also a zoom change)
/* Where the Events list goes: beside the video (a tall column, the usual case on a wide screen) or under the timeline
   (a tall window, e.g. a portrait screen, where a column beside the video would squeeze the picture into a strip with black
   bars above and below). Whichever way the video comes out bigger wins; beside it wins ties and anything up to 10% (it shows
   many more events). Worked out from the window, the left column and the video's shape only - not from the Events width the
   user dragged, nor from the clip panel opening - so the list never jumps while the user is doing something. */
const BELOW_ROWS = 6;            // the fewest event rows under the timeline
function pickLayout() {
  const m = $("#main"), c = getComputedStyle(m), gap = parseFloat(c.rowGap) || 8;
  const fixed = ["#gameHead", "#filters", "#tlwrap"].reduce((h, s) => h + $(s).offsetHeight + gap, 0);
  const h = m.clientHeight - parseFloat(c.paddingTop) - parseFloat(c.paddingBottom) - fixed - $("#transport").offsetHeight - gap;
  const ar = video.videoWidth && video.videoHeight ? video.videoWidth / video.videoHeight : 16 / 9, w = mainW();
  // (the handle's width from its style: under the timeline it is hidden and would count as 0, which flipped the choice back
  // and forth on every step of a window resize near the switch point)
  const beside = Math.min(w - (parseFloat(getComputedStyle($("#evSplit")).width) || 0) - evStart, h * ar);
  const below = Math.min(w, (h - $("#evcol .sectionhead").offsetHeight - 2 - BELOW_ROWS * cssPx(rootEl, "--row-h") - gap) * ar);   // (2: the frame)
  // a switch must win by a few pixels, so a window resting right at the switch point (or a zoom's rounding) cannot flicker
  const was = m.classList.contains("below"), now = below > beside * 1.1 + (was ? -4 : 4);
  if (was !== now) { m.classList.toggle("below", now); renderTimelineSoon(); }
}
const cssPx = (el, prop) => parseFloat(getComputedStyle(el).getPropertyValue(prop)) || 0;
function onVideoShape() {
  if (video.videoWidth && video.videoHeight) rootEl.style.setProperty("--ar", `${video.videoWidth} / ${video.videoHeight}`);
  pickLayout();
}
video.addEventListener("loadedmetadata", onVideoShape);
// the main area got wider or narrower (window, left column): the Events column keeps its width while the video keeps its
// minimum, and the list may move beside or under the video (also when the parts above/below the video change height, e.g.
// once the timeline is drawn)
const layoutObs = new ResizeObserver(() => { pickLayout(); setEvW(evPref(), false); });
for (const s of ["#main", "#gameHead", "#filters", "#tlwrap"]) layoutObs.observe($(s));
delete prefs.evH;   // (the old events height, from when the list was under the timeline)
updateSideMin(); setSideW(prefs.sideW, false); refitEv();
if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { refitSide(); refitEv(); pickLayout(); });
