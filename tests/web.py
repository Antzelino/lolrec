"""Waiting for the viewer page, for the browser suites: never for a fixed time.

A fixed pause is either too long (time wasted in every run) or, when the PC is busy, too short (a failure that means
nothing). settle() waits until the page has come to rest after something was done to it; until() waits for one thing."""
from playwright.sync_api import TimeoutError as PageTimeout

# counts the page's requests that have not come back yet (put in before the page's own script runs)
_COUNT = """(() => { if (window.__busy !== undefined) return; window.__busy = 0; const real = window.fetch.bind(window);
  window.fetch = (...a) => { window.__busy++; return real(...a).finally(() => window.__busy--); }; })()"""

# resolves when, for several frames in a row: no request is on its way, no video is still loading or seeking, no transition
# is running and nothing has scrolled any further
_REST = """frames => new Promise(done => {
  let still = 0, tries = 0, last = null;
  const step = () => {
    const busy = window.__busy > 0 || (typeof scrubTarget !== 'undefined' && scrubTarget != null)
      || [...document.querySelectorAll('video')].some(v => v.seeking || (v.getAttribute('src') && v.readyState < 1 && !v.error))
      || document.getAnimations().some(a => a.playState === 'running' && a.effect.getComputedTiming().endTime !== Infinity);
    const at = [...document.querySelectorAll('#mlist2, #glist, #clist, #main, .st-grid')].map(e => e.scrollTop).join();
    still = !busy && at === last ? still + 1 : 0;
    last = at;
    if (still >= frames || ++tries > 900) done(); else requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
})"""


# load a <video> as far as the browser can, jump to each time (saying where it got and how light the lower part of the
# picture is there) and play for half a second. A video the browser cannot read gives {"error": why} instead.
_PLAY = """async ([selector, times]) => {
  const v = document.querySelector(selector);
  const next = name => new Promise((done, fail) => {
    const end = (how, what) => { clearTimeout(timer); v.removeEventListener(name, good); v.removeEventListener('error', bad); how(what); };
    const good = () => end(done), bad = () => end(fail, new Error((v.error && v.error.message) || 'the video cannot be played'));
    const timer = setTimeout(() => end(fail, new Error('no "' + name + '" event within 8 s')), 8000);
    v.addEventListener(name, good); v.addEventListener('error', bad);
  });
  try {
    if (v.error) throw new Error(v.error.message || 'the video cannot be played');
    // (the page's video says preload="metadata": the browser need not decode a picture on its own, so a first picture is
    // not waited for: the jump below is what makes it get one)
    if (v.readyState < 1) await next('loadedmetadata');
    if (!v.videoWidth) throw new Error('no picture: the browser cannot read the format of this video');
    v.pause();
    const at = [], light = [];
    for (const t of times) {
      const there = next('seeked'); v.currentTime = t; await there;
      const c = document.createElement('canvas'); c.width = v.videoWidth; c.height = v.videoHeight;
      const x = c.getContext('2d'); x.drawImage(v, 0, 0);
      const d = x.getImageData(0, Math.floor(c.height * .65), c.width, Math.floor(c.height * .25)).data;
      let sum = 0; for (let i = 0; i < d.length; i += 4) sum += d[i] + d[i + 1] + d[i + 2];
      at.push(v.currentTime); light.push(Math.round(sum / (d.length / 4) / 3));
    }
    const from = v.currentTime; v.muted = true; await v.play();
    await new Promise(r => setTimeout(r, 500));
    const played = Math.round((v.currentTime - from) * 100) / 100; v.pause();
    return {width: v.videoWidth, height: v.videoHeight, duration: v.duration, at, light, played};
  } catch (e) { return {error: String(e.message || e)}; }
}"""


def play(pg, selector, times) -> dict:
    """Can this browser really play the video in `selector`? See _PLAY for what comes back."""
    return pg.evaluate(_PLAY, [selector, times])


def watch(target):
    """Call on a new page (or context) before its first goto(), so that settle() can see its requests."""
    target.add_init_script(_COUNT)
    return target


def settle(pg, frames=5):
    """Wait until the page has come to rest (also after a smooth scroll or a seek that was just asked for)."""
    pg.evaluate(_REST, frames)


def until(pg, expression, arg=None, timeout=20000):
    """Wait until the JavaScript expression is true. False if it never is: the check that follows then fails and shows
    what the page really has."""
    try:
        pg.wait_for_function(expression, arg=arg, timeout=timeout)
        return True
    except PageTimeout:
        return False
