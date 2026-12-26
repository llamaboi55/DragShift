"""PDF to Word keeps tables and reads two columns one after the other."""
import pymupdf as fitz
from docx import Document

from dragshift import convert

ROWS = [["Item", "Qty", "Price"], ["Oak frame, 16 by 20 inches", "2", "$99.00"], ["Canvas", "", "$89.00"], ["Total", "", "$287.00"]]
LEFT = "The left column starts here and runs over a few lines so that it reads like a normal paragraph in a report. "
RIGHT = "The right column comes second. A reader finishes the left side before starting this one, all the way down. "


def body(path):
    d = Document(path)
    return d, [p.text for p in d.paragraphs if p.text.strip()]


def table(page, x=72, y=200, w=(220, 60, 100), h=24, rows=ROWS):
    for r, row in enumerate(rows):
        cx = x
        for c, t in enumerate(row):
            page.draw_rect(fitz.Rect(cx, y + r * h, cx + w[c], y + (r + 1) * h))
            page.insert_text((cx + 5, y + r * h + 16), t, fontsize=10)
            cx += w[c]


def test_table_stays_a_table(tmp_path):
    src = tmp_path / "invoice.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 80), "Invoice 1042", fontsize=22)
        page.insert_text((72, 170), "Thank you for your order. These are the pieces we made for you.", fontsize=11)
        table(page)
        page.insert_text((72, 340), "Please pay within 14 days.", fontsize=11)
        doc.save(src)
    out = convert.convert(src, "pdf", "DOCX")[0]
    d, text = body(out)
    assert len(d.tables) == 1
    assert [[c.text for c in r.cells] for r in d.tables[0].rows] == ROWS
    w = [c.width.pt for c in d.tables[0].rows[0].cells]
    assert [round(x / w[1], 1) for x in w] == [3.7, 1.0, 1.7]   # as wide as in the PDF: 220, 60, 100
    assert text == ["Invoice 1042", "Thank you for your order. These are the pieces we made for you.", "Please pay within 14 days."]
    tags = [e.tag.split("}")[1] for e in d.element.body if e.tag.split("}")[1] in ("p", "tbl")]
    assert tags.index("tbl") == 2 and tags[-1] == "p"   # between the two sentences


def test_two_columns_are_read_one_after_the_other(tmp_path):
    src = tmp_path / "report.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        for i in range(3):   # short lines higher up do not hide the columns
            page.insert_text((72, 25 + i * 25), f"Note {i}", fontsize=6)
        page.insert_text((72, 110), "A report with a title across both columns of the page", fontsize=18)
        for i in range(3):
            page.insert_textbox(fitz.Rect(72, 130 + i * 130, 290, 250 + i * 130), f"L{i} " + LEFT * 2, fontsize=11)
            page.insert_textbox(fitz.Rect(320, 135 + i * 130, 540, 255 + i * 130), f"R{i} " + RIGHT * 2, fontsize=11)
        page.insert_text((72, 760), "A footer that also runs across both columns, from one side of the page to the other", fontsize=11)
        doc.save(src)
    _, text = body(convert.convert(src, "pdf", "DOCX")[0])
    assert [t[:2] for t in text] == ["No", "No", "No", "A ", "L0", "L1", "L2", "R0", "R1", "R2", "A "]


def test_a_form_keeps_label_and_value_together(tmp_path):
    src = tmp_path / "form.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        for i, (a, b) in enumerate([("Name", "Ada"), ("City", "London"), ("Job", "Writer")]):
            page.insert_text((72, 100 + i * 40), a, fontsize=11)
            page.insert_text((340, 100 + i * 40), b, fontsize=11)
        doc.save(src)
    _, text = body(convert.convert(src, "pdf", "DOCX")[0])
    assert " ".join(text).split() == ["Name", "Ada", "City", "London", "Job", "Writer"]


def test_a_box_around_text_is_not_a_table(tmp_path):
    src = tmp_path / "box.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.draw_rect(fitz.Rect(60, 60, 500, 140))
        page.insert_text((72, 100), "Only a note with a line around it.", fontsize=11)
        doc.save(src)
    d, text = body(convert.convert(src, "pdf", "DOCX")[0])
    assert not d.tables and text == ["Only a note with a line around it."]
