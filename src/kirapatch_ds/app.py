"""KiraPatch DS: the patcher app (pywebview window around ui/index.html).

The page calls the methods of `Api` through `window.pywebview.api`; the app
pushes progress back with `KP.progress(step)`. Nothing here decides anything
about the patch: games are recognised by checksum (`diamond_wild.GAMES`) and
the patch is `diamond_wild.patch_wild`, the same code the checks verify.

    python -m kirapatch_ds.app [rom.nds]
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import platform
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlencode

from . import __version__
from . import diamond_wild as dw
from .banner import icon_png, read_icon

APP_NAME = "KiraPatch DS"
ISSUES_URL = "https://github.com/eightmouse/KiraPatch-DS/issues/new"
WINDOW_BG = {"light": "#FFFFFF", "dark": "#141417"}
ODDS = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048, 4096)   # 8192 is the game's own
MAX_ROM_BYTES = 256 * 1024 * 1024

# Pokemon DS games by the first three letters of their serial; the colour is the game tile's.
SERIES = {
    "ADA": ("Diamond", "D", ("#6f8fe8", "#3b5bc4", "#233a8f")),
    "APA": ("Pearl", "P", ("#f3a6c8", "#d9679b", "#a23a6c")),
    "CPU": ("Platinum", "Pt", ("#c9ccd6", "#8a8f9e", "#555a68")),
    "IPK": ("HeartGold", "HG", ("#f2cf63", "#d39a1e", "#9a6a0c")),
    "IPG": ("SoulSilver", "SS", ("#d5dae3", "#9aa3b3", "#5f6878")),
}
def _supported(serial: str, regions: tuple[str, ...], revision: str = "") -> dict:
    name, letter, colors = SERIES[serial]
    label = f"{name} ({', '.join(regions)})" + (f" {revision}" if revision else "")
    return {"name": label, "game": name, "letter": letter, "colors": colors,
            "regions": list(regions), "revision": revision, "on": True}


SUPPORTED = [
    _supported("ADA", ("EU", "US"), "Rev 5"),
    _supported("APA", ("EU", "US"), "Rev 5"),
    _supported("CPU", ("EU", "US")),
    _supported("IPK", ("EU", "US")),
    _supported("IPG", ("EU", "US")),
]
# What each switch covers in a game, or None when the game doesn't have it (HeartGold and
# SoulSilver have no Poke Radar or honey trees). Availability follows the hook's own categories.
COVERAGE = {
    "sinnoh": {"wild": "Grass, surfing, fishing and swarms", "radar": "Shaking grass and chains",
               "honey": "Pokemon drawn by honey", "legendaries": "And other story battles",
               "gifts": "Starter, Eevee, fossils", "eggs": "Daycare and gift eggs"},
    "johto": {"wild": "Grass, water, Headbutt, Safari Zone, Bug Contest", "radar": None, "honey": None,
              "legendaries": "Roamers and story battles", "gifts": "Starters, Eevee and other gifts",
              "eggs": "Daycare and gift eggs"},
}
COVER_NOTE = {
    "sinnoh": "The Poke Radar's own shiny patches and the Manaphy egg always stay exactly as the game makes them.",
    "johto": "The Red Gyarados and the Manaphy egg always stay exactly as the game makes them.",
}


def coverage(game) -> tuple[dict, str]:
    family = "johto" if game.entries is not None else "sinnoh"
    available = set(game.categories or dw.CATEGORIES)
    return ({k: (v if k in available else None) for k, v in COVERAGE[family].items()}, COVER_NOTE[family])


def data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def known_icons(settings: dict) -> dict:
    """Each game's own menu icon, by name ("Diamond"), for the Supported games list.

    No game art ships with the app: icons come from the user's dumps, remembered from ROMs
    they load and picked up from the folder they last opened (only each file's banner is read).
    """
    icons = dict(settings.get("icons") or {})
    folder = settings.get("last_folder")
    if folder and len(icons) < len(SERIES):
        try:
            files = sorted(Path(folder).glob("*.nds"))[:60]
        except OSError:
            files = []
        for path in files:
            found = read_icon(path)
            series = SERIES.get(found[0][:3]) if found else None
            if series and series[0] not in icons:
                icons[series[0]] = data_url(found[1])
    return icons


def resource_path(*parts: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base.joinpath(*parts)


def settings_path() -> Path:
    root = Path(os.environ.get("APPDATA") or Path.home())
    return root / APP_NAME / "settings.json"


def load_settings() -> dict:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(settings: dict) -> None:
    try:
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except OSError:
        pass


def odds_tag(odds: int) -> str:
    return "always shiny" if odds == 1 else f"1 in {odds}"


def default_output(rom: Path, odds: int) -> Path:
    return rom.with_name(f"{rom.stem} [{odds_tag(odds)}]{rom.suffix or '.nds'}")


def inspect_rom(path: Path) -> dict:
    """Describe a file for the Game card. Never raises."""
    item = {"path": str(path), "file": path.name, "supported": False, "title": path.name, "detail": "",
            "letter": "?", "colors": ("#8a8a93", "#6a6a73", "#4a4a52"), "sha1": "", "size": "", "message": "", "icon": ""}
    try:
        size = path.stat().st_size
        item["size"] = f"{size / 1024 / 1024:.0f} MB"
        if size > MAX_ROM_BYTES or size < 0x200:
            item["message"] = "This doesn't look like a DS ROM."
            return item
        data = path.read_bytes()
    except OSError as error:
        item["message"] = f"Couldn't read this file ({error.strerror or error})."
        return item
    code = data[0x0C:0x10].decode("ascii", "replace")
    item["code"] = code
    icon = icon_png(data)              # the game's own menu icon, from the user's dump
    if icon:
        item["icon"] = data_url(icon)
    revision = data[0x1E]
    sha1 = hashlib.sha1(data).hexdigest()
    item["sha1"] = f"{sha1[:12]}…{sha1[-8:]}"
    series = SERIES.get(code[:3])
    game = dw.GAMES.get(sha1)
    if game is not None:
        name, letter, colors = series
        details = [part.strip(" )") for part in game.name.split("(")[1:]]      # "Europe", "Rev 5"
        cover, note = coverage(game)
        item.update(supported=True, title=f"Pokemon - {name}", letter=letter, colors=colors, game=game.key,
                    detail=" · ".join(details + [code]), coverage=cover, note=note)
        return item
    if series is not None:
        name, letter, colors = series
        item.update(title=f"Pokemon - {name}", letter=letter, colors=colors, detail=f"{code} · revision {revision}")
        item["message"] = (f"This {name} dump hasn't been checked against its own code yet, so KiraPatch DS "
                           "won't patch it. Only the exact dumps listed under Supported games are patched.")
    else:
        item["message"] = "This isn't one of the Pokemon DS games KiraPatch DS knows."
    return item


def bug_report_body(context: dict) -> str:
    """The issue text: questions to answer, then what helps fix it (no file paths)."""
    def text(key: str, limit: int = 160) -> str:
        return " ".join(str(context.get(key) or "").split())[:limit]

    odds = int(context.get("odds") or 0)
    categories = [str(c)[:20] for c in (context.get("categories") or [])][:10]
    details = "\n".join([
        f"- KiraPatch DS {__version__}",
        f"- Windows {platform.release()} ({platform.version()})",
        "- ROM: " + (text("game") or "none loaded"),
        "- Odds: " + ("always shiny" if odds == 1 else f"1 in {odds}"),
        "- Applies to: " + (", ".join(categories) if categories else "-"),
        "- Last message: " + (text("message", 200) or "-"),
    ])
    return (
        "**What happened?**\n\n\n"
        "**What did you expect?**\n\n\n"
        "**Emulator or console, and where in the game (route, starter, egg...)**\n\n\n"
        "**Steps to reproduce**\n1. \n\n"
        "(Saves or screenshots help a lot: drag them into this box.)\n\n"
        "---\n" + details + "\n"
    )


class Api:
    """Methods the page calls through window.pywebview.api.

    pywebview exposes every public attribute to the page and walks into it,
    so state stays in underscore names (the native window would recurse forever).
    """

    def __init__(self, startup: list[Path]) -> None:
        self._window = None
        self._settings = load_settings()
        self._startup = startup
        self._lock = threading.Lock()

    def get_info(self) -> dict:
        logo = resource_path("ui", "logo.png")
        return {
            "version": __version__,
            "theme": self._settings.get("theme"),
            "odds": self._settings.get("odds", 64),
            "categories": self._settings.get("categories", sorted(dw.CATEGORIES)),
            "supported": SUPPORTED,
            "icons": self._remember_icons(known_icons(self._settings)),
            "logo": "data:image/png;base64," + base64.b64encode(logo.read_bytes()).decode("ascii") if logo.exists() else "",
            "startup": self._inspect(self._startup[0]) if self._startup else None,
        }

    def _remember_icons(self, icons: dict) -> dict:
        if icons != self._settings.get("icons"):
            self._settings["icons"] = icons
            save_settings(self._settings)
        return icons

    def _inspect(self, path: Path) -> dict:
        """inspect_rom, keeping the game's icon for the Supported games list."""
        item = inspect_rom(path)
        series = SERIES.get(item.get("code", "")[:3])
        if series and item["icon"]:
            self._remember_icons({**(self._settings.get("icons") or {}), series[0]: item["icon"]})
        return item

    def pick_rom(self) -> dict | None:
        import webview
        start = self._settings.get("last_folder", "")
        chosen = self._window.create_file_dialog(
            webview.FileDialog.OPEN, directory=start if start and Path(start).is_dir() else "",
            file_types=("DS ROMs (*.nds)", "All files (*.*)"))
        if not chosen:
            return None
        path = Path(chosen[0])
        self._settings["last_folder"] = str(path.parent)
        save_settings(self._settings)
        return self._inspect(path)

    def inspect(self, path: str) -> dict:
        return self._inspect(Path(path))

    def default_output(self, rom: str, odds: int) -> str:
        return str(default_output(Path(rom), int(odds)))

    def choose_output(self, suggested: str) -> str | None:
        import webview
        target = Path(suggested)
        chosen = self._window.create_file_dialog(
            webview.FileDialog.SAVE, directory=str(target.parent), save_filename=target.name,
            file_types=("DS ROMs (*.nds)",))
        if not chosen:
            return None
        return chosen if isinstance(chosen, str) else chosen[0]

    def set_prefs(self, prefs: dict) -> None:
        for key in ("theme", "odds", "categories"):
            if key in prefs:
                self._settings[key] = prefs[key]
        save_settings(self._settings)
        if "theme" in prefs:
            apply_title_bar(self._window, prefs["theme"])

    def patch(self, rom: str, odds: int, categories: list[str], output: str) -> dict:
        with self._lock:
            return self._patch(Path(rom), int(odds), set(categories), Path(output))

    def _patch(self, rom: Path, odds: int, categories: set[str], output: Path) -> dict:
        try:
            if odds not in ODDS:
                raise ValueError("choose odds from the slider")
            if output.resolve() == rom.resolve():
                raise ValueError("choose a different file name: the original ROM is never overwritten")
            self._progress(0)
            clean = rom.read_bytes()
            if hashlib.sha1(clean).hexdigest() not in dw.GAMES:
                raise ValueError("this dump isn't one KiraPatch DS has been checked against")
            self._progress(1)
            patched, _ = dw.patch_wild(clean, odds, categories)
            self._progress(2)
            partial = output.with_name(output.name + ".partial")
            partial.write_bytes(patched)
            partial.replace(output)
            self._progress(3)
            return {"ok": True, "path": str(output), "name": output.name}
        except (OSError, ValueError) as error:
            return {"ok": False, "error": str(error)}

    def _progress(self, step: int) -> None:
        if self._window is not None:
            self._window.evaluate_js(f"KP.progress({int(step)})")

    def show_in_folder(self, path: str) -> None:
        target = Path(path)
        if sys.platform == "win32" and target.exists():
            subprocess.Popen(["explorer", "/select,", str(target)])
        elif target.parent.exists():
            webbrowser.open(target.parent.as_uri())

    def report_bug(self, context: dict) -> None:
        """Open a pre-filled GitHub issue in the browser. Nothing is sent from here:
        the person sees the text, edits it and submits it themselves."""
        webbrowser.open(ISSUES_URL + "?" + urlencode(
            {"title": "Bug: ", "body": bug_report_body(context), "labels": "bug"}))

    def open_help(self) -> None:
        webbrowser.open("https://github.com/eightmouse/KiraPatch-DS/blob/main/docs/GUIDE.md")


def apply_title_bar(window, theme: str) -> None:
    """Match the Windows title bar to the page theme (Windows 10 20H1+ / 11)."""
    if window is None or sys.platform != "win32" or theme not in WINDOW_BG:
        return
    try:
        hwnd = window.native.Handle.ToInt32()
        dark = ctypes.c_int(1 if theme == "dark" else 0)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(dark), ctypes.sizeof(dark)) == 0:
                break
        bg = WINDOW_BG[theme]
        caption = ctypes.c_int(int(bg[5:7] + bg[3:5] + bg[1:3], 16))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
    except Exception:
        pass


