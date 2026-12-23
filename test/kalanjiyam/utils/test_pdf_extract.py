import io
import tempfile
from pathlib import Path

import fitz
from PIL import Image

from kalanjiyam.utils.pdf_extract import (
    PdfExtractOptions,
    analyze_pdf_readability,
    extract_page_document_from_pdf_page,
    is_pdf_page_machine_readable,
)
from kalanjiyam.utils.storage import MemoryStorage, editor_image_key


def _make_image_only_pdf(path: str) -> None:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    im = Image.new("RGB", (200, 200), color="white")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    page.insert_image(fitz.Rect(50, 50, 545, 792), stream=buf.getvalue())
    doc.save(path)
    doc.close()


def _make_formatted_pdf(path: str) -> None:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)

    # Running header & page number
    page.insert_text(fitz.Point(50, 35), "Chapter Header", fontsize=9, fontname="helv")
    page.insert_text(fitz.Point(290, 815), "12", fontsize=9, fontname="helv")

    # Heading
    page.insert_text(fitz.Point(50, 100), "Main Section Title", fontsize=20, fontname="hebo")

    # Body paragraph with bold/italic & special HTML chars
    html_body = (
        "<p style='font-family: sans-serif; font-size: 11pt;'>"
        "Normal text with <b>bold</b> and <i>italic</i> and A &amp; B &lt; C."
        "</p>"
    )
    page.insert_htmlbox(fitz.Rect(50, 130, 545, 220), html_body)

    # Embedded figure
    im = Image.new("RGB", (120, 80), color="navy")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    page.insert_image(fitz.Rect(50, 250, 230, 370), stream=buf.getvalue())

    # Table grid with borders
    shape = page.new_shape()
    x0, y0, col_w, row_h = 50, 410, 120, 28
    for r in range(3):
        for c in range(2):
            rect = fitz.Rect(x0 + c * col_w, y0 + r * row_h, x0 + (c + 1) * col_w, y0 + (r + 1) * row_h)
            shape.draw_rect(rect)
    shape.finish(color=(0, 0, 0), width=1)
    shape.commit()

    cells = [["Name", "Value"], ["Alpha", "10"], ["Beta", "20"]]
    for r_idx, row in enumerate(cells):
        for c_idx, val in enumerate(row):
            page.insert_text(
                fitz.Point(x0 + c_idx * col_w + 8, y0 + r_idx * row_h + 18),
                val,
                fontsize=10,
                fontname="helv",
            )

    doc.save(path)
    doc.close()


def test_readability_detection_native_vs_scanned():
    with tempfile.TemporaryDirectory() as tmp:
        native_path = str(Path(tmp) / "native.pdf")
        scanned_path = str(Path(tmp) / "scanned.pdf")

        _make_formatted_pdf(native_path)
        _make_image_only_pdf(scanned_path)

        with fitz.open(native_path) as native_doc:
            assert is_pdf_page_machine_readable(native_doc[0]) is True
            info = analyze_pdf_readability(native_doc)
            assert info["is_machine_readable"] is True
            assert info["readable_pages"] == [1]

        with fitz.open(scanned_path) as scanned_doc:
            assert is_pdf_page_machine_readable(scanned_doc[0]) is False
            info = analyze_pdf_readability(scanned_doc)
            assert info["is_machine_readable"] is False
            assert info["readable_pages"] == []


def test_readability_rejects_garbled_text():
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "garbled.pdf")
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text(fitz.Point(50, 100), "\ufffd" * 30, fontsize=12)
        doc.save(path)
        doc.close()

        with fitz.open(path) as d:
            assert is_pdf_page_machine_readable(d[0]) is False


def test_readability_rejects_watermarked_full_page_scan():
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "watermarked_scan.pdf")
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        im = Image.new("RGB", (400, 600), color="white")
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        page.insert_image(fitz.Rect(20, 20, 575, 822), stream=buf.getvalue())
        page.insert_text(fitz.Point(50, 830), "Scanned by CamScanner", fontsize=9)
        doc.save(path)
        doc.close()

        with fitz.open(path) as d:
            assert is_pdf_page_machine_readable(d[0]) is False
            assert analyze_pdf_readability(d)["is_machine_readable"] is False


def test_readability_rejects_tiled_watermarked_scan():
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "tiled_scan.pdf")
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        im = Image.new("RGB", (400, 150), color="white")
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        strip_bytes = buf.getvalue()
        for y0 in (20, 215, 410, 605):
            page.insert_image(fitz.Rect(20, y0, 575, y0 + 190), stream=strip_bytes)
        page.insert_text(fitz.Point(50, 830), "Scanned by CamScanner", fontsize=9)
        doc.save(path)
        doc.close()

        with fitz.open(path) as d:
            assert is_pdf_page_machine_readable(d[0]) is False


