"""Records the README GIFs of the app (light and dark) from its own page, frame by frame.

The page runs as its browser mockup (demo data, no ROM, no game art). A small timeline replays
what a person does: the cards come in, the odds slide down to Always (the shiny burst), back up
to 1 in 32, then a patch runs to the done sparkles. For each frame, headless Chrome loads the page,
replays the timeline up to that moment and pins every animation to its exact time, so the GIF is
smooth and the same on every run.

    python tools/brand/capture_gif.py            # writes assets/app-light.gif and assets/app-dark.gif
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from kirapatch_ds import __version__  # noqa: E402

UI = ROOT / "src" / "kirapatch_ds" / "ui"
CHROME = [Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
          Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")]
FRAME_MS = 80                     # 12.5 frames a second
LENGTH_MS = 9200
SIZE = (1280, 720)
OUT_SIZE = SIZE                   # full size: smaller frames blur the sparkles into blocks

# Replays the timeline up to #t=<ms>, then pins every animation to that moment.
CAPTURE_JS = r"""
<script>
(() => {
  const params = new URLSearchParams(location.hash.slice(1));
  const T = +params.get('t'), THEME = params.get('theme');
  const step = ms => new Promise(r => setTimeout(r, ms));
  window.tween = to => { shown = to; $('readout').innerHTML = readoutHTML(to); };   // no rAF counting
  const slide = i => () => { slider.value = i; showOdds(false); $('readout').classList.remove('pop'); };
  const EVENTS = [
    [0, () => {}],
    [1200, slide(5)], [1320, slide(4)], [1440, slide(3)], [1560, slide(2)], [1680, slide(1)], [1800, slide(0)],
    [4300, slide(1)], [4420, slide(2)], [4540, slide(3)], [4660, slide(4)], [4780, slide(5)],
    [5500, () => { setBar('patching'); progress(0); }],
    [6000, () => progress(1)], [6500, () => progress(2)], [7000, () => progress(3)],
    [7250, () => { $('doneName').textContent = demoOutput(); setBar('done'); }],
  ];
  async function run() {
    while (!ready) await step(20);
    document.body.classList.remove('browser');
    applyTheme(THEME);
    $('version').textContent = 'v' + params.get('version');
    const born = new Map();
    document.getAnimations().forEach(a => { if (a instanceof CSSTransition) born.set(a, -60000); });  // the theme switch: already done
    showRom(null); showRom(DEMO.diamond);                     // the cards come in from here
    for (const [at, act] of EVENTS) {
      if (at > T) break;
      act();
      document.getAnimations().forEach(a => { if (!born.has(a)) born.set(a, at); });
    }
    document.getAnimations().forEach(a => {
      if (!born.has(a)) born.set(a, 0);
      a.pause(); a.currentTime = Math.max(0, T - born.get(a));
    });
    window.setTimeout = () => 0;                               // nothing moves after this
    document.title = 'ready';
  }
  addEventListener('load', () => setTimeout(run, 450));
})();
</script>
"""


def chrome() -> Path:
    for path in CHROME:
        if path.exists():
            return path
    sys.exit("Chrome or Edge is needed to record the GIFs.")


def frame(browser: Path, page: Path, theme: str, t: int, out: Path, profile: Path) -> Path:
    url = page.as_uri() + f"#t={t}&theme={theme}&version={__version__}"
    subprocess.run([str(browser), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--mute-audio",
                    f"--user-data-dir={profile}", f"--window-size={SIZE[0]},{SIZE[1]}",
                    "--force-device-scale-factor=1", "--virtual-time-budget=2500",
                    f"--screenshot={out}", url], check=True, capture_output=True, timeout=60)
    return out


def main() -> None:
    browser = chrome()
    work = Path(tempfile.mkdtemp(prefix="kp_gif_"))
    try:
        shutil.copy(UI / "logo.png", work / "logo.png")
        html = (UI / "index.html").read_text(encoding="utf-8").replace("</body>", CAPTURE_JS + "</body>")
        page = work / "index.html"
        page.write_text(html, encoding="utf-8")
        times = list(range(0, LENGTH_MS, FRAME_MS))
        for theme in ("light", "dark"):
            jobs = []
            with ThreadPoolExecutor(max_workers=6) as pool:
                for k, t in enumerate(times):
                    profile = work / f"profile{k % 6}_{t}"
                    jobs.append(pool.submit(frame, browser, page, theme, t, work / f"{theme}_{k:04d}.png", profile))
                paths = [job.result() for job in jobs]
            frames = [Image.open(p).convert("RGB") for p in paths]
            out = ROOT / "assets" / f"app-{theme}.gif"
            # One shared palette, from frames across the whole clip (burst, patching, done), keeps the
            # colours steady and the file small: unchanged pixels carry over between frames.
            burst = [k for k, t in enumerate(times) if 1800 <= t <= 3600 or t >= 7250]   # the sparkles: weighted in
            picks = [frames[len(frames) * k // 12] for k in range(12)] + [frames[k] for k in burst[::2]]
            montage = Image.new("RGB", (OUT_SIZE[0], OUT_SIZE[1] * len(picks)))
            for k, pick in enumerate(picks):
                montage.paste(pick, (0, OUT_SIZE[1] * k))
            palette = montage.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
            gif = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
            durations = [FRAME_MS] * (len(gif) - 1) + [1800]
            gif[0].save(out, save_all=True, append_images=gif[1:], duration=durations, loop=0, optimize=True, disposal=1)
            print(f"{out.relative_to(ROOT)}: {len(gif)} frames, {out.stat().st_size / 1024:.0f} KB")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
