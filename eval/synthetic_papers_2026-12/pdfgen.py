"""A minimal PDF writer for the synthetic test papers (no dependency): Helvetica text with a real text layer,
superscripts raised (as journals print exponents, so the text layer reads '1.0x10-2' as in real papers), table rules.
Text is latin-1 (WinAnsi for the characters used here: degree and multiplication signs)."""
from typing import List, Tuple

PAGE_W, PAGE_H = 612, 792
LEFT, RIGHT = 60, 552


def _esc(s: str) -> bytes:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("latin-1")


class Page:
    def __init__(self):
        self.ops: List[bytes] = []
        self.y = PAGE_H - 60

    def text(self, x: float, y: float, s: str, size: float = 10, bold: bool = False) -> None:
        """'^{...}' in s is set as a superscript."""
        font = b"/F2" if bold else b"/F1"
        parts = s.split("^{")
        self.ops.append(b"BT %s %g Tf %g %g Td (%s) Tj" % (font, size, x, y, _esc(parts[0])))
        for part in parts[1:]:
            sup, _, rest = part.partition("}")
            self.ops.append(b" %s %g Tf %g Ts (%s) Tj %s %g Tf 0 Ts (%s) Tj"
                            % (font, size * 0.7, size * 0.35, _esc(sup), font, size, _esc(rest)))
        self.ops.append(b" ET\n")

    def line(self, x1, y1, x2, y2, width=0.6) -> None:
        self.ops.append(b"%g w %g %g m %g %g l S\n" % (width, x1, y1, x2, y2))

    def para(self, s: str, size: float = 10, bold: bool = False, gap: float = 6, width_chars: int = 98) -> None:
        words, line = s.split(), ""
        for w in words:
            plain = (line + " " + w).replace("^{", "").replace("}", "")
            if line and len(plain) > width_chars:
                self.text(LEFT, self.y, line, size, bold)
                self.y -= size * 1.35
                line = w
            else:
                line = (line + " " + w).strip()
        if line:
            self.text(LEFT, self.y, line, size, bold)
            self.y -= size * 1.35
        self.y -= gap

    def table(self, header: List[str], rows: List[List[str]], xs: List[float], size: float = 9) -> None:
        top = self.y + size + 2
        self.line(LEFT, top, RIGHT, top, 0.9)
        for x, h in zip(xs, header):
            self.text(x, self.y, h, size, bold=True)
        self.y -= size * 0.6
        self.line(LEFT, self.y, RIGHT, self.y)
        self.y -= size * 1.4
        for row in rows:
            for x, cell in zip(xs, row):
                if cell:
                    self.text(x, self.y, cell, size)
            self.y -= size * 1.45
        self.line(LEFT, self.y + size * 0.6, RIGHT, self.y + size * 0.6, 0.9)
        self.y -= size * 1.2


def write(path, pages: List[Page], title: str = "Synthetic test paper") -> None:
    objs: List[bytes] = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages))).encode()
    objs.append(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(pages)))
    font1 = 3 + 2 * len(pages)
    for i, p in enumerate(pages):
        content = b"".join(p.ops)
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << /Font << /F1 %d 0 R /F2 %d 0 R"
                    b" >> >> /Contents %d 0 R >>" % (PAGE_W, PAGE_H, font1, font1 + 1, 4 + 2 * i))
        objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content))
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    objs.append(b"<< /Title (%s) /Producer (RUMMAGED synthetic test papers) >>" % _esc(title))
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, len(objs), xref)
    with open(path, "wb") as f:
        f.write(bytes(out))
