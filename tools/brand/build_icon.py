#!/usr/bin/env python3
"""Make the app's Windows icon (assets/logo.ico) from the logo the UI uses.

    python tools/brand/build_icon.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "kirapatch_ds" / "ui" / "logo.png"
TARGET = ROOT / "assets" / "logo.ico"
SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def main() -> int:
    logo = Image.open(SOURCE).convert("RGBA")
    side = max(logo.size)                     # square canvas, logo centred
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(logo, ((side - logo.width) // 2, (side - logo.height) // 2), logo)
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    canvas.resize((256, 256), Image.LANCZOS).save(TARGET, sizes=SIZES)
    print(f"Wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
