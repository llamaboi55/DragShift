"""Format conversions. Every function takes a source path and returns a list of
output paths written next to the source."""
from __future__ import annotations

import csv
import html
import io
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageOps

from .util import UserError, sibling

try:  # HEIC / HEIF support
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIF_OK = True
except Exception:  # pragma: no cover
    HEIF_OK = False

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz  # type: ignore

IMAGE_TARGETS = ["PNG", "JPG", "WEBP", "HEIC", "TIFF", "AVIF", "BMP", "PDF", "ICO", "GIF"]
PDF_TARGETS = ["JPG", "PNG", "DOCX", "TXT"]
DOCX_TARGETS = ["PDF", "TXT"]
TEXT_TARGETS = ["PDF", "DOCX"]
CSV_TARGETS = ["JSON", "YAML"]

PIL_FORMAT = {"PNG": "PNG", "JPG": "JPEG", "WEBP": "WEBP", "HEIC": "HEIF", "TIFF": "TIFF",
              "AVIF": "AVIF", "BMP": "BMP", "PDF": "PDF", "ICO": "ICO", "GIF": "GIF"}
NO_ALPHA = {"JPG", "PDF", "BMP"}


# ---------------------------------------------------------------- images
def screen_mode(im: Image.Image) -> Image.Image:
    """Any picture as L, RGB or RGBA. Pillow cuts 16-bit and float greys off at 255, which turns
    a scan completely white, so those are scaled down first."""
    if im.mode in ("RGB", "RGBA", "L"):
        return im
    if im.mode in ("P", "LA", "PA"):
        return im.convert("RGBA")
    if im.mode.startswith("I") or im.mode == "F":
        import numpy as np
        a = np.nan_to_num(np.asarray(im).astype(np.float64), posinf=0, neginf=0)
        low, high = min(0.0, float(a.min())), float(a.max())
        if im.mode.startswith("I;16"):
            top = 65535.0
        elif im.mode == "F" and high <= 1:
            top = 1.0
        else:  # no fixed white point: 8-bit values, then 16-bit values, then the brightest pixel
            top = next((t for t in (255.0, 65535.0) if high <= t), high)
        a = (a - low) * 255 / ((top - low) or 1)
        return Image.fromarray(a.round().clip(0, 255).astype(np.uint8))
    return im.convert("RGB")


def open_image(path: str | Path) -> Image.Image:
    im = Image.open(path)
    im.seek(0)
    im = ImageOps.exif_transpose(im)  # honour camera rotation
    im = screen_mode(im)
    return im


def open_preview(path: str | Path, max_side: int = 1400) -> Image.Image:
    """Fast, reduced-size decode for on-screen previews (JPEG decodes at 1/2, 1/4, 1/8 scale)."""
    im = Image.open(path)
    im.seek(0)
    if im.format == "JPEG":
        im.draft("RGB", (max_side, max_side))
    im = ImageOps.exif_transpose(im)
    im = screen_mode(im)
    if max(im.size) > max_side:
        im.thumbnail((max_side, max_side), Image.LANCZOS)
    return im


def open_pdf(path: str | Path):
    doc = fitz.open(path)
    if doc.needs_pass:
        doc.close()
        raise UserError("This PDF is password-protected. Remove the password first.")
    return doc


def flatten(im: Image.Image, bg=(255, 255, 255)) -> Image.Image:
    if im.mode == "RGBA":
        base = Image.new("RGB", im.size, bg)
        base.paste(im, mask=im.split()[3])
        return base
    return im.convert("RGB") if im.mode != "RGB" else im


def save_image(im: Image.Image, out: Path, target: str, quality: int | None = None, exif=None) -> None:
    from .util import CONFIG
    quality = quality or int(CONFIG.get("jpg_quality", 90))
    target = target.upper()
    fmt = PIL_FORMAT[target]
    if target in NO_ALPHA:
        im = flatten(im)
    kw: dict = {}
    if target in ("JPG", "WEBP", "AVIF", "HEIC"):
        kw["quality"] = quality
    if target == "JPG":
        kw.update(optimize=True, progressive=True)
    if target == "PNG":
        kw["optimize"] = True
    if target == "ICO":
        side = min(256, max(im.size))
        im = ImageOps.contain(im.convert("RGBA"), (side, side))
        kw["sizes"] = [(s, s) for s in (16, 24, 32, 48, 64, 128, 256) if s <= side]
    if target == "PDF":
        kw["resolution"] = 150.0
    if exif and target in ("JPG", "WEBP", "PNG", "TIFF"):
        kw["exif"] = exif
    atomic_save(lambda dst: im.save(dst, fmt, **kw), out)


