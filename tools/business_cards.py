"""Build a duplex, 8-up letter sheet of Choco Makes business cards.

    pip install reportlab segno fonttools brotli
    python tools/business_cards.py            # writes print/business-cards.pdf

Page 1 = fronts (wordmark, lilac accent rule, tagline).
Page 2 = backs (lilac linen cloth block holding the QR on a white paper
label, plus an icon-led info column).

Both sides sit on the Cool Paper off-white; lilac appears only as the cloth
block and accent rules, per DESIGN.md ("the cloth is a surface", "the ink
does the talking"). Set GROUND = SHEET to print on plain white stock.

Cards are 3.5 x 2 in, 2 columns x 4 rows, with a 1/4 in gutter between
every row and column, so each card has its own 1/8 in bleed on all four
sides. Trim lines run along every cut line through the margins and all the
gutters (stopping just short of the cards), so strips keep their marks as
you cut. The grid is centred on the page, so a long-edge duplex flip lines up.
"""
import io, os, struct, zlib
from pathlib import Path

import segno
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont as RLFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "print" / "business-cards.pdf"
URL = "https://chocomakes.shop"

# Brand tokens (DESIGN.md)
def hexrgb(h):
    h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
INK, INK_SOFT = hexrgb("#25232C"), hexrgb("#55515F")
PAPER, SHEET, LILAC = hexrgb("#F5F4F7"), hexrgb("#FFFFFF"), hexrgb("#B9A6E0")
GROUND = PAPER

# Geometry (inches)
PAGE_W, PAGE_H = 8.5, 11
CARD_W, CARD_H = 3.5, 2
COLS, ROWS = 2, 4
BLEED = 0.125
GUTTER = 2 * BLEED
GRID_W = COLS * CARD_W + (COLS - 1) * GUTTER   # 7.25
GRID_H = ROWS * CARD_H + (ROWS - 1) * GUTTER   # 8.75
X0 = (PAGE_W - GRID_W) / 2   # 0.625
Y0 = (PAGE_H - GRID_H) / 2   # 1.125
PANEL_W = 1.42               # back: cloth block width (trim edge to its right edge)
MARK_GAP = 0.04              # trim lines stop this far short of a card
MARK_END = 0.2               # ...and this far from the paper edge (inkjet margin)


def load_fonts(tmp: Path):
    tmp.mkdir(parents=True, exist_ok=True)
    f = TTFont(ROOT / "assets/fonts/castoro-regular.woff2"); f.flavor = None
    f.save(tmp / "castoro.ttf")
    for name, w in (("hanken-400", 400), ("hanken-600", 600)):
        v = TTFont(ROOT / "assets/fonts/hanken-grotesk.woff2")
        inst = instancer.instantiateVariableFont(v, {"wght": w}); inst.flavor = None
        # give each weight its own PostScript name so the PDF doesn't merge them
        ps = f"HankenGrotesk-W{w}"
        for rec in inst["name"].names:
            if rec.nameID in (4, 6): rec.string = ps
        inst.save(tmp / f"{name}.ttf")
    pdfmetrics.registerFont(RLFont("Castoro", str(tmp / "castoro.ttf")))
    pdfmetrics.registerFont(RLFont("Hanken", str(tmp / "hanken-400.ttf")))
    pdfmetrics.registerFont(RLFont("Hanken-SemiBold", str(tmp / "hanken-600.ttf")))


# ---------- linen cloth tile (assets/img/linen.png composited onto lilac, opaque) ----------
def linen_tile():
    raw = (ROOT / "assets/img/linen.png").read_bytes()
    pos, idat, w, h = 8, b"", None, None
    while pos < len(raw):
        ln, = struct.unpack(">I", raw[pos:pos + 4]); typ = raw[pos + 4:pos + 8]
        data = raw[pos + 8:pos + 8 + ln]; pos += 12 + ln
        if typ == b"IHDR": w, h = struct.unpack(">II", data[:8])
        elif typ == b"IDAT": idat += data
    px = zlib.decompress(idat)
    stride = w * 4 + 1
    base = [round(v * 255) for v in LILAC]
    out = bytearray()
    for y in range(h):
        row = px[y * stride:(y + 1) * stride]
        assert row[0] == 0, "linen.png expected unfiltered rows (tools/linen-generator.py)"
        out.append(0)
        for x in range(w):
            r, g, b, a = row[1 + x * 4:5 + x * 4]; a /= 255
            out += bytes(round(base[i] * (1 - a) + (r, g, b)[i] * a) for i in range(3))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(out), 9)) + chunk(b"IEND", b""))
    return ImageReader(io.BytesIO(png))


