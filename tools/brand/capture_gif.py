"""Records the README GIFs of the app (light and dark) from its own page, frame by frame.

The page runs as its browser mockup (demo data, no ROM, no game art). A scripted person uses it:
a mouse cursor glides over the app (hover states follow it), drags the odds down to Always (the
shiny burst), clicks 32, then presses Create and watches the patch finish. For each frame, headless
Chrome loads the page, replays all of that up to the frame's moment and pins every animation to its
exact time, so the GIF is smooth and the same on every run.

    python tools/brand/capture_gif.py                  # writes assets/app-light.gif and assets/app-dark.gif
    python tools/brand/capture_gif.py --encode-only    # again from the frames in .work/gif_frames
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from kirapatch_ds import __version__  # noqa: E402

UI = ROOT / "src" / "kirapatch_ds" / "ui"
CHROME = [Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
          Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")]
FRAME_MS = 40                     # 25 frames a second
LENGTH_MS = 12400
SIZE = (1280, 720)
OUT_SIZE = SIZE                   # full size: smaller frames blur the sparkles into blocks
INTRO_MS = 900                    # the cards fading in
SPARKLE_MS = [(2800, 4900), (9800, 11000)]   # the shiny burst and the done sparkles: weighted in the palette

# A person at the mouse: where the cursor goes and what it does. The page replays this up to #t=<ms>
# in small steps (hover and press states follow the cursor), then pins every animation to that moment.
CAPTURE_JS = r"""
<style id="cursorStyle">
html, body { width: 1280px !important; height: 720px !important; overflow: hidden !important; }
#fakeCursor { position: fixed; left: 0; top: 0; width: 24px; height: 24px; z-index: 99999; pointer-events: none;
  filter: drop-shadow(0 1px 1.5px rgba(0,0,0,.35)); }
