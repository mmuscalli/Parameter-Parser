"""The Data Pack Map for the poster (Mickey, 2026-11-30): the app's own Map drawing (gui/structure_canvas.py) of a
data pack, in a light palette, condensed to two cards a lane so it fits one poster column, rendered at print
resolution. Run with the project venv:

    PARAMETER_EXTRACTOR_NO_KEYCHAIN=1 ../.venv/bin/python eval/poster_2026-11/render_map.py [pack_id] [cards_per_lane]
"""
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPalette
from PySide6.QtWidgets import QApplication

app = QApplication(sys.argv[:1])
from parameter_extractor import packs  # noqa: E402
from parameter_extractor.gui import structure_canvas as sc  # noqa: E402

pack_id = sys.argv[1] if len(sys.argv) > 1 else "prebiotic_chemistry"
sc.PER_ROW = int(sys.argv[2]) if len(sys.argv) > 2 else 2
sc.LANES_W = sc.PER_ROW * sc.CARD_W + (sc.PER_ROW - 1) * sc.CARD_GAP + 2 * sc.LANE_PAD

pal = QPalette()                                    # print: white ground, dark text
for role, color in ((QPalette.ColorRole.Window, "#ffffff"), (QPalette.ColorRole.Base, "#ffffff"),
                    (QPalette.ColorRole.AlternateBase, "#f4efe6"), (QPalette.ColorRole.Text, "#222222"),
                    (QPalette.ColorRole.WindowText, "#222222"), (QPalette.ColorRole.Mid, "#b9b2a6"),
                    (QPalette.ColorRole.Button, "#efe9df"), (QPalette.ColorRole.Highlight, "#1f8fa8"),
                    (QPalette.ColorRole.PlaceholderText, "#6b665e")):
    pal.setColor(role, QColor(color))
scene = sc.build_scene(packs.available()[pack_id], pal, interactive=False)
rect = scene.itemsBoundingRect().adjusted(-24, -24, 24, 24)
scale = 4.0                                         # ~300 dpi at a 10.5 in column for a ~800 px wide scene
image = QImage(int(rect.width() * scale), int(rect.height() * scale), QImage.Format.Format_ARGB32)
image.fill(QColor("#ffffff"))
painter = QPainter(image)
painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
scene.render(painter, QRectF(0, 0, image.width(), image.height()), rect)
painter.end()
out = Path(__file__).parent / "figures" / f"map_{pack_id}_{sc.PER_ROW}_per_lane.png"
image.save(str(out))
print(out, image.width(), "x", image.height(), f"= {image.width() / 300:.1f} x {image.height() / 300:.1f} in at 300 dpi")