def cloth(c, tile, x, y, w, h):
    """Lilac linen block, clipped to (x, y, w, h) in points."""
    c.saveState()
    p = c.beginPath(); p.rect(x, y, w, h); c.clipPath(p, stroke=0, fill=0)
    c.setFillColorRGB(*LILAC); c.rect(x, y, w, h, stroke=0, fill=1)
    t = 1.25 * inch  # 240px tile -> ~192 dpi, a fine thread pitch like the site
    ty = y
    while ty < y + h:
        tx = x
        while tx < x + w:
            c.drawImage(tile, tx, ty, t, t); tx += t
        ty += t
    c.restoreState()


# ---------- line icons (DESIGN.md: 1.75px stroke, round caps), drawn in a size x size box ----------
def _icon_pen(c, s):
    c.setStrokeColorRGB(*INK); c.setLineWidth(0.85); c.setLineCap(1); c.setLineJoin(1)

def icon_globe(c, x, y, s):
    _icon_pen(c, s); r = s / 2; cx, cy = x + r, y + r
    c.circle(cx, cy, r, stroke=1, fill=0)
    c.ellipse(cx - r * 0.42, cy - r, cx + r * 0.42, cy + r, stroke=1, fill=0)
    c.line(cx - r, cy, cx + r, cy)

def icon_pencil(c, x, y, s):
    _icon_pen(c, s)
    p = c.beginPath()
    p.moveTo(x + s * 0.08, y + s * 0.08)            # tip
    p.lineTo(x + s * 0.12, y + s * 0.34)
    p.lineTo(x + s * 0.72, y + s * 0.94)
    p.lineTo(x + s * 0.94, y + s * 0.72)
    p.lineTo(x + s * 0.34, y + s * 0.12)
    p.close()
    c.drawPath(p, stroke=1, fill=0)
    c.line(x + s * 0.12, y + s * 0.34, x + s * 0.34, y + s * 0.12)

def icon_pin(c, x, y, s):
    _icon_pen(c, s); cx = x + s / 2; r = s * 0.36; cy = y + s - r
    p = c.beginPath()
    p.moveTo(cx, y)
    p.curveTo(cx - r * 0.3, y + s * 0.28, cx - r, cy - r * 0.45, cx - r, cy)
    p.arcTo(cx - r, cy - r, cx + r, cy + r, startAng=180, extent=-180)
    p.curveTo(cx + r, cy - r * 0.45, cx + r * 0.3, y + s * 0.28, cx, y)
    p.close()
    c.drawPath(p, stroke=1, fill=0)
    c.circle(cx, cy, r * 0.38, stroke=1, fill=0)

def icon_note(c, x, y, s):
    _icon_pen(c, s); h = s * 0.62; by = y + (s - h) / 2
    c.rect(x, by, s, h, stroke=1, fill=0)
    c.circle(x + s / 2, by + h / 2, h * 0.24, stroke=1, fill=0)
    c.line(x + s * 0.14, by + h / 2, x + s * 0.2, by + h / 2)
    c.line(x + s * 0.8, by + h / 2, x + s * 0.86, by + h / 2)


# ---------- drawing helpers ----------
def ground(c):
    if GROUND == SHEET:
        return  # unprinted paper
    c.setFillColorRGB(*GROUND)
    c.rect((X0 - BLEED) * inch, (Y0 - BLEED) * inch,
           (GRID_W + 2 * BLEED) * inch, (GRID_H + 2 * BLEED) * inch, stroke=0, fill=1)


def trim_edges():
    """(x edges, y edges, card x ranges, card y ranges) in inches."""
    xr = [(X0 + i * (CARD_W + GUTTER), X0 + i * (CARD_W + GUTTER) + CARD_W) for i in range(COLS)]
    yr = [(Y0 + j * (CARD_H + GUTTER), Y0 + j * (CARD_H + GUTTER) + CARD_H) for j in range(ROWS)]
    return [e for r in xr for e in r], [e for r in yr for e in r], xr, yr


def open_spans(ranges, length):
    """The stretches of [MARK_END, length - MARK_END] not covered by a card (+ gap)."""
    spans, pos = [], MARK_END
    for a, b in ranges:
        spans.append((pos, a - MARK_GAP)); pos = b + MARK_GAP
    spans.append((pos, length - MARK_END))
    return spans


def crop_marks(c):
    """A trim line on every cut, drawn through margins and gutters but never over a card."""
    xs, ys, xr, yr = trim_edges()
    c.setStrokeColorRGB(0, 0, 0); c.setLineWidth(0.3); c.setLineCap(0)
    for x in xs:
        for a, b in open_spans(yr, PAGE_H):
            c.line(x * inch, a * inch, x * inch, b * inch)
    for y in ys:
        for a, b in open_spans(xr, PAGE_W):
            c.line(a * inch, y * inch, b * inch, y * inch)


def text(c, s, font, size, x, y, color, tracking=0, align="left"):
    width = pdfmetrics.stringWidth(s, font, size) + tracking * (len(s) - 1)
    if align == "centre": x -= width / 2
    c.setFillColorRGB(*color)
    t = c.beginText(); t.setFont(font, size); t.setCharSpace(tracking)
    t.setTextOrigin(x, y); t.textLine(s); c.drawText(t)