#fakeCursor svg { position: absolute; left: 0; top: 0; overflow: visible; }
</style>
<script>
(() => {
  const params = new URLSearchParams(location.hash.slice(1));
  const T = +params.get('t'), THEME = params.get('theme');
  const step = ms => new Promise(r => setTimeout(r, ms));
  const ARROW = '<svg width="24" height="24"><path d="M1 1v17l4.6-4.4 2.9 6.8 2.8-1.2-2.9-6.6H15z" fill="#fff" stroke="#111" stroke-width="1.3" stroke-linejoin="round"/></svg>';
  const HAND = '<svg width="24" height="24" style="left:-7px"><path d="M7.5 1.6c.9 0 1.6.7 1.6 1.6v6.6c.2-.7.8-1.1 1.5-1.1.9 0 1.6.7 1.6 1.5.3-.5.8-.8 1.4-.8.9 0 1.6.7 1.6 1.6.3-.4.8-.6 1.3-.6.9 0 1.6.7 1.6 1.6v4.7c0 3-2.4 5.3-5.3 5.3h-2.1c-1.7 0-3.2-.8-4.2-2.2L3 14.9c-.5-.8-.3-1.8.4-2.3.7-.5 1.7-.3 2.2.4l.3.4V3.2c0-.9.7-1.6 1.6-1.6z" fill="#fff" stroke="#111" stroke-width="1.3" stroke-linejoin="round"/></svg>';

  // ------------------------------------------------------------ the person
  const smooth = k => { const a = 1 - Math.pow(1 - k, 3), b = k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2; return .55 * a + .45 * b; };
  function path(moves, t) {                      // moves: [t0, t1, x0, y0, x1, y1, arc]
    let x = moves[0][2], y = moves[0][3];
    for (const [t0, t1, x0, y0, x1, y1, arc] of moves) {
      if (t < t0) break;
      const k = Math.min(1, (t - t0) / (t1 - t0)), e = smooth(k);
      const dx = x1 - x0, dy = y1 - y0, bend = Math.sin(Math.PI * e) * arc;   // a hand moves in a slight curve
      const len = Math.hypot(dx, dy) || 1;
      x = x0 + dx * e - dy / len * bend; y = y0 + dy * e + dx / len * bend;
    }
    return [x, y];
  }

  async function run() {
    while (!ready) await step(20);
    removeEventListener('resize', fitToWindow);               // laid out at exactly 1280x720, whatever the viewport
    document.documentElement.style.zoom = 1;
    document.body.classList.remove('browser');
    applyTheme(THEME);
    $('version').textContent = 'v' + params.get('version');
    const born = new Map();
    document.getAnimations().forEach(a => { if (a instanceof CSSTransition) { a.finish(); born.set(a, -60000); } });  // the theme switch: done
    showRom(null); showRom(DEMO.diamond);                     // the cards come in from here
    document.getAnimations().forEach(a => born.has(a) || born.set(a, 0));

    // Where things are, as laid out (the entrance animations only shift them a few pixels).
    const box = el => el.getBoundingClientRect();
    const sr = box(slider), stepX = (sr.width - 20) / (ODDS.length - 1);
    const thumb = i => [sr.left + 10 + stepX * i, sr.top + sr.height / 2];
    const tick = i => { const r = box($('ticks').children[i]); return [r.left + r.width / 2, r.top + r.height / 2 + 1]; };
    const go = box($('go')), goAt = [go.left + go.width * .42, go.top + go.height * .55];
    const [t64x, t64y] = thumb(6), [t1x] = thumb(0), [k32x, k32y] = tick(5);
    const moves = [
      [0, 700, 900, 250, 900, 250, 0],
      [700, 1650, 900, 250, t64x + 3, t64y + 2, -26],                  // to the slider handle
      [1650, 1850, t64x + 3, t64y + 2, t64x + 1, t64y + 1, 0],         // settles on it
      [2000, 3100, t64x + 1, t64y + 1, t1x - 14, t64y + 4, 5],         // drags to Always, a little past the end
      [3100, 3250, t1x - 14, t64y + 4, t1x - 11, t64y + 3, 0],
      [3500, 4500, t1x - 11, t64y + 3, 640, 150, -30],                 // drifts away to watch
      [5100, 5950, 640, 150, k32x + 2, k32y + 1, 22],                  // to "32" under the slider
      [6550, 7500, k32x + 2, k32y + 1, goAt[0], goAt[1], -40],         // across the switches to Create
      [7500, 7700, goAt[0], goAt[1], goAt[0] + 3, goAt[1] - 1, 0],
      [8350, 9450, goAt[0] + 3, goAt[1] - 1, goAt[0] - 160, goAt[1] + 6, 12],
      [10300, 11200, goAt[0] - 160, goAt[1] + 6, goAt[0] - 60, goAt[1] - 2, -8],
    ];
    const DRAG = [1950, 3150];

    // What's under the cursor, on the 1280x720 page (elementFromPoint stops at the headless window's edge).
    function hit(x, y) {
      let found = null;
      for (const el of document.querySelectorAll('.app *')) {   // in document order: the last match is the deepest
        const r = el.getBoundingClientRect();
        if (x < r.left || x > r.right || y < r.top || y > r.bottom || !r.width) continue;
        const cs = getComputedStyle(el);
        if (cs.pointerEvents === 'none' || cs.visibility === 'hidden' || cs.display === 'none' || el.closest('.hidden')) continue;
        found = el;
      }
      return found;
    }

    // ------------------------------------------------------------ replay up to T, 10 ms at a time
    // The page's own timers, the readout's counting and the handle's glide all run on this clock.
    let now = 0;
    const timers = [];
    window.setTimeout = (fn, ms = 0) => { timers.push([now + ms, fn]); return timers.length; };
    let displayed = shown, counting = null, gliding = null;
    window.tween = to => { counting = [displayed, to, now]; shown = to; };
    const glideTo = to => { gliding = [now, +slider.value, to, glideTime(+slider.value, to)]; };

    const cursor = document.createElement('div'); cursor.id = 'fakeCursor'; document.body.appendChild(cursor);
    let hovered = [], pressed = null, grab = null;
    const press = el => { pressed = el; el && el.classList.add('act'); };
    const release = () => { pressed && pressed.classList.remove('act'); pressed = null; };
    const ACTIONS = [
      [DRAG[0], () => { press(slider); grab = [path(moves, now)[0], +slider.value]; }],
      [DRAG[1], () => { release(); grab = null; glideTo(stop()); }],
      [6150, () => press($('ticks').children[5])], [6250, () => { release(); glideTo(5); }],
      [7950, () => press($('go'))], [8070, () => { release(); setBar('patching'); progress(0); }],
      [8570, () => progress(1)], [9070, () => progress(2)], [9570, () => progress(3)],
      [9820, () => { $('doneName').textContent = demoOutput(); setBar('done'); }],
    ];
    let next = 0;
    // Every running animation is held at the replay's clock before each step, so a transition that
    // starts later (a hover) starts from the value the page really has then, not a real-time one.
    const sync = t => document.getAnimations().forEach(a => {
      if (!born.has(a)) born.set(a, t);
      a.pause(); a.currentTime = Math.max(0, t - born.get(a));
    });
    for (now = 0; now <= T; now += 10) {
      const t = now;
      sync(t);
      while (next < ACTIONS.length && ACTIONS[next][0] <= t) ACTIONS[next++][1]();
      timers.filter(x => x[0] <= t).forEach(x => { timers.splice(timers.indexOf(x), 1); x[1](); });
      const [x, y] = path(moves, t);
      if (grab) {                                              // the handle follows the hand
        slider.value = Math.max(0, Math.min(ODDS.length - 1, grab[1] + (x - grab[0]) / stepX));
        slider.dispatchEvent(new Event('input'));
      }
      if (gliding) {                                           // the app's glide onto a stop
        const [t0, from, to, dur] = gliding, k = Math.min(1, (t - t0) / dur);
        slider.value = from + (to - from) * glideEase(k);
        showOdds(false);
        if (k >= 1) gliding = null;
      }
      if (counting) {                                          // the readout counts along a log scale, 260 ms
        const [from, to, at] = counting, k = Math.min(1, (t - at) / 260), e = 1 - Math.pow(1 - k, 3);
        const v = k < 1 ? Math.round(Math.exp(Math.log(from) + (Math.log(to) - Math.log(from)) * e)) : to;
        if (v !== displayed) { displayed = v; $('readout').innerHTML = readoutHTML(v); }
        if (k >= 1) counting = null;
      }
      const target = pressed === slider ? slider : hit(x, y);
      const chain = []; for (let el = target; el; el = el.parentElement) chain.push(el);
      hovered.filter(el => !chain.includes(el)).forEach(el => el.classList.remove('hov'));
      chain.forEach(el => el.classList.add('hov')); hovered = chain;
      cursor.style.transform = `translate(${x.toFixed(2)}px, ${y.toFixed(2)}px)`;
      const icon = target && getComputedStyle(target).cursor === 'pointer' ? HAND : ARROW;
      if (cursor.innerHTML !== icon) cursor.innerHTML = icon;
      document.getAnimations().forEach(a => born.has(a) || born.set(a, t));
    }
    document.getAnimations().forEach(a => {
      if (!born.has(a)) born.set(a, T);
      a.pause(); a.currentTime = Math.max(0, T - born.get(a));
    });
    document.title = 'ready';
  }
  addEventListener('load', () => setTimeout(run, 450));
})();
</script>
"""


def hover_states(css: str) -> str:
    """Copies of the page's :hover and :active rules for the .hov and .act classes the cursor sets."""
    rules = []
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if ":hover" in selector or ":active" in selector:
            rules.append(selector.strip().replace(":hover", ".hov").replace(":active", ".act") + " {" + body + "}")
    return "<style>\n" + "\n".join(rules) + "\n</style>\n"


