"""Shared look for Ally one-pagers.

Colours, fonts, margins and the header/footer band are lifted from
Ally_Best_Websites_to_Publish_OnePager.pdf so these documents sit beside it
without looking like a different template: A4, 487.6pt content width,
Helvetica, deep green headings with an emerald accent rule.
"""
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
pt = 1.0  # points are reportlab's base unit
from reportlab.platypus import Paragraph, Table, TableStyle, Spacer

# --- palette, exactly as the reference file uses it -------------------------
GREEN_DEEP = HexColor("#1B4332")   # headings, header band
ACCENT     = HexColor("#10B981")   # rules, markers
MINT       = HexColor("#D1FAE5")   # badge / callout fill
PANEL      = HexColor("#F5F8F6")   # alternating row fill
BORDER     = HexColor("#DCE5DF")   # hairlines
MUTED      = HexColor("#59665F")   # secondary text
INK        = HexColor("#17211C")   # body text
WHITE      = white

PAGE_W, PAGE_H = A4
CONTENT_W = 487.6 * pt
MARGIN = (PAGE_W - CONTENT_W) / 2.0

BASE = "Helvetica"
BOLD = "Helvetica-Bold"

# --- type scale, matching the reference ------------------------------------
def styles():
    s = {}
    s["eyebrow"] = ParagraphStyle("eyebrow", fontName=BOLD, fontSize=7.2,
                                  leading=9, textColor=ACCENT, spaceAfter=5)
    s["title"] = ParagraphStyle("title", fontName=BOLD, fontSize=23,
                                leading=26, textColor=GREEN_DEEP, spaceAfter=7)
    s["lead"] = ParagraphStyle("lead", fontName=BASE, fontSize=9.2, leading=13.4,
                               textColor=MUTED, spaceAfter=10)
    s["section"] = ParagraphStyle("section", fontName=BOLD, fontSize=12,
                                  leading=14, textColor=GREEN_DEEP,
                                  spaceBefore=11, spaceAfter=5)
    s["tier"] = ParagraphStyle("tier", fontName=BOLD, fontSize=8.4, leading=11,
                               textColor=GREEN_DEEP, spaceBefore=8, spaceAfter=3)
    s["cell_h"] = ParagraphStyle("cell_h", fontName=BOLD, fontSize=7.2,
                                 leading=9, textColor=WHITE)
    s["cell"] = ParagraphStyle("cell", fontName=BASE, fontSize=7.5, leading=10.2,
                               textColor=INK)
    s["cell_b"] = ParagraphStyle("cell_b", fontName=BOLD, fontSize=7.5,
                                 leading=10.2, textColor=GREEN_DEEP)
    s["mark"] = ParagraphStyle("mark", fontName=BOLD, fontSize=9.2, leading=10.2,
                               textColor=INK, alignment=1)
    s["size"] = ParagraphStyle("size", fontName=BOLD, fontSize=7.0, leading=9,
                               textColor=MUTED, alignment=1)
    s["note"] = ParagraphStyle("note", fontName=BASE, fontSize=7.5, leading=10.5,
                               textColor=MUTED, spaceBefore=6)
    s["callout_h"] = ParagraphStyle("callout_h", fontName=BOLD, fontSize=7.0,
                                    leading=9, textColor=GREEN_DEEP, spaceAfter=2)
    s["callout"] = ParagraphStyle("callout", fontName=BASE, fontSize=7.8,
                                  leading=10.5, textColor=INK)
    return s


def header_footer(canvas, doc, *, kicker, meta, footer):
    """The green band at the top and the hairline footer, on every page."""
    canvas.saveState()
    # top band
    canvas.setFillColor(GREEN_DEEP)
    canvas.rect(0, PAGE_H - 35, PAGE_W, 35, stroke=0, fill=1)
    canvas.setFillColor(WHITE)
    canvas.setFont(BOLD, 7.5)
    canvas.drawString(MARGIN, PAGE_H - 21.5, kicker)
    canvas.setFont(BASE, 7.0)
    canvas.drawRightString(PAGE_W - MARGIN, PAGE_H - 21.5, meta)
    # accent rule under the band
    canvas.setStrokeColor(ACCENT)
    canvas.setLineWidth(1.6)
    canvas.line(0, PAGE_H - 35, PAGE_W, PAGE_H - 35)
    # footer
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.6)
    canvas.line(MARGIN, 44, PAGE_W - MARGIN, 44)
    canvas.setFont(BASE, 6.8)
    canvas.setFillColor(MUTED)
    canvas.drawString(MARGIN, 33, footer)
    canvas.drawRightString(PAGE_W - MARGIN, 33, "Page %d of 2" % doc.page)
    canvas.restoreState()


def badge_row(s, items):
    """The 'START HERE / THEN EXPAND' pair of mint callout boxes."""
    cells = [[Paragraph(h, s["callout_h"]), Paragraph(b, s["callout"])]
             for h, b in items]
    inner = [Table([[c[0]], [c[1]]], colWidths=[CONTENT_W / len(items) - 16])
             for c in cells]
    for t in inner:
        t.setStyle(TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ]))
    outer = Table([inner], colWidths=[CONTENT_W / len(items)] * len(items))
    outer.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), MINT),
        ("LINEBEFORE", (0, 0), (0, -1), 2, ACCENT),
        ("LINEBEFORE", (1, 0), (-1, -1), 2, ACCENT),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return outer


def grid(rows, col_widths, head=None, mark_col=0, size_col=None):
    """A bordered table with alternating panel rows, like the reference lists."""
    data = ([head] if head else []) + rows
    t = Table(data, colWidths=col_widths, repeatRows=1 if head else 0)
    cmds = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.6, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    start = 0
    if head:
        cmds += [("BACKGROUND", (0, 0), (-1, 0), GREEN_DEEP),
                 ("TOPPADDING", (0, 0), (-1, 0), 4),
                 ("BOTTOMPADDING", (0, 0), (-1, 0), 4)]
        start = 1
    for i in range(start, len(data)):
        if (i - start) % 2 == 1:
            cmds.append(("BACKGROUND", (0, i), (-1, i), PANEL))
    if mark_col is not None:
        cmds.append(("ALIGN", (mark_col, 0), (mark_col, -1), "CENTER"))
    if size_col is not None:
        cmds.append(("ALIGN", (size_col, 0), (size_col, -1), "CENTER"))
    t.setStyle(TableStyle(cmds))
    return t
