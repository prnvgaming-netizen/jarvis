"""Lecture Autopilot's PDF: notes + important exam questions with answers + flashcards, ready to print or share."""

import html
import re
from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (HRFlowable, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

FONTS = Path(r"C:\Windows\Fonts")
_reg = {}


def _fonts():
    if _reg:
        return _reg
    for name, file in (("Body", "segoeui.ttf"), ("Body-B", "segoeuib.ttf"), ("Body-I", "segoeuii.ttf"),
                       ("Mono", "consola.ttf")):
        try:
            pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
            _reg[name] = name
        except Exception:
            _reg[name] = {"Body": "Helvetica", "Body-B": "Helvetica-Bold", "Body-I": "Helvetica-Oblique",
                          "Mono": "Courier"}[name]
    try:
        pdfmetrics.registerFontFamily("Body", normal=_reg["Body"], bold=_reg["Body-B"], italic=_reg["Body-I"],
                                      boldItalic=_reg["Body-B"])
    except Exception:
        pass
    return _reg


def _styles():
    f = _fonts()
    ink, accent = colors.HexColor("#14202b"), colors.HexColor("#0a6e8a")
    return {
        "title": ParagraphStyle("t", fontName=f["Body-B"], fontSize=21, leading=26, textColor=ink, alignment=TA_CENTER),
        "sub": ParagraphStyle("s", fontName=f["Body"], fontSize=9.5, leading=13, textColor=colors.HexColor("#5b6b78"),
                              alignment=TA_CENTER),
        "h1": ParagraphStyle("h1", fontName=f["Body-B"], fontSize=15, leading=19, textColor=accent, spaceBefore=12,
                             spaceAfter=5),
        "h2": ParagraphStyle("h2", fontName=f["Body-B"], fontSize=12.5, leading=16, textColor=ink, spaceBefore=9,
                             spaceAfter=3),
        "h3": ParagraphStyle("h3", fontName=f["Body-B"], fontSize=11, leading=14, textColor=ink, spaceBefore=6,
                             spaceAfter=2),
        "body": ParagraphStyle("b", fontName=f["Body"], fontSize=10.5, leading=15, textColor=ink, spaceAfter=4),
        "bullet": ParagraphStyle("bl", fontName=f["Body"], fontSize=10.5, leading=15, textColor=ink, leftIndent=14,
                                 bulletIndent=4, spaceAfter=2),
        "q": ParagraphStyle("q", fontName=f["Body-B"], fontSize=10.8, leading=15, textColor=ink, spaceBefore=7),
        "a": ParagraphStyle("a", fontName=f["Body"], fontSize=10.5, leading=15, textColor=ink, leftIndent=12,
                            spaceAfter=3),
        "code": ParagraphStyle("c", fontName=f["Mono"], fontSize=9, leading=12, textColor=ink,
                               backColor=colors.HexColor("#f2f5f7"), borderPadding=5, leftIndent=6, spaceAfter=6),
        "cell": ParagraphStyle("cell", fontName=f["Body"], fontSize=9.5, leading=13, textColor=ink),
    }


EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍⭐⬆⤴⤵]+")


def inline(text: str) -> str:
    """Markdown-ish inline -> ReportLab markup (bold, italic, code), everything else escaped."""
    t = html.escape(EMOJI.sub("", str(text)).strip(), quote=False)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"`([^`]+)`", lambda m: f'<font name="{_fonts()["Mono"]}">{m.group(1)}</font>', t)
    return t


def _table(rows: list[str], st: dict):
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows
             if not re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", r)]
    if not cells:
        return None
    n = max(len(r) for r in cells)
    data = [[Paragraph(("<b>%s</b>" if i == 0 else "%s") % inline(r[j] if j < len(r) else ""), st["cell"])
             for j in range(n)] for i, r in enumerate(cells)]
    t = Table(data, colWidths=[174 * mm / n] * n, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d3da")),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e3f1f5")),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return t