def chrome() -> Path:
    for path in CHROME:
        if path.exists():
            return path
    sys.exit("Chrome or Edge is needed to record the GIFs.")


def frame(browser: Path, page: Path, theme: str, t: int, out: Path, profile: Path) -> Path:
    url = page.as_uri() + f"#t={t}&theme={theme}&version={__version__}"
    command = [str(browser), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--mute-audio",
               f"--user-data-dir={profile}", f"--window-size={SIZE[0]},{SIZE[1]}",
               "--force-device-scale-factor=1", "--virtual-time-budget=2500", f"--screenshot={out}", url]
    for attempt in range(2):                     # a busy machine can make the late frames slow
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=240)
            return out
        except subprocess.TimeoutExpired:
            if attempt:
                raise
    return out


FRAMES = ROOT / ".work" / "gif_frames"     # kept, so the GIFs can be encoded again without rendering


def palette_for(images: list[Image.Image], exact: int = 24, details: tuple = ()) -> list[tuple[int, int, int]]:
    """256 colours: the first image's most common colours exactly (backgrounds, cards and bars, so flat
    areas never shift between frames or palettes), the most common colours of each `details` image
    (small colourful things), then the best fit for the rest."""
    colours = [c for _, c in sorted(images[0].getcolors(1 << 24), reverse=True)[:exact]]
    for detail in details:
        vivid = [(n, c) for n, c in detail.getcolors(1 << 24) if max(c) - min(c) > 24]   # the colourful shades
        for _, c in sorted(vivid, reverse=True)[:48]:
            if c not in colours:
                colours.append(c)
    montage = Image.new("RGB", (images[0].width, images[0].height * len(images)))
    for k, image in enumerate(images):
        montage.paste(image, (0, image.height * k))
    rest = montage.quantize(colors=256 - len(colours), method=Image.Quantize.MEDIANCUT).getpalette()
    colours += [tuple(rest[i:i + 3]) for i in range(0, 3 * (256 - len(colours)), 3)]
    return colours