def atomic_save(write, out):
    """Write to a hidden temp file, then rename: Explorer never shows a half-written file."""
    import os
    if not isinstance(out, (str, Path)):
        write(out)  # in-memory buffer
        return
    out = Path(out)
    tmp = out.with_name(f".~{out.name}.part")
    try:
        write(tmp)
        os.replace(tmp, out)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def image_to(src: str | Path, target: str) -> list[Path]:
    target = target.upper()
    im = open_image(src)
    out = sibling(src, ext="." + target.lower())
    save_image(im, out, target)
    return [out]


def images_to_single_pdf(srcs: list[str | Path]) -> list[Path]:
    pages = [flatten(open_image(s)) for s in srcs]
    out = sibling(srcs[0], "Combined", ".pdf")
    pages[0].save(out, "PDF", resolution=150.0, save_all=True, append_images=pages[1:])
    return [out]


# ---------------------------------------------------------------- PDF
def pdf_to_images(src: str | Path, target: str, dpi: int | None = None) -> list[Path]:
    from .util import CONFIG
    dpi = dpi or int(CONFIG.get("pdf_dpi", 200))
    target = target.upper()
    outs = []
    with open_pdf(src) as doc:
        n = doc.page_count
        for i, page in enumerate(doc):
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            label = f"page {i + 1}" if n > 1 else ""
            out = sibling(src, label, "." + target.lower())
            save_image(im, out, target)
            outs.append(out)
    return outs


def pdf_to_txt(src: str | Path) -> list[Path]:
    with open_pdf(src) as doc:
        text = "\n\f\n".join(page.get_text("text") for page in doc)
    out = sibling(src, ext=".txt")
    out.write_text(text, encoding="utf-8")
    return [out]


def _page_tables(page) -> list[tuple[tuple, tuple]]:
    """Tables drawn with lines, as (box, (rows of text, column widths in points)). A single box around text is not a table."""
    try:
        found = page.find_tables().tables
    except (ImportError, AttributeError):
        raise
    except Exception:  # a page it can't read keeps its text, without the table
        return []
    out = []
    for t in found:
        rows = [[" ".join((c or "").split()) for c in row] for row in t.extract()]
        if len(rows) > 1 and len(rows[0]) > 1 and sum(bool(c) for r in rows for c in r) > 2:
            x = sorted({round(c[0]) for r in t.rows for c in r.cells if c} | {round(t.bbox[2])})
            wide = [b - a for a, b in zip(x, x[1:])]
            out.append((tuple(t.bbox), (rows, wide if len(wide) == len(rows[0]) else None)))
    return out


def _columns(band: list[tuple], x: float) -> list[tuple]:
    """Left side, then right side, if both are prose. Short pieces side by side are a form (label, value) and stay put."""
    left, right = [i for i in band if i[0][2] <= x], [i for i in band if i[0][0] >= x]
    prose = all(s and sum(len(i[2][0]) for i in s if i[1] == "text") / len(s) >= 80 for s in (left, right))
    return left + right if prose else band


def _reading_order(items: list[tuple]) -> list[tuple]:
    """Top to bottom, with two columns read one after the other between things that run across the page.
    An item is (box, kind, data)."""
    items = sorted(items, key=lambda i: (i[0][1], i[0][0]))
    if len(items) < 3:
        return items
    lo, hi = min(i[0][0] for i in items), max(i[0][2] for i in items)
    best, moved = items, 0
    for x in {i[0][2] + 1 for i in items if lo + (hi - lo) * 0.25 < i[0][2] < lo + (hi - lo) * 0.75}:
        out, band, n = [], [], 0
        for i in items + [((lo, 0, hi, 0), "end", None)]:
            if i[0][2] <= x or i[0][0] >= x:
                band.append(i)
                continue
            cols = _columns(band, x)
            n += len(band) if cols is not band else 0
            out += cols + [i]
            band = []
        if n > moved:
            best, moved = out[:-1], n
    return best


