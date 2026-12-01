"""The app's icons from one logo image (the user, 2026-11-29: the RUMMAGED logo, a work in progress until it's
vectorised). Run again with the new file when the logo changes:

    ../.venv/bin/python scripts/make_icons.py [logo.png [logo_small.png]]
        (defaults: packaging/icons/source/logo.png and logo_small.png)

The app's icon is the condensed logo (the box without the letter blocks), when there is one, at every size (the user,
2026-11-29: the Dock always shows it -- macOS draws the Dock, Finder and the app switcher from the one .icns, and a
running app's Dock icon from its window icon). The full logo (with the blocks) is shown in Help > About.
The app icon sits on a tile (the user, 2026-11-30): macOS doesn't round an icon itself -- an app draws Apple's rounded
square (824 px in the 1024 px canvas, a continuous-corner "squircle", a soft shadow) and recent macOS puts an icon
that doesn't on a grey tile of its own. BACKGROUND (and BACKGROUND_BOTTOM for a top-to-bottom gradient) sets the
tile's colour; BACKGROUND = None keeps the icon transparent, as before. The About logo is never tiled.
Each logo (transparent background) is cropped to what's drawn and centred in a square with a small margin. Written:
packaging/icons/app.icns (macOS, every size), app.ico (Windows, 16-256 px), app.png (1024 px) and the window icon
src/parameter_extractor/gui/resources/app.png (256 px) from the icon; resources/logo.png (1024 px wide, cropped to the drawing: sharp at About's size on a Retina screen) from the full
logo.
Needs Pillow and macOS's iconutil (for the .icns).
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "packaging" / "icons"
SOURCE = ICONS / "source" / "logo.png"
SMALL_SOURCE = ICONS / "source" / "logo_small.png"
WINDOW_ICON = ROOT / "src" / "parameter_extractor" / "gui" / "resources" / "app.png"
ABOUT_LOGO = WINDOW_ICON.with_name("logo.png")
MARGIN = 0.035                    # of the square, on each side: the logo fills the icon without touching its edge

# the icon's tile -- change these and run the script again
BACKGROUND = "#00feff"           # the tile's colour (a light teal, from the logo's blocks); None: no tile; White: #DCEFF4
BACKGROUND_BOTTOM = "#00e5e8"         # a second colour for a top-to-bottom gradient, e.g. "#BFE3EC"; None: flat
TILE = 824 / 1024                # Apple's icon grid: the tile's size in the canvas
LOGO_IN_TILE = 1              # the logo's size in the tile
SHADOW = True                    # the soft shadow under the tile, as Apple's template has


def drawn(logo: Image.Image) -> Image.Image:
    """What's drawn (alpha above a trace), cropped from its transparent surroundings."""
    logo = logo.convert("RGBA")
    return logo.crop(logo.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox())


def square(logo: Image.Image, size: int = 1024) -> Image.Image:
    """What's drawn, centred in a size x size transparent square with MARGIN around it."""
    art = drawn(logo)
    room = round(size * (1 - 2 * MARGIN))
    scale = room / max(art.size)
    art = art.resize((round(art.width * scale), round(art.height * scale)), Image.Resampling.LANCZOS)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(art, ((size - art.width) // 2, (size - art.height) // 2), art)
    return out


def _squircle(size: int, n: float = 5.0) -> Image.Image:
    """Apple's continuous-corner rounded square as a mask (a superellipse |x|^n + |y|^n <= 1), drawn 4x and scaled
    down for smooth edges."""
    big = size * 4
    half = big / 2
    mask = Image.new("L", (big, big), 0)
    px = mask.load()
    for y in range(big):
        dy = abs((y + .5 - half) / half) ** n
        if dy > 1:
            continue
        xr = (1 - dy) ** (1 / n) * half                 # the row's half-width
        for x in range(int(half - xr), int(half + xr)):
            px[x, y] = 255
    return mask.resize((size, size), Image.Resampling.LANCZOS)


def tiled(logo: Image.Image, size: int = 1024) -> Image.Image:
    """The logo on the icon's tile (BACKGROUND), in Apple's grid: a TILE-sized squircle centred in the canvas, its
    shadow, and the logo at LOGO_IN_TILE of the tile."""
    from PIL import ImageColor, ImageDraw, ImageFilter
    side = round(size * TILE)
    at = ((size - side) // 2, (size - side) // 2)
    mask = _squircle(side)
    top = ImageColor.getrgb(BACKGROUND)
    bottom = ImageColor.getrgb(BACKGROUND_BOTTOM) if BACKGROUND_BOTTOM else top
    fill = Image.new("RGBA", (side, side))
    draw = ImageDraw.Draw(fill)
    for y in range(side):                               # flat, or a gradient top to bottom
        t = y / max(side - 1, 1)
        draw.line([(0, y), (side, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)) + (255,))
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if SHADOW:
        shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        shadow.paste(Image.new("RGBA", (side, side), (0, 0, 0, 90)), (at[0], at[1] + round(size * .012)), mask)
        out = Image.alpha_composite(out, shadow.filter(ImageFilter.GaussianBlur(size * .012)))
    out.paste(fill, at, mask)
    art = square(logo, round(side * LOGO_IN_TILE))
    placed = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    placed.paste(art, ((size - art.width) // 2,) * 2, art)
    return Image.alpha_composite(out, placed)


def main(source: Path = SOURCE, small_source: Path = SMALL_SOURCE) -> None:
    logo = square(Image.open(source))
    icon = square(Image.open(small_source)) if small_source.is_file() else logo
    if BACKGROUND:                                       # the macOS tile (see the top of this file)
        icon = tiled(Image.open(small_source) if small_source.is_file() else Image.open(source))

    def at(px: int) -> Image.Image:
        return icon.resize((px, px), Image.Resampling.LANCZOS)

    icon.save(ICONS / "app.png", optimize=True)
    at(256).save(WINDOW_ICON, optimize=True)
    full = drawn(Image.open(source))                 # About: the full logo as drawn (no square's empty bands)
    full.resize((1024, round(1024 * full.height / full.width)), Image.Resampling.LANCZOS).save(ABOUT_LOGO,
                                                                                               optimize=True)
    icon.save(ICONS / "app.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    if shutil.which("iconutil"):
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "app.iconset"
            iconset.mkdir()
            for points in (16, 32, 128, 256, 512):
                for factor, suffix in ((1, ""), (2, "@2x")):
                    px = points * factor
                    at(px).save(iconset / f"icon_{points}x{points}{suffix}.png")
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(ICONS / "app.icns")], check=True)
    else:
        print("iconutil not found (macOS only): app.icns not updated")
    print(f"Icons written from {small_source if icon is not logo else source}; the About logo from {source}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else SOURCE, Path(sys.argv[2]) if len(sys.argv) > 2 else SMALL_SOURCE)