def markdown_flow(md: str, st: dict) -> list:
    out, code, in_code, table = [], [], False, []
    lines = str(md).splitlines() + [""]
    for raw in lines:
        line = raw.rstrip()
        if not in_code and line.strip().startswith("|") and line.strip().endswith("|"):
            table.append(line)
            continue
        if table:
            t = _table(table, st)
            if t:
                out += [t, Spacer(1, 6)]
            table = []
        if line.strip().startswith("```"):
            if in_code:
                out.append(Preformatted("\n".join(code), st["code"]))
                code = []
            in_code = not in_code
            continue
        if in_code:
            code.append(raw)
            continue
        s = line.strip()
        if not s:
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            lvl = len(m.group(1))
            if lvl == 1:
                continue  # the document title is already on top
            out.append(Paragraph(inline(m.group(2)), st["h1" if lvl == 2 else "h2" if lvl == 3 else "h3"]))
            continue
        m = re.match(r"^([-*+]|\d+[.)])\s+(.*)", s)
        if m:
            sym = "•" if not m.group(1)[0].isdigit() else m.group(1)
            indent = (len(line) - len(line.lstrip())) // 2
            p = ParagraphStyle("x", parent=st["bullet"], leftIndent=14 + 12 * indent, bulletIndent=4 + 12 * indent)
            out.append(Paragraph(inline(m.group(2)), p, bulletText=sym))
            continue
        if re.fullmatch(r"[-*_]{3,}", s):
            out.append(HRFlowable(width="100%", color=colors.HexColor("#d5dde3"), spaceBefore=4, spaceAfter=4))
            continue
        out.append(Paragraph(inline(s), st["body"]))
    if code:
        out.append(Preformatted("\n".join(code), st["code"]))
    return out


def build(path: Path, title: str, source: str, minutes: int, r: dict, exam: dict) -> Path:
    st = _styles()
    story = [Paragraph(inline(title), st["title"]), Spacer(1, 4),
             Paragraph(inline(f"Lecture notes by JARVIS · {datetime.now():%d %b %Y, %I:%M %p}"
                              + (f" · {minutes} min" if minutes else "") + (f" · from: {source}" if source else "")),
                       st["sub"]),
             Spacer(1, 6), HRFlowable(width="100%", color=colors.HexColor("#0a6e8a"), thickness=1.2), Spacer(1, 6)]
    if r.get("summary"):
        story += [Paragraph("Summary", st["h1"]), Paragraph(inline(r["summary"]), st["body"])]
    if r.get("key_points"):
        story.append(Paragraph("Key points", st["h1"]))
        story += [Paragraph(inline(k), st["bullet"], bulletText="•") for k in r["key_points"]]
    if r.get("notes_markdown"):
        story.append(Paragraph("Notes", st["h1"]))
        story += markdown_flow(r["notes_markdown"], st)

    short_qs, long_qs = exam.get("two_marks") or [], exam.get("long_answers") or []
    if short_qs or long_qs:
        story.append(PageBreak())
        story.append(Paragraph("Important questions", st["h1"]))
    if short_qs:
        story.append(Paragraph("Short answers (2 marks)", st["h2"]))
        for i, q in enumerate(short_qs, 1):
            story.append(KeepTogether([Paragraph(inline(f"{i}. {q.get('q', '')}"), st["q"]),
                                       Paragraph(inline(q.get("a", "")), st["a"])]))
    if long_qs:
        story.append(Paragraph("Long answers (10 marks)", st["h2"]))
        for i, q in enumerate(long_qs, 1):
            story.append(Paragraph(inline(f"{i}. {q.get('q', '')}"), st["q"]))
            story += markdown_flow(q.get("a", ""), st)

    cards = r.get("flashcards") or []
    if cards:
        story += [Spacer(1, 6), Paragraph("Flashcards (also added to JARVIS Study)", st["h1"])]
        rows = [[Paragraph("<b>Question</b>", st["cell"]), Paragraph("<b>Answer</b>", st["cell"])]]
        rows += [[Paragraph(inline(c.get("q", "")), st["cell"]), Paragraph(inline(c.get("a", "")), st["cell"])]
                 for c in cards]
        t = Table(rows, colWidths=[78 * mm, 92 * mm], repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d3da")),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e3f1f5")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        story.append(t)
    if r.get("questions"):
        story.append(Paragraph("Doubts to ask the teacher", st["h1"]))
        story += [Paragraph(inline(q), st["bullet"], bulletText="?") for q in r["questions"]]

    def footer(c, d):
        c.saveState()
        c.setFont(_fonts()["Body"], 8)
        c.setFillColor(colors.HexColor("#8a99a5"))
        c.drawString(18 * mm, 10 * mm, title[:90])
        c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {d.page}")
        c.restoreState()

    path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title=title, author="JARVIS")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return path