ASPECT = (16, 9)
DESIGN_WIDTH = 1280          # the page is laid out for 1280x720 and scaled to the window
_aspect_hooks: dict[int, tuple] = {}   # hwnd -> (new wndproc, old wndproc); kept alive here


def lock_aspect(window) -> None:
    """Keep the window's client area at 16:9 while resizing, and give it a first size that fits the screen."""
    if window is None or sys.platform != "win32":
        return
    try:
        from ctypes import wintypes as wt
        user32 = ctypes.windll.user32
        hwnd = window.native.Handle.ToInt32()
        if hwnd in _aspect_hooks:
            return
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user32.CallWindowProcW.restype = LRESULT
        user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_void_p]
        user32.SetWindowLongPtrW.restype = ctypes.c_void_p
        wide, tall = ASPECT

        def frame() -> tuple[int, int]:
            outer, inner = wt.RECT(), wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(outer))
            user32.GetClientRect(hwnd, ctypes.byref(inner))
            return (outer.right - outer.left) - inner.right, (outer.bottom - outer.top) - inner.bottom

        def proc(h, msg, wparam, lparam):
            if msg == 0x0214:                                   # WM_SIZING: fix the rect being dragged
                rect = ctypes.cast(lparam, ctypes.POINTER(wt.RECT)).contents
                fw, fh = frame()
                if wparam in (3, 6):                            # top or bottom edge: width follows height
                    height = rect.bottom - rect.top - fh
                    rect.right = rect.left + round(height * wide / tall) + fw
                else:                                           # sides and corners: height follows width
                    width = rect.right - rect.left - fw
                    height = round(width * tall / wide) + fh
                    if wparam in (4, 5):                        # top corners move the top
                        rect.top = rect.bottom - height
                    else:
                        rect.bottom = rect.top + height
                return 1
            return user32.CallWindowProcW(old, h, msg, wparam, lparam)

        new = WNDPROC(proc)
        old = user32.SetWindowLongPtrW(hwnd, -4, ctypes.cast(new, ctypes.c_void_p))   # GWLP_WNDPROC
        _aspect_hooks[hwnd] = (new, old)

        # First size: 1280x720 at 100% scaling, smaller if the screen needs it; centred in the work area.
        scale = user32.GetDpiForWindow(hwnd) / 96 if hasattr(user32, "GetDpiForWindow") else 1.0
        area = wt.RECT()
        user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0)   # SPI_GETWORKAREA
        fw, fh = frame()
        aw, ah = area.right - area.left, area.bottom - area.top
        width = int(min(DESIGN_WIDTH * scale, aw * 0.9 - fw, (ah * 0.9 - fh) * wide / tall))
        height = round(width * tall / wide)
        x = area.left + (aw - width - fw) // 2
        y = area.top + (ah - height - fh) // 2
        user32.SetWindowPos(hwnd, 0, x, y, width + fw, height + fh, 0x0004)          # SWP_NOZORDER
    except Exception:
        pass


def on_loaded(window, api: Api) -> None:
    from webview.dom import DOMEventHandler

    def on_drop(event: dict) -> None:
        window.evaluate_js("KP.setDragging(false)")
        files = (event.get("dataTransfer") or {}).get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if paths:
            window.evaluate_js(f"KP.loaded({json.dumps(api._inspect(Path(paths[0])))})")

    window.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
    theme = api._settings.get("theme")
    if theme:
        apply_title_bar(window, theme)
    lock_aspect(window)


def main() -> int:
    import webview
    startup = [Path(a) for a in sys.argv[1:] if Path(a).is_file()]
    api = Api(startup)
    theme = api._settings.get("theme", "dark")
    window = webview.create_window(
        APP_NAME, url=str(resource_path("ui", "index.html")), js_api=api,
        width=1280, height=760, min_size=(960, 480), background_color=WINDOW_BG.get(theme, WINDOW_BG["dark"]))
    api._window = window
    window.events.loaded += lambda: on_loaded(window, api)
    webview.start(private_mode=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
