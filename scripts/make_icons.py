"""The app's icons from one logo image (the user, 2026-11-29: the RUMMAGED logo, a work in progress until it's
vectorised). Run again with the new file when the logo changes:

    ../.venv/bin/python scripts/make_icons.py [path/to/logo.png]      (default: packaging/icons/source/logo.png)

The logo (transparent background) is cropped to what's drawn, centred in a square with a small margin, and written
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


def main(source: Path = SOURCE) -> None:
    master = square(Image.open(source))
    master.save(ICONS / "app.png", optimize=True)
    master.resize((256, 256), Image.Resampling.LANCZOS).save(WINDOW_ICON, optimize=True)
    master.save(ICONS / "app.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    if shutil.which("iconutil"):
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "app.iconset"
            iconset.mkdir()
            for points in (16, 32, 128, 256, 512):
                for factor, suffix in ((1, ""), (2, "@2x")):
                    px = points * factor
                    master.resize((px, px), Image.Resampling.LANCZOS).save(
                        iconset / f"icon_{points}x{points}{suffix}.png")
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(ICONS / "app.icns")], check=True)
    else:
        print("iconutil not found (macOS only): app.icns not updated")
    print(f"Icons written from {source}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else SOURCE)
