"""The app's icons from one logo image (the user, 2026-11-29: the RUMMAGED logo, a work in progress until it's
vectorised). Run again with the new file when the logo changes:

    ../.venv/bin/python scripts/make_icons.py [logo.png [logo_small.png]]
        (defaults: packaging/icons/source/logo.png and logo_small.png)

The app's icon is the condensed logo (the box without the letter blocks), when there is one, at every size (the user,
2026-11-29: the Dock always shows it -- macOS draws the Dock, Finder and the app switcher from the one .icns, and a
running app's Dock icon from its window icon). The full logo (with the blocks) is shown in Help > About.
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
MARGIN = 0.05                    # of the square, on each side: the logo fills the icon without touching its edge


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


def main(source: Path = SOURCE, small_source: Path = SMALL_SOURCE) -> None:
    logo = square(Image.open(source))
    icon = square(Image.open(small_source)) if small_source.is_file() else logo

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