def to_palette(image: Image.Image, colours: list[tuple[int, int, int]]) -> Image.Image:
    """Each pixel to its nearest palette colour, exactly (Pillow's own mapping rounds colours to
    5 bits a channel first, so even exact colours came out a shade off)."""
    pixels = np.asarray(image, dtype=np.int32)
    packed = (pixels[..., 0] << 16) | (pixels[..., 1] << 8) | pixels[..., 2]
    unique, inverse = np.unique(packed, return_inverse=True)
    rgb = np.stack([(unique >> 16) & 255, (unique >> 8) & 255, unique & 255], axis=1)
    table = np.array(colours, dtype=np.int32)
    nearest = np.empty(len(unique), dtype=np.uint8)
    for start in range(0, len(unique), 4096):               # in slices: colours x 256 distances
        chunk = rgb[start:start + 4096, None, :] - table[None, :, :]
        nearest[start:start + 4096] = np.argmin((chunk * chunk).sum(axis=2), axis=1)
    out = Image.frombytes("P", image.size, nearest[inverse].tobytes())
    out.putpalette([v for c in colours for v in c])
    return out


def encode(theme: str, times: list[int], frames: list[Image.Image]) -> Path:
    out = ROOT / "assets" / f"app-{theme}.gif"
    # One shared palette, from frames across the whole clip (burst, patching, done), keeps the colours
    # steady and the file small: unchanged pixels carry over between frames. The opening fade needs
    # shades a shared palette can't hold, so those frames get their own; every palette starts with the
    # settled frame's exact colours, so nothing jumps where one palette hands over to the next.
    settled = frames[next(k for k, t in enumerate(times) if t >= INTRO_MS)]
    burst = [k for k, t in enumerate(times) if any(a <= t <= b for a, b in SPARKLE_MS)]
    picks = [settled] + [frames[len(frames) * k // 12] for k in range(12)] + [frames[k] for k in burst[::4]]
    details = tuple(settled.crop(box) for box in ((44, 392, 76, 568), (43, 114, 107, 178)))   # Poke Balls, game tile
    shared = palette_for(picks, details=details)
    gif = [to_palette(f, palette_for([settled, f]) if t < INTRO_MS else shared) for t, f in zip(times, frames)]
    durations = [FRAME_MS] * (len(gif) - 1) + [1800]
    gif[0].save(out, save_all=True, append_images=gif[1:], duration=durations, loop=0, optimize=True, disposal=1)
    return out


def main() -> None:
    encode_only = "--encode-only" in sys.argv
    times = list(range(0, LENGTH_MS, FRAME_MS))
    FRAMES.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="kp_gif_"))
    try:
        shutil.copy(UI / "logo.png", work / "logo.png")
        html = (UI / "index.html").read_text(encoding="utf-8")
        css = html[html.index("<style>") + 7:html.index("</style>")]
        html = html.replace("</body>", hover_states(css) + CAPTURE_JS + "</body>")
        page = work / "index.html"
        page.write_text(html, encoding="utf-8")
        browser = None if encode_only else chrome()
        for theme in ("light", "dark"):
            paths = [FRAMES / f"{theme}_{k:04d}.png" for k in range(len(times))]
            if not encode_only:
                with ThreadPoolExecutor(max_workers=6) as pool:
                    jobs = [pool.submit(frame, browser, page, theme, t, path, work / f"profile{k % 6}_{t}")
                            for k, (t, path) in enumerate(zip(times, paths))]
                    for job in jobs:
                        job.result()
            out = encode(theme, times, [Image.open(p).convert("RGB") for p in paths])
            print(f"{out.relative_to(ROOT)}: {len(times)} frames, {out.stat().st_size / 1024:.0f} KB")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