def pdf_to_docx(src: str | Path) -> list[Path]:
    """Text blocks become paragraphs, tables and embedded images are kept, one Word page per PDF page."""
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Inches

    d = Document()
    with open_pdf(src) as doc:
        for pno, page in enumerate(doc):
            if pno:
                d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
            tables = _page_tables(page)
            items = [(box, "table", t) for box, t in tables]
            inside = lambda b: any(x0 <= (b[0] + b[2]) / 2 <= x1 and y0 <= (b[1] + b[3]) / 2 <= y1
                                   for (x0, y0, x1, y1), _ in tables)
            for b in page.get_text("dict")["blocks"]:
                box = tuple(b["bbox"])
                if b.get("type") == 0:
                    lines = []
                    size = 11.0
                    bold = False
                    for ln in b["lines"]:
                        spans = ln["spans"]
                        if tables and inside(ln["bbox"]):
                            continue
                        if spans:
                            size = max(size, max(s["size"] for s in spans)) if not lines else size
                            bold = bold or any("Bold" in s["font"] for s in spans)
                        lines.append("".join(s["text"] for s in spans))
                    txt = " ".join(l.strip() for l in lines).strip()
                    if txt:
                        items.append((box, "text", (txt, size, bold)))
                elif b.get("type") == 1 and b.get("image"):
                    items.append((box, "img", (b["image"], box)))
            for _, kind, data in _reading_order(items):
                if kind == "table":
                    rows, wide = data
                    t = d.add_table(rows=len(rows), cols=len(rows[0]), style="Table Grid")
                    fit = min(1.0, 432 / sum(wide)) / 72 if wide else 0   # 6 inches fit between Word's margins
                    for cells, row in zip(t.rows, rows):
                        for c, (cell, text) in enumerate(zip(cells.cells, row)):
                            cell.text = text
                            if wide:
                                cell.width = Inches(wide[c] * fit)
                    d.add_paragraph()
                elif kind == "text":
                    txt, size, bold = data
                    if size >= 16:
                        d.add_heading(txt, level=1 if size >= 20 else 2)
                    else:
                        p = d.add_paragraph()
                        r = p.add_run(txt)
                        r.bold = bold and len(txt) < 120
                else:
                    raw, bbox = data
                    width_in = min(6.5, max(0.5, (bbox[2] - bbox[0]) / 72))
                    try:
                        d.add_picture(io.BytesIO(raw), width=Inches(width_in))
                    except Exception:
                        pass
    out = sibling(src, ext=".docx")
    d.save(out)
    return [out]


# ---------------------------------------------------------------- DOCX
def _docx_paragraph_html(p) -> str:
    parts = []
    for r in p.runs:
        t = html.escape(r.text)
        if not t:
            continue
        if r.bold:
            t = f"<b>{t}</b>"
        if r.italic:
            t = f"<i>{t}</i>"
        if r.underline:
            t = f"<u>{t}</u>"
        parts.append(t)
    body = "".join(parts) or "&nbsp;"
    style = (p.style.name or "").lower() if p.style is not None else ""
    if style.startswith("heading"):
        lvl = "".join(c for c in style if c.isdigit()) or "1"
        lvl = str(min(int(lvl), 6))
        return f"<h{lvl}>{body}</h{lvl}>"
    if style == "title":
        return f"<h1>{body}</h1>"
    if "list" in style:
        return f"<p>&bull; {body}</p>"
    return f"<p>{body}</p>"


def docx_to_html(src: str | Path) -> str:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = Document(src)
    out = []
    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            out.append(_docx_paragraph_html(Paragraph(child, d)))
        elif tag == "tbl":
            t = Table(child, d)
            rows = []
            for row in t.rows:
                cells = "".join(f"<td>{html.escape(c.text)}</td>" for c in row.cells)
                rows.append(f"<tr>{cells}</tr>")
            out.append("<table>" + "".join(rows) + "</table>")
    return "\n".join(out)


def docx_to_txt(src: str | Path) -> list[Path]:
    from docx import Document
    d = Document(src)
    lines = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            lines.append("\t".join(c.text for c in row.cells))
    out = sibling(src, ext=".txt")
    out.write_text("\n".join(lines), encoding="utf-8")
    return [out]


def _word_to_pdf(src: Path, out: Path) -> bool:
    """Use Microsoft Word (if installed) for a perfect-fidelity export."""
    if sys.platform != "win32":
        return False
    try:
        import win32com.client  # type: ignore
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        try:
            doc = word.Documents.Open(str(src.resolve()), ReadOnly=True)
            doc.SaveAs(str(out.resolve()), FileFormat=17)  # wdFormatPDF
            doc.Close(False)
        finally:
            word.Quit()
        return out.exists()
    except Exception:
        return False


CSS = """
* { font-family: sans-serif; }
body { font-size: 11pt; line-height: 1.35; }
h1 { font-size: 20pt; } h2 { font-size: 16pt; } h3 { font-size: 13pt; }
p { margin: 0 0 6pt 0; }
pre { font-family: monospace; font-size: 9.5pt; white-space: pre-wrap; }
table { border-collapse: collapse; margin: 6pt 0; }
td { border: 1px solid #888; padding: 3pt 5pt; font-size: 10pt; }
"""


