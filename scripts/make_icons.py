"""The app's icons from one logo image (the user, 2026-11-29: the RUMMAGED logo, a work in progress until it's
vectorised). Run again with the new file when the logo changes:

    ../.venv/bin/python scripts/make_icons.py [logo.png [logo_small.png]]
        (defaults: packaging/icons/source/logo.png and logo_small.png)

The small sizes (SMALL_UP_TO px and under: Finder's lists, the menu bar, a window's title) use the condensed logo
when there is one (the user, 2026-11-29: the box without the letter blocks -- the full logo is busy at 16-32 px).
Each logo (transparent background) is cropped to what's drawn, centred in a square with a small margin, and written
as packaging/icons/app.png (1024 px), app.icns (macOS, every size), app.ico (Windows, 16-256 px) and the window icon
src/parameter_extractor/gui/resources/app.png (256 px). Needs Pillow and macOS's iconutil (for the .icns).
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
SMALL_UP_TO = 64                 # px: these sizes use the condensed logo
WINDOW_ICON = ROOT / "src" / "parameter_extractor" / "gui" / "resources" / "app.png"
MARGIN = 0.05                    # of the square, on each side: the logo fills the icon without touching its edge


def square(logo: Image.Image, size: int = 1024) -> Image.Image:
    """What's drawn (alpha above a trace), centred in a size x size transparent square with MARGIN around it."""
    logo = logo.convert("RGBA")
    box = logo.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    art = logo.crop(box)
    room = round(size * (1 - 2 * MARGIN))
    scale = room / max(art.size)
    art = art.resize((round(art.width * scale), round(art.height * scale)), Image.Resampling.LANCZOS)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(art, ((size - art.width) // 2, (size - art.height) // 2), art)
    return out


def main(source: Path = SOURCE, small_source: Path = SMALL_SOURCE) -> None:
    master = square(Image.open(source))
    small = square(Image.open(small_source)) if small_source.is_file() else master

    def at(px: int) -> Image.Image:
        return (small if px <= SMALL_UP_TO else master).resize((px, px), Image.Resampling.LANCZOS)

    master.save(ICONS / "app.png", optimize=True)
    at(256).save(WINDOW_ICON, optimize=True)
    # Windows: the small sizes drawn from the condensed logo, 128 and 256 from the full one
    small.save(ICONS / "app.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)],
               append_images=[at(128), at(256)])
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
    print(f"Icons written from {source}" + (f" (up to {SMALL_UP_TO} px: {small_source})" if small is not master else ""))


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else SOURCE, Path(sys.argv[2]) if len(sys.argv) > 2 else SMALL_SOURCE)
