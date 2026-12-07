#!/usr/bin/env python3
"""KiraPatch DS logo: the KiraPatch logo recolored, with a small "DS" tag hung on the charm.

The letters (yellow in KiraPatch) and the outline and cord (blue) take new hues;
the shiny charm keeps its colors, the part all KiraPatch logos share.

    python tools/brand/make_logo.py <KiraPatch logo.png> <output.png> [scheme]
"""
from __future__ import annotations

import sys
from pathlib import Path

import colorsys

from PIL import Image, ImageDraw, ImageFont

S = 4                                    # supersampling
INK = (39, 35, 28)
# scheme: (letter hue, outline/cord hue) in degrees, plus the tag colors (fill, text)
SCHEMES = {
    "pink": (330, 268, (112, 64, 190), (255, 170, 214)),
    "orange": (24, 352, (190, 54, 70), (255, 178, 92)),
    "lavender": (276, 236, (64, 70, 186), (214, 180, 255)),
}


def recolor(image: Image.Image, letter_hue: float, outline_hue: float) -> Image.Image:
    """Move KiraPatch's yellow (letters) and blue (outline, cord) to new hues; keep the rest."""
    out = image.copy()
    px = out.load()
    for y in range(out.height):
        for x in range(out.width):
            r, g, b, a = px[x, y]
            if not a:
                continue
            h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
            deg = h * 360
            if s > 0.35 and 30 <= deg <= 70:            # yellow letters and their shading
                h = letter_hue / 360
            elif s > 0.3 and 200 <= deg <= 245:         # blue outline and cord
                h = outline_hue / 360
            else:
                continue
            r2, g2, b2 = colorsys.hsv_to_rgb(h, s, v)
            px[x, y] = (round(r2 * 255), round(g2 * 255), round(b2 * 255), a)
    return out


def font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("ariblk.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(str(Path("C:/Windows/Fonts") / name), size)
        except OSError:
            continue
    return ImageFont.load_default()


def make(source: Path, output: Path, scheme: str = "pink") -> None:
    letter_hue, outline_hue, tag_fill, tag_text = SCHEMES[scheme]
    base = recolor(Image.open(source).convert("RGBA"), letter_hue, outline_hue)
    cord = tuple(round(c * 255) for c in colorsys.hsv_to_rgb(outline_hue / 360, .64, .86))
    w, h = base.size
    layer = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # Tag in the empty bottom-right corner, slightly tilted like a keychain tag.
    tag = Image.new("RGBA", (70 * S, 44 * S), (0, 0, 0, 0))
    t = ImageDraw.Draw(tag)
    t.rounded_rectangle((3 * S, 3 * S, 67 * S, 41 * S), radius=10 * S, fill=tag_fill, outline=INK, width=4 * S)
    t.ellipse((9 * S, 18 * S, 16 * S, 25 * S), fill=INK)                   # the tag's hole
    f = font(21 * S)
    t.text((42 * S, 22 * S), "DS", font=f, fill=tag_text, anchor="mm", stroke_width=2 * S, stroke_fill=INK)
    tag = tag.rotate(-12, resample=Image.BICUBIC, expand=True)
    tx, ty = 126 * S, 146 * S
    # The cord: from the charm's lower bead down to the tag's hole.
    d.line([(124 * S, 128 * S), (128 * S, 150 * S), (138 * S, 166 * S)], fill=INK, width=9 * S, joint="curve")
    d.line([(124 * S, 128 * S), (128 * S, 150 * S), (138 * S, 166 * S)], fill=cord, width=5 * S, joint="curve")
    layer.alpha_composite(tag, (tx, ty))
    small = layer.resize((w, h), Image.LANCZOS)
    out = base.copy()
    out.alpha_composite(small)
    output.parent.mkdir(parents=True, exist_ok=True)
    out.save(output)


if __name__ == "__main__":
    make(Path(sys.argv[1]), Path(sys.argv[2]), *(sys.argv[3:4]))
