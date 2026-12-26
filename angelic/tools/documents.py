"""Real Office files: Word, PowerPoint and PDF from simple Markdown, Excel from rows. And reading them back
(read_file uses `extract`). No Office installation is needed."""
from __future__ import annotations

import re
from pathlib import Path

from . import tool

KINDS = (".docx", ".pdf", ".pptx", ".xlsx")
ACCENT = "1F4E79"
_MATH = r"\$(?=\S)(?=[^$\n]*[A-Za-z\\^_=\u0370-\u03ff])[^$\n]*?(?<=[^\s$])\$(?!\d)|\\\(.+?\\\)"      # $E = m c^2$, but not "$5 and $10"
_INLINE = re.compile(rf"(`[^`]+`|{_MATH}|\*\*.+?\*\*|(?<!\w)__.+?__(?!\w)|\*[^*\s][^*]*?\*)")
_PICTURE = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)>]+?)>?(?:\s+\"[^\"]*\")?\s*\)")
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp")


# ── a small Markdown reader shared by all the writers ──
def blocks(text: str) -> list[tuple]:
    """("h", level, text) | ("p", text) | ("li", level, text) | ("ol", number, text) | ("table", rows) |
    ("code", text) | ("break",) | ("eq", formula) | ("img", caption, path) | ("cap", text: the line above or below a table)"""
    out: list[tuple] = []
    lines = (text or "").replace("\r\n", "\n").split("\n")
    i, para = 0, []

    def flush():
        if para:
            out.append(("p", " ".join(para)))
            para.clear()
    while i < len(lines):
        ln = lines[i].rstrip()
        s = ln.strip()
        if s.startswith("```"):
            flush()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            out.append(("code", "\n".join(code)))
        elif not s:
            flush()
        elif s.startswith(("$$", "\\[")):              # a formula on lines of its own
            flush()
            end = "$$" if s[0] == "$" else "\\]"
            text = s[2:]
            while end not in text and i + 1 < len(lines) and lines[i + 1].strip():
                i += 1
                text += " " + lines[i].strip()
            out.append(("eq", text.split(end)[0].strip()))
        elif m := _PICTURE.fullmatch(s):
            flush()
            out.append(("img", m.group(1).strip(), m.group(2).strip()))
        elif re.match(r"(\*\*)?Table \d+(\*\*)?\s*[:.]", s) and len(s) < 300:
            flush()
            out.append(("cap", s))
        elif re.fullmatch(r"-{3,}|\*{3,}|\\pagebreak", s):
            flush()
            out.append(("break",))
        elif m := re.match(r"(#{1,6})\s+(.*)", s):
            flush()
            out.append(("h", len(m.group(1)), m.group(2).strip("# ")))
        elif s.startswith("|") and s.endswith("|") and s.count("|") > 1:
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?|", c) for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                width = max(map(len, rows))
                out.append(("table", [r + [""] * (width - len(r)) for r in rows]))
            continue
        elif m := re.match(r"(\s*)[-*\u2022+]\s+(.*)", ln):
            flush()
            out.append(("li", min(len(m.group(1).expandtabs(4)) // 2, 3), m.group(2)))
        elif m := re.match(r"\s*(\d+)[.)]\s+(.*)", ln):
            flush()
            out.append(("ol", int(m.group(1)), m.group(2)))
        else:
            para.append(s)
        i += 1
    flush()
    return out


def runs(text: str) -> list[tuple[str, str]]:
    """Inline pieces: (style, text) with style "" | "b" | "i" | "c" | "m" (a formula)."""
    out = []
    for part in _INLINE.split(text):
        if not part:
            continue
        if len(part) > 2 and part[0] == part[-1] == "$" or part[:2] == "\\(" and part[-2:] == "\\)":
            out.append(("m", part.strip("$") if part[0] == "$" else part[2:-2]))
        elif len(part) > 4 and part[:2] in ("**", "__") and part[-2:] == part[:2]:
            out.append(("b", part[2:-2]))
        elif len(part) > 2 and part[0] == part[-1] == "`":
            out.append(("c", part[1:-1]))
        elif len(part) > 2 and part[0] == part[-1] == "*":
            out.append(("i", part[1:-1]))
        else:
            out.append(("", part))
    return out


def _plain(text: str) -> str:
    return "".join(_formula(t) if s == "m" else t for s, t in runs(text))


def _formula(tex: str) -> str:
    """A formula as readable text: E = mc\u00b2."""
    from .science_equations import linear, parse
    return linear(parse(tex))


def picture(name: str) -> Path | None:
    """The picture file a document asks for: a full path, or a name in the usual places."""
    from .files import resolve
    raw = name.strip().strip('"').removeprefix("file:///")
    places = [resolve(raw)] if re.search(r"[\\/]", raw) else []
    places += [resolve("documents") / "Figures" / raw, resolve("documents") / raw, resolve("pictures") / raw, resolve("desktop") / raw]
    return next((p for p in places if p.suffix.lower() in PICTURES and p.is_file()), None)


def _print_ready(p: Path):
    """The picture as (stream, width, height), in a form every writer takes."""
    import io

    from PIL import Image
    with Image.open(p) as im:
        w, h = im.size
        if p.suffix.lower() in (".png", ".jpg", ".jpeg"):
            return io.BytesIO(p.read_bytes()), w, h
        out = io.BytesIO()
        im.convert("RGBA" if "A" in im.getbands() or im.mode == "P" else "RGB").save(out, "PNG")
        out.seek(0)
        return out, w, h


def _numbered(caption: str, n: int) -> str:
    """'Figure 2: ...', keeping a number the caption already has."""
    return caption if re.match(r"\W*(fig(ure|\.)?|abb\.?)\s*\d", caption, re.I) else f"Figure {n}: {caption}" if caption else f"Figure {n}"


# ── writers ──
def _docx(path: Path, title: str, content: str):
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
    from docx.oxml import parse_xml
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    from .science_equations import omml, parse
    d = docx.Document()
    d.core_properties.title = title
    normal = d.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(11)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")

    def fill(p, text):
        for style, t in runs(text):
            if style == "m":
                p._p.append(parse_xml(omml(parse(t))))
                continue
            r = p.add_run(t)
            r.bold, r.italic = style == "b" or None, style == "i" or None
            if style == "c":
                r.font.name = "Consolas"
        return p
    if title:
        d.add_heading(title, 0)
    found = blocks(content)
    figures = equations = 0
    many = sum(b[0] == "eq" for b in found) > 1

    def caption(text):
        p = fill(d.add_paragraph(), text)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for r in p.runs:
            r.italic, r.font.size, r.font.color.rgb = True, Pt(9.5), RGBColor(0x55, 0x55, 0x55)
        return p
    for b in found:
        if b[0] == "h":
            d.add_heading(_plain(b[2]), min(b[1], 4))
        elif b[0] == "eq":                 # centred by a tab stop, its number at the right one
            equations += 1
            p = d.add_paragraph()
            room = d.sections[0].page_width - d.sections[0].left_margin - d.sections[0].right_margin
            p.paragraph_format.tab_stops.add_tab_stop(room // 2, WD_TAB_ALIGNMENT.CENTER)
            p.paragraph_format.tab_stops.add_tab_stop(room, WD_TAB_ALIGNMENT.RIGHT)
            p.add_run("\t")
            p._p.append(parse_xml(omml(parse(b[1]))))
            if many:
                p.add_run(f"\t({equations})")
        elif b[0] == "img":
            figures += 1
            data, w, h = _print_ready(picture(b[2]))
            p = d.add_paragraph()
            p.alignment, p.paragraph_format.keep_with_next = WD_ALIGN_PARAGRAPH.CENTER, True
            wide = min(6.0, w / 96, 7.5 * w / h)
            p.add_run().add_picture(data, width=Inches(wide))
            caption(_numbered(b[1], figures))
        elif b[0] == "cap":
            caption(b[1]).paragraph_format.keep_with_next = True
        elif b[0] == "p":
            fill(d.add_paragraph(), b[1])
        elif b[0] == "li":
            fill(d.add_paragraph(style="List Bullet" + (f" {b[1] + 1}" if 0 < b[1] < 3 else "")), b[2])
        elif b[0] == "ol":        # the typed number is kept, so a second list starts again at 1
            p = d.add_paragraph()
            p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Pt(24), Pt(-18)
            fill(p, f"{b[1]}.  {b[2]}")
        elif b[0] == "code":
            r = d.add_paragraph().add_run(b[1])
            r.font.name, r.font.size = "Consolas", Pt(9.5)
        elif b[0] == "break":
            d.add_page_break()
        elif b[0] == "table":
            t = d.add_table(rows=0, cols=len(b[1][0]), style="Light Grid Accent 1")
            for n, row in enumerate(b[1]):
                for cell, text in zip(t.add_row().cells, row, strict=True):
                    p = fill(cell.paragraphs[0], text)
                    if n == 0:
                        for r in p.runs:
                            r.bold = True
                    elif re.fullmatch(r"[-+$€£₦]?[\d,.]+%?", text):
                        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            d.add_paragraph()
    for s in ("Title", "Heading 1", "Heading 2", "Heading 3"):
        d.styles[s].font.color.rgb = RGBColor.from_string(ACCENT)
    d.save(str(path))


def _pdf_fonts() -> tuple[str, str]:
    """Arial from Windows (it has ₦, €, accents); the PDF's own Helvetica if it's missing."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFError, TTFont
    try:
        if "Arial" not in pdfmetrics.getRegisteredFontNames():
            root = Path(r"C:\Windows\Fonts")
            for name, file in (("Arial", "arial.ttf"), ("Arial-Bold", "arialbd.ttf"), ("Arial-Italic", "ariali.ttf"),
                               ("Arial-BI", "arialbi.ttf")):
                pdfmetrics.registerFont(TTFont(name, str(root / file)))
            pdfmetrics.registerFontFamily("Arial", normal="Arial", bold="Arial-Bold", italic="Arial-Italic",
                                          boldItalic="Arial-BI")
        return "Arial", "Arial-Bold"
    except (TTFError, OSError):
        return "Helvetica", "Helvetica-Bold"


def _pdf(path: Path, title: str, content: str):
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle

    from .science_equations import _fonts, flowable, markup, parse
    font, bold = _pdf_fonts()
    blue = colors.HexColor("#" + ACCENT)
    body = ParagraphStyle("body", fontName=font, fontSize=10.5, leading=15, spaceAfter=7)
    cell = ParagraphStyle("cell", parent=body, fontSize=9.5, leading=12.5, spaceAfter=0)
    head = ParagraphStyle("head", parent=cell, fontName=bold, textColor=colors.white)

    def heading(level: int):
        size = {0: 22, 1: 16, 2: 13.5}.get(level, 11.5)
        return ParagraphStyle(f"h{level}", fontName=bold, fontSize=size, leading=size * 1.25, textColor=blue,
                              spaceBefore=0 if level == 0 else 10, spaceAfter=12 if level == 0 else 5, keepWithNext=1)

    def rich(text: str) -> str:
        wrap = {"b": "<b>{}</b>", "i": "<i>{}</i>", "c": '<font face="Courier">{}</font>', "": "{}"}
        out = ""
        for s, t in runs(text):
            if s == "m":
                out += f'<font face="{_fonts()[0]}">{markup(parse(t))}</font>'
            else:
                t = re.sub(r"(https?://[^\s<>]+?)(?=[.,;)]*(\s|$))", lambda m: f'<link href="{m.group(1).replace(chr(34), "%22")}" color="#1F4E79">{m.group(1)}</link>', escape(t)) if s != "c" else escape(t)
                out += wrap[s].format(t)
        return out
    quoted = {'"': "%22"}
    flow = [Paragraph(rich(title), heading(0))] if title else []
    width = A4[0] - 40 * mm
    small = ParagraphStyle("caption", parent=body, fontSize=9, leading=12, alignment=1, textColor=colors.HexColor("#555555"), spaceAfter=10)
    found = blocks(content)
    figures = equations = 0
    many = sum(b[0] == "eq" for b in found) > 1
    for b in found:
        if b[0] == "h":
            flow.append(Paragraph(rich(b[2]), heading(b[1])))
        elif b[0] == "eq":
            equations += 1
            flow.append(flowable(b[1], f"({equations})" if many else ""))
        elif b[0] == "img":
            figures += 1
            data, w, h = _print_ready(picture(b[2]))
            wide = min(width, w * 0.75, 200 * mm * w / h)
            flow.append(KeepTogether([Image(data, wide, wide * h / w), Spacer(1, 4), Paragraph(rich(_numbered(b[1], figures)), small)]))
        elif b[0] == "cap":
            flow.append(Paragraph(rich(b[1]), ParagraphStyle("above", parent=small, spaceAfter=4, keepWithNext=1)))
        elif b[0] == "p":
            flow.append(Paragraph(rich(b[1]), body))
        elif b[0] in ("li", "ol"):
            level = b[1] if b[0] == "li" else 0
            st = ParagraphStyle("li", parent=body, leftIndent=16 + 14 * level, bulletIndent=4 + 14 * level, spaceAfter=3)
            flow.append(Paragraph(rich(b[2]), st, bulletText="\u2022" if b[0] == "li" else f"{b[1]}."))
        elif b[0] == "code":
            flow.append(Preformatted(b[1], ParagraphStyle("code", fontName="Courier", fontSize=8.5, leading=11,
                                                          backColor=colors.whitesmoke, spaceAfter=8), maxLineLength=95))
        elif b[0] == "break":
            flow.append(PageBreak())
        elif b[0] == "table":
            data = [[Paragraph(rich(c), head if n == 0 else cell) for c in row] for n, row in enumerate(b[1])]
            t = Table(data, colWidths=[width / len(data[0])] * len(data[0]), repeatRows=1)
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), blue), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C5CDD6")),
                                   ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6F9")])]))
            flow += [t, Spacer(1, 9)]

    def number(canvas, doc):
        canvas.setFont(font, 8.5)
        canvas.setFillColor(colors.grey)
        canvas.drawRightString(A4[0] - 20 * mm, 11 * mm, str(doc.page))
    SimpleDocTemplate(str(path), pagesize=A4, title=title or path.stem, leftMargin=20 * mm, rightMargin=20 * mm,
                      topMargin=20 * mm, bottomMargin=20 * mm).build(flow or [Spacer(1, 1)], onFirstPage=number,
                                                                     onLaterPages=number)


def slides_from(content: str) -> list[dict]:
    """Every "# heading" (or "---") starts a slide; its bullets / text / table follow; "Notes: ..." = speaker notes."""
    out: list[dict] = []
    for b in blocks(content):
        if b[0] == "break":
            if out and (out[-1]["items"] or out[-1]["table"] or out[-1]["pictures"]):
                out.append({"title": "", "items": [], "table": None, "notes": "", "pictures": []})
            continue
        if b[0] == "h" and b[1] <= 2 and not (out and not out[-1]["title"] and not out[-1]["items"]):
            out.append({"title": _plain(b[2]), "items": [], "table": None, "notes": "", "pictures": []})
            continue
        if not out:
            out.append({"title": "", "items": [], "table": None, "notes": "", "pictures": []})
        cur = out[-1]
        if b[0] == "h":
            if not cur["title"]:
                cur["title"] = _plain(b[2])
            else:
                cur["items"].append((0, f"**{b[2]}**"))
        elif b[0] == "table":
            cur["table"] = b[1]
        elif b[0] == "img":
            cur["pictures"].append((b[1], b[2]))
        elif b[0] == "eq":
            cur["items"].append((0, _formula(b[1])))
        elif b[0] == "p" and re.match(r"notes?:", b[1], re.I):
            cur["notes"] = _plain(b[1].split(":", 1)[1]).strip()
        elif b[0] in ("li", "ol"):
            cur["items"].append((b[1] if b[0] == "li" else 0, b[2] if b[0] == "li" else f"{b[1]}. {b[2]}"))
        else:
            cur["items"].append((0, b[1]))
    return [s for s in out if s["title"] or s["items"] or s["table"] or s["pictures"]]


def _pptx(path: Path, title: str, content: str):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_AUTO_SIZE
    from pptx.util import Inches, Pt
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blue, dark = RGBColor.from_string(ACCENT), RGBColor(0x26, 0x32, 0x38)

    def box(slide, x, y, w, h):
        tf = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
        tf.word_wrap, tf.auto_size = True, MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
        return tf

    def fill(p, text, size, color, bold=False):
        for style, t in runs(text):
            r = p.add_run()
            r.text = _formula(t) if style == "m" else t
            r.font.size, r.font.color.rgb, r.font.name = Pt(size), color, "Calibri"
            r.font.bold, r.font.italic = bold or style == "b", style == "i"

    def bar(slide, x, y, w, h):
        s = slide.shapes.add_shape(1, Inches(x), Inches(y), Inches(w), Inches(h))
        s.fill.solid()
        s.fill.fore_color.rgb = blue
        s.line.fill.background()
    blank = prs.slide_layouts[6]
    slides = slides_from(content)
    if title:
        s = prs.slides.add_slide(blank)
        bar(s, 0, 0, 0.35, 7.5)
        fill(box(s, 1.1, 2.6, 11, 1.6).paragraphs[0], title, 44, blue, True)
        if slides and not slides[0]["title"] and slides[0]["items"]:      # text before the first heading: subtitle
            fill(box(s, 1.1, 4.3, 11, 1).paragraphs[0], slides.pop(0)["items"][0][1], 20, dark)
    for sl in slides:
        s = prs.slides.add_slide(blank)
        bar(s, 0.6, 1.3, 1.2, 0.06)
        fill(box(s, 0.6, 0.4, 12.1, 0.85).paragraphs[0], sl["title"], 30, blue, True)
        size = 22 if len(sl["items"]) <= 6 else 18 if len(sl["items"]) <= 9 else 15
        top = 1.65
        shown = [(c, picture(q)) for c, q in sl["pictures"][:2]]
        half = 5.6 if shown and sl["items"] else 12.1               # text on the left, the picture beside it
        for k, (cap, file) in enumerate(shown):
            data, w, h = _print_ready(file)
            x0 = 0.6 + (6.0 if sl["items"] else 0) + (0 if sl["items"] or len(shown) == 1 else k * 6.15)
            room_w = 6.1 if sl["items"] or len(shown) == 2 else 12.1
            room_h = (5.1 if len(shown) == 1 or not sl["items"] else 2.4) - (0.35 if cap else 0)
            wide = min(room_w, room_h * w / h)
            y0 = 1.65 + (k * 2.7 if sl["items"] else 0)
            s.shapes.add_picture(data, Inches(x0 + (room_w - wide) / 2), Inches(y0), Inches(wide))
            if cap:
                fill(box(s, x0, y0 + wide * h / w + 0.05, room_w, 0.35).paragraphs[0], cap, 12, dark)
        if sl["items"]:
            tf = box(s, 0.6, top, half, 2.2 if sl["table"] else 5.3)
            for n, (level, text) in enumerate(sl["items"]):
                p = tf.paragraphs[0] if n == 0 else tf.add_paragraph()
                p.space_after = Pt(9)
                fill(p, "      " * level + "\u2022  " + text, size - 2 * level, dark)
            top += 2.3
        if sl["table"]:
            rows = sl["table"][:14]
            t = s.shapes.add_table(len(rows), len(rows[0]), Inches(0.6), Inches(top), Inches(12.1),
                                   Inches(0.42 * len(rows))).table
            for r, row in enumerate(rows):
                for c, text in enumerate(row):
                    p = t.cell(r, c).text_frame.paragraphs[0]
                    fill(p, text, 14, RGBColor(255, 255, 255) if r == 0 else dark, r == 0)
        if sl["notes"]:
            s.notes_slide.notes_text_frame.text = sl["notes"]
    prs.save(str(path))


def _value(v):
    """Typed-in text that is really a number becomes one, so Excel can calculate with it."""
    if not isinstance(v, str):
        return v if v is None or isinstance(v, (int, float, bool)) else str(v)
    s = v.strip()
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?|-?(0|[1-9]\d{0,14})(\.\d+)?", s):
        n = float(s.replace(",", ""))
        return int(n) if n.is_integer() and "." not in s else n
    return v


def _xlsx(path: Path, title: str, sheets: list):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.title = title or path.stem
    for n, sh in enumerate(sheets, 1):
        name = re.sub(r"[\[\]:*?/\\]", " ", str(sh.get("name") or f"Sheet{n}"))[:31]
        ws = wb.create_sheet(name)
        rows = [r if isinstance(r, list) else [r] for r in sh.get("rows") or []]
        for r in rows:
            ws.append([_value(v) for v in r])
        if not rows:
            continue
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=ACCENT)
            c.alignment = Alignment(vertical="center", wrap_text=True)
        ws.freeze_panes = "A2"
        if len(rows) > 1:
            ws.auto_filter.ref = ws.dimensions
        for i in range(1, ws.max_column + 1):
            texts = [str(r[i - 1]) for r in rows if len(r) >= i and not str(r[i - 1]).startswith("=")]
            ws.column_dimensions[get_column_letter(i)].width = min(60, max([10, *(len(t) + 3 for t in texts)]))
    wb.save(str(path))


def free_name(p: Path) -> Path:
    """The path itself, or "name (2)" if something is already there."""
    n, q = 2, p
    while q.exists():
        q = p.with_name(f"{p.stem} ({n}){p.suffix}")
        n += 1
    return q


@tool("make_document",
      "Create a Word (.docx), PDF (.pdf), PowerPoint (.pptx) or Excel (.xlsx) file; the ending of `path` decides. "
      "Word / PDF / PowerPoint: `content` in Markdown (# headings, - bullets, 1. lists, **bold**, | tables |, --- = "
      "new page, pictures ![caption](C:\\path\\fig.png), formulas $E = m c^2$ in a line or $$\\sigma = \\frac{M c}{I}$$ on their own). PowerPoint: each '# heading' starts a slide with its bullets; 'Notes: ...' = speaker notes. "
      "Excel: `sheets` = [{name, rows}], the first row is the header, formulas start with '='. An existing file is "
      "kept (the new one gets a number) unless overwrite=true.",
      {"path": {"type": "string", "description": "e.g. Documents\\Report.docx; just a name goes to Documents"},
       "title": {"type": "string"}, "content": {"type": "string"},
       "sheets": {"type": "array", "items": {"type": "object", "properties": {
           "name": {"type": "string"}, "rows": {"type": "array", "items": {"type": "array", "items": {}}}}}},
       "overwrite": {"type": "boolean"}},
      ["path"], group="documents")
def make_document(ctx, path: str, title: str = "", content: str = "", sheets: list | None = None,
                  overwrite: bool = False):
    p = target_path(path)
    kind = p.suffix.lower()
    if kind not in KINDS:
        return "Error: the file name must end in .docx, .pdf, .pptx or .xlsx."
    if kind == ".xlsx":
        if not sheets:
            tables = [b[1] for b in blocks(content) if b[0] == "table"]
            sheets = [{"name": f"Sheet{i}", "rows": t} for i, t in enumerate(tables, 1)]
        sheets = [s for s in sheets if isinstance(s, dict)]
        if not any(s.get("rows") for s in sheets):
            return "Error: give `sheets`: [{\"name\": \"Budget\", \"rows\": [[\"Item\", \"Cost\"], [\"Rent\", 500]]}]."
    elif not content.strip():
        return "Error: `content` is empty: write the whole document in Markdown."
    if kind != ".xlsx":
        gone = [b[2] for b in blocks(content) if b[0] == "img" and picture(b[2]) is None]
        if gone:
            return "Error: no picture file at " + "; ".join(gone) + ". Give the full path of a saved PNG or JPG (plot and data_analysis tell it), or leave the picture out."
        if inside := [m.group(0) for b in blocks(content) if b[0] in ("p", "li") for m in _PICTURE.finditer(b[-1])]:
            return f"Error: put the picture on a line of its own: {inside[0]}"
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists() and overwrite:
        from send2trash import send2trash
        send2trash(str(p))              # the old version can still be got back from the Recycle Bin
    p = free_name(p)
    if kind == ".xlsx":
        _xlsx(p, title, sheets)
        made = f"{len(sheets)} sheet(s), " + ", ".join(f"{len(s.get('rows') or [])} rows" for s in sheets)
    else:
        {".docx": _docx, ".pdf": _pdf, ".pptx": _pptx}[kind](p, title, content)
        made = f"{len(slides_from(content)) + bool(title)} slides" if kind == ".pptx" else f"{len(content.split())} words"
    return f"Created {p} ({made}, {p.stat().st_size // 1024 + 1} KB). open_target shows it to the user."


def target_path(path: str) -> Path:
    from .files import resolve
    raw = (path or "").strip().strip('"')
    if raw and not re.search(r"[\\/]", raw):
        return resolve("documents") / raw
    first, _, rest = raw.replace("/", "\\").partition("\\")
    if rest and first.lower() in ("desktop", "documents", "downloads"):      # "Desktop\\x.pdf" = the user's Desktop
        return resolve(first) / rest
    return resolve(raw)


# ── reading ──
def extract(p: Path) -> str:
    """The text of a Word, Excel or PowerPoint file."""
    kind = p.suffix.lower()
    if kind == ".docx":
        import docx
        from docx.table import Table
        out = []
        for item in docx.Document(str(p)).iter_inner_content():
            if isinstance(item, Table):
                out += [" | ".join(c.text.strip() for c in row.cells) for row in item.rows]
            else:
                out.append(item.text)
        return "\n".join(out)
    if kind in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(str(p), read_only=True, data_only=False)
        shown = load_workbook(str(p), read_only=True, data_only=True)      # the results Excel last calculated
        out = []
        for ws in wb.worksheets:
            out.append(f"--- sheet {ws.title} ---")
            for row, vals in zip(ws.iter_rows(values_only=True), shown[ws.title].iter_rows(values_only=True),
                                 strict=False):
                if any(c is not None for c in row):
                    out.append(" | ".join("" if c is None else f"{v} ({c})" if isinstance(c, str) and c.startswith("=")
                                          and v is not None else str(c) for c, v in zip(row, vals, strict=False)))
        wb.close()
        shown.close()
        return "\n".join(out)
    from pptx import Presentation
    out = []
    for n, s in enumerate(Presentation(str(p)).slides, 1):
        out.append(f"--- slide {n} ---")
        for sh in s.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                out.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                out += [" | ".join(c.text for c in r.cells) for r in sh.table.rows]
        if s.has_notes_slide and s.notes_slide.notes_text_frame.text.strip():
            out.append("Notes: " + s.notes_slide.notes_text_frame.text)
    return "\n".join(out)