def test_extract_formatted_pdf_page_blocks_tables_figures():
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = str(Path(tmp) / "formatted.pdf")
        _make_formatted_pdf(pdf_path)

        storage = MemoryStorage()
        with fitz.open(pdf_path) as doc:
            info = analyze_pdf_readability(doc)
            page = doc[0]
            pix = page.get_pixmap(dpi=200)
            page_img = pix.pil_image()

            page_doc = extract_page_document_from_pdf_page(
                page,
                page_width_px=pix.width,
                page_height_px=pix.height,
                body_font_size=info["body_font_size"],
                options=PdfExtractOptions(),
                page_image=page_img,
                project_slug="fmt-proj",
                storage=storage,
            )

        assert page_doc.content_format == "blocks"
        assert page_doc.pipeline == "pdf_native"
        assert page_doc.page_width == pix.width
        assert page_doc.page_height == pix.height

        types = {b.type for b in page_doc.blocks}
        assert "heading" in types
        assert "paragraph" in types
        assert "table" in types
        assert "figure" in types
        assert "page-number" in types

        # Verify inline bold/italic + escaped entities
        para_contents = " ".join(b.content for b in page_doc.blocks if b.type == "paragraph")
        assert "<strong>bold</strong>" in para_contents
        assert "<em>italic</em>" in para_contents
        assert "A &amp; B &lt; C" in para_contents

        # Verify table block contains HTML grid and cell text wasn't duplicated as paragraphs
        table_blocks = [b for b in page_doc.blocks if b.type == "table"]
        assert len(table_blocks) == 1
        assert "<table" in table_blocks[0].content
        assert "Alpha" in table_blocks[0].content
        assert "Alpha" not in para_contents

        # Verify cropped figure image was saved in storage
        fig_blocks = [b for b in page_doc.blocks if b.type == "figure"]
        assert len(fig_blocks) == 1
        assert "/static/uploads/fmt-proj/images/" in fig_blocks[0].content
        filename = fig_blocks[0].content.split("/images/")[1].split('"')[0]
        assert storage.exists(editor_image_key("fmt-proj", filename))

        # Verify provenance has no fake OCR confidence
        for b in page_doc.blocks:
            assert b.confidence is None
            assert b.source is not None
            assert b.source["engine"] == "pdf_extract"


def test_extract_respects_formatting_options():
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = str(Path(tmp) / "formatted.pdf")
        _make_formatted_pdf(pdf_path)

        storage = MemoryStorage()
        opts = PdfExtractOptions(
            preserve_formatting=False,
            extract_tables=False,
            extract_images=False,
            reflow_paragraphs=False,
            include_headers_footers=False,
        )
        with fitz.open(pdf_path) as doc:
            page = doc[0]
            pix = page.get_pixmap(dpi=200)
            page_doc = extract_page_document_from_pdf_page(
                page,
                page_width_px=pix.width,
                page_height_px=pix.height,
                options=opts,
                page_image=pix.pil_image(),
                project_slug="plain-proj",
                storage=storage,
            )

        types = {b.type for b in page_doc.blocks}
        assert "heading" not in types
        assert "table" not in types
        assert "figure" not in types
        assert "page-number" not in types
        assert "running-header" not in types

        all_content = "\n".join(b.content for b in page_doc.blocks)
        assert "<strong>" not in all_content
        assert "<em>" not in all_content
        assert "Main Section Title" in all_content


def test_two_column_reading_order():
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = str(Path(tmp) / "twocol.pdf")
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        # Spanning title at top
        page.insert_text(fitz.Point(180, 70), "Spanning Title", fontsize=18)
        # Left column
        page.insert_text(fitz.Point(50, 140), "Left column top", fontsize=11)
        page.insert_text(fitz.Point(50, 260), "Left column bottom", fontsize=11)
        # Right column
        page.insert_text(fitz.Point(330, 140), "Right column top", fontsize=11)
        page.insert_text(fitz.Point(330, 260), "Right column bottom", fontsize=11)
        doc.save(pdf_path)
        doc.close()

        with fitz.open(pdf_path) as d:
            page = d[0]
            pix = page.get_pixmap(dpi=200)
            page_doc = extract_page_document_from_pdf_page(
                page,
                page_width_px=pix.width,
                page_height_px=pix.height,
                options=PdfExtractOptions(include_headers_footers=False),
            )

        ordered_texts = [b.content for b in sorted(page_doc.blocks, key=lambda b: b.reading_order)]
        idx_title = next(i for i, t in enumerate(ordered_texts) if "Spanning Title" in t)
        idx_l1 = next(i for i, t in enumerate(ordered_texts) if "Left column top" in t)
        idx_l2 = next(i for i, t in enumerate(ordered_texts) if "Left column bottom" in t)
        idx_r1 = next(i for i, t in enumerate(ordered_texts) if "Right column top" in t)
        idx_r2 = next(i for i, t in enumerate(ordered_texts) if "Right column bottom" in t)
        assert idx_title < idx_l1 < idx_l2 < idx_r1 < idx_r2


def test_dehyphenation_with_nested_inline_tags():
    from kalanjiyam.utils.pdf_extract import _join_lines

    line1 = ("<strong><em>extra-</em></strong>", "extra-", (50.0, 100.0, 290.0, 115.0))
    line2 = ("<strong><em>ordinary</em></strong>", "ordinary", (50.0, 118.0, 140.0, 133.0))
    html_out = _join_lines([line1, line2], block_width=250.0, reflow_paragraphs=True)
    assert html_out == "<strong><em>extra</em></strong><strong><em>ordinary</em></strong>"


def test_tiny_stretched_raster_image_not_extracted_as_figure():
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = str(Path(tmp) / "tiny_fill.pdf")
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        # Stretched 2x2 pixel shading background behind a callout box
        tiny = Image.new("RGB", (2, 2), color="lightgray")
        buf = io.BytesIO()
        tiny.save(buf, format="PNG")
        page.insert_image(fitz.Rect(50, 100, 450, 200), stream=buf.getvalue(), keep_proportion=False)
        page.insert_text(fitz.Point(60, 140), "Callout box text inside shaded fill", fontsize=12)
        doc.save(pdf_path)
        doc.close()

        storage = MemoryStorage()
        with fitz.open(pdf_path) as d:
            p = d[0]
            pix = p.get_pixmap(dpi=200)
            page_doc = extract_page_document_from_pdf_page(
                p,
                page_width_px=pix.width,
                page_height_px=pix.height,
                options=PdfExtractOptions(),
                page_image=pix.pil_image(),
                project_slug="tiny-fill-proj",
                storage=storage,
            )

        assert all(b.type != "figure" for b in page_doc.blocks)
        assert any("Callout box text" in b.content for b in page_doc.blocks)