def html_to_pdf(body_html: str, out: Path) -> None:
    story = fitz.Story(html=body_html, user_css=CSS)
    writer = fitz.DocumentWriter(str(out))
    mediabox = fitz.paper_rect("letter")
    where = mediabox + (54, 54, -54, -54)
    more = True
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()


def docx_to_pdf(src: str | Path) -> list[Path]:
    src = Path(src)
    out = sibling(src, ext=".pdf")
    if not _word_to_pdf(src, out):
        html_to_pdf(docx_to_html(src), out)
    return [out]


# ---------------------------------------------------------------- text
def read_text(src: str | Path) -> str:
    raw = Path(src).read_bytes()
    # UTF-16 only with its marker: almost any file of even length "decodes" as UTF-16, into gibberish.
    marked = raw[:2] in (b"\xff\xfe", b"\xfe\xff")
    for enc in ("utf-16",) * marked + ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def text_to_pdf(src: str | Path) -> list[Path]:
    out = sibling(src, ext=".pdf")
    html_to_pdf(f"<pre>{html.escape(read_text(src))}</pre>", out)
    return [out]


def text_to_docx(src: str | Path) -> list[Path]:
    from docx import Document
    d = Document()
    for line in read_text(src).splitlines():
        d.add_paragraph(line)
    out = sibling(src, ext=".docx")
    d.save(out)
    return [out]


def read_csv(src: str | Path) -> list[dict[str, str]]:
    """Rows as {column: text}. Values stay text, so 00123 and 1.10 are not changed."""
    text = read_text(src)
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    sep = max(",;\t|", key=first.count)  # Excel writes ; in many countries
    try:
        rows = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=sep) if any(c.strip() for c in r)]
    except csv.Error as e:
        raise UserError("This CSV can't be read") from e
    if not rows:
        raise UserError("This CSV is empty")
    head, names = rows[0], []
    for i in range(max(map(len, rows))):
        base = name = (head[i].strip() if i < len(head) else "") or f"column {i + 1}"
        n = 2
        while name in names:
            name, n = f"{base} {n}", n + 1
        names.append(name)
    return [dict(zip(names, r + [""] * (len(names) - len(r)))) for r in rows[1:]]


def csv_to_json(src: str | Path) -> list[Path]:
    rows = read_csv(src)
    out = sibling(src, ext=".json")
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return [out]


def csv_to_yaml(src: str | Path) -> list[Path]:
    def q(s: str) -> str:  # a JSON string is also a YAML string, except for a few invisible characters
        return re.sub("[\x7f-\x9f\u2028\u2029\ufeff]", lambda m: f"\\u{ord(m[0]):04x}", json.dumps(s, ensure_ascii=False))
    rows = read_csv(src)
    out = sibling(src, ext=".yaml")
    lines = [f"{'  ' if i else '- '}{q(k)}: {q(v)}" for r in rows for i, (k, v) in enumerate(r.items())]
    out.write_text("\n".join(lines or ["[]"]) + "\n", encoding="utf-8")
    return [out]


# ---------------------------------------------------------------- dispatch
def targets_for(cat: str, src_ext: str) -> list[str]:
    src_ext = src_ext.lower().lstrip(".")
    same = {"jpeg": "JPG", "jpg": "JPG", "tif": "TIFF", "tiff": "TIFF", "heif": "HEIC"}
    cur = same.get(src_ext, src_ext.upper())
    if cat == "image":
        t = [x for x in IMAGE_TARGETS if x != cur]
        if not HEIF_OK:
            t = [x for x in t if x != "HEIC"]
        return t
    if src_ext == "csv":
        return TEXT_TARGETS + CSV_TARGETS
    return {"pdf": PDF_TARGETS, "docx": DOCX_TARGETS, "text": TEXT_TARGETS}.get(cat, [])


def convert(src: str | Path, cat: str, target: str) -> list[Path]:
    target = target.upper()
    if cat == "image":
        return image_to(src, target)
    if cat == "pdf":
        if target in ("JPG", "PNG"):
            return pdf_to_images(src, target)
        if target == "TXT":
            return pdf_to_txt(src)
        if target == "DOCX":
            return pdf_to_docx(src)
    if cat == "docx":
        return docx_to_pdf(src) if target == "PDF" else docx_to_txt(src)
    if cat == "text":
        if target in CSV_TARGETS:
            return csv_to_json(src) if target == "JSON" else csv_to_yaml(src)
        return text_to_pdf(src) if target == "PDF" else text_to_docx(src)
    raise ValueError(f"Can't convert {cat} to {target}")