def cards():
    for i in range(COLS):
        for j in range(ROWS):
            yield (X0 + i * (CARD_W + GUTTER)) * inch, (Y0 + j * (CARD_H + GUTTER)) * inch, CARD_W * inch, CARD_H * inch


CUT_GUIDE = [
    "Cutting order (each step keeps the marks the next one needs):",
    "1  Cut roughly through the middle of each gap between rows.",
    "2  On each strip, trim the top edge on the side marks.",
    "3  Cut the four vertical lines, using the marks under the cards.",
    "4  Trim each card to 2 in tall using your cutter's ruler.",
]


def cut_guide(c):
    x = (X0 + 0.25) * inch; y = (Y0 - 0.42) * inch   # in the bottom margin, clear of the trim lines
    for k, line in enumerate(CUT_GUIDE):
        text(c, line, "Hanken-SemiBold" if k == 0 else "Hanken", 6.5, x, y - k * 9, INK_SOFT)


def page_fronts(c):
    ground(c)
    cut_guide(c)
    for x, y, w, h in cards():
        cx, cy = x + w / 2, y + h / 2
        text(c, "Choco Makes", "Castoro", 26, cx, cy + 8, INK, tracking=-0.4, align="centre")
        # lilac accent rule between name and tagline
        c.setStrokeColorRGB(*LILAC); c.setLineWidth(2.5); c.setLineCap(0)
        c.line(cx - 0.28 * inch, cy - 2, cx + 0.28 * inch, cy - 2)
        text(c, "Handmade sketchbooks, notepads and clickers",
             "Hanken", 9, cx, cy - 18, INK_SOFT, align="centre")
    crop_marks(c)


def draw_qr(c, x, y, size):
    qr = segno.make(URL, error="q", micro=False)
    rows = [list(r) for r in qr.matrix]
    n = len(rows); m = size / n
    c.setFillColorRGB(*INK)
    for r, row in enumerate(rows):
        col = 0
        while col < n:
            if row[col]:
                start = col
                while col < n and row[col]: col += 1
                # tiny overlap avoids hairline seams between modules
                c.rect(x + start * m, y + (n - 1 - r) * m, (col - start) * m + 0.05, m + 0.05, stroke=0, fill=1)
            else:
                col += 1


def page_backs(c, tile):
    ground(c)
    rows = [(icon_pencil, "Custom orders welcome"),
            (icon_pin, "Pickup on campus"),
            (icon_note, "e-Transfer, contactless or cash")]
    for x, y, w, h in cards():
        # Cloth block: off the card's left edge (bleed) and full height (rows share cut lines)
        pw = PANEL_W * inch
        b = BLEED * inch  # runs into the bleed on the left, top and bottom
        cloth(c, tile, x - b, y - b, pw + b, h + 2 * b)
        # QR on a white tipped paper label, centred in the block
        label = 1.04 * inch; inset = 0.07 * inch
        lx = x + (pw - label) / 2; ly = y + (h - label) / 2 + 6
        c.setFillColorRGB(*SHEET); c.rect(lx, ly, label, label, stroke=0, fill=1)
        draw_qr(c, lx + inset, ly + inset, label - 2 * inset)
        text(c, "Scan to shop", "Hanken-SemiBold", 8, lx + label / 2, ly - 13, INK, align="centre")

        # Info column
        ix = x + pw + 0.2 * inch; iw = x + w - 0.2 * inch - ix
        top = ly + label - 8                    # URL cap height lines up with the QR label's top
        icon_globe(c, ix, top - 1.5, 10)
        text(c, "chocomakes.shop", "Hanken-SemiBold", 11, ix + 15, top, INK)
        c.setStrokeColorRGB(*LILAC); c.setLineWidth(1.25); c.setLineCap(0)
        c.line(ix, top - 9, ix + iw, top - 9)
        text(c, "How ordering works", "Hanken-SemiBold", 7.5, ix, top - 24, INK_SOFT)
        ry = top - 40
        for draw, label_text in rows:
            draw(c, ix, ry - 1.5, 9)
            text(c, label_text, "Hanken", 8, ix + 15, ry, INK)
            ry -= 15
    crop_marks(c)


def main():
    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / "choco-cards-fonts"
    load_fonts(tmp)
    OUT.parent.mkdir(exist_ok=True)
    c = canvas.Canvas(str(OUT), pagesize=(PAGE_W * inch, PAGE_H * inch))
    c.setTitle("Choco Makes business cards (8-up, letter, duplex)")
    c.setAuthor("Choco Makes")
    page_fronts(c); c.showPage()
    page_backs(c, linen_tile()); c.showPage()
    c.save()
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
