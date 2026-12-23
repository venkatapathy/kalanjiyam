from kalanjiyam.utils import proofing_utils as pu


def test_iter_blocks():
    blobs = [
        "\n".join(
            [
                "Here",
                "  are",
                " ",
                "three  ",
                "blocks",
            ]
        ),
        "\n".join(["   over", "three", "", "", "pages!"]),
    ]
    assert list(pu.iter_blocks(blobs)) == [
        ["Here", "are"],
        ["three", "blocks", "over", "three"],
        ["pages!"],
    ]


def test_create_plain_text_block():
    lines = ["An", "exam-", "ple", "paragraph."]
    assert pu.create_plain_text_block(lines) == "An example paragraph."


def test_create_plain_text_block__verse():
    lines = ["An", "exam-", "ple", "verse. ॥"]
    assert pu.create_plain_text_block(lines) == "An\nexam-\nple\nverse. ॥"


def test_create_xml_block__paragraph():
    lines = ["An", "exam-", "ple", "paragraph."]
    assert pu.create_xml_block(lines) == "<p>An example paragraph.</p>"


def test_create_xml_block__verse():
    lines = ["An", "example", "verse ॥"]
    assert pu.create_xml_block(lines) == "\n".join(
        [
            "<lg>",
            "  <l>An</l>",
            "  <l>example</l>",
            "  <l>verse ॥</l>",
            "</lg>",
        ]
    )


def test_is_valid_bbox():
    assert not pu._is_valid_bbox(None)
    assert not pu._is_valid_bbox([])
    assert not pu._is_valid_bbox([0, 0, 0])
    assert not pu._is_valid_bbox([0, 0, 0, 0])
    assert not pu._is_valid_bbox([100, 200, 100, 300])  # width is 0
    assert not pu._is_valid_bbox([100, 200, 200, 200])  # height is 0
    assert not pu._is_valid_bbox(["a", "b", "c", "d"])
    assert pu._is_valid_bbox([50, 100, 500, 700])
    assert pu._is_valid_bbox([500, 700, 50, 100])  # inverted coordinates still have positive delta


def test_documents_to_pdf__zero_bbox(monkeypatch):
    from unittest.mock import MagicMock
    import fitz
    from kalanjiyam.utils.page_document import PageDocument, Block

    project = MagicMock()
    project.slug = "1901-09425v1"

    page = MagicMock()
    page.slug = "2"
    page.page_width = 800
    page.page_height = 1000

    rev = MagicMock()
    rev.content = "Sample page content"
    b1 = Block(id="b1", type="heading", bbox=[0, 0, 0, 0], content="Heading Title", reading_order=1)
    b2 = Block(id="b2", type="paragraph", bbox=[0, 0, 0, 0], content="Paragraph text here.", reading_order=2)
    doc_obj = PageDocument(
        page_width=800,
        page_height=1000,
        content_format="blocks",
        pipeline="test",
        layout_html=None,
        blocks=[b1, b2],
    )
    page.revisions = [rev]

    monkeypatch.setattr(
        "kalanjiyam.utils.document_storage.load_revision_document",
        lambda r: {"blocks": [b1.to_dict(), b2.to_dict()]},
    )
    monkeypatch.setattr(
        "kalanjiyam.utils.page_document.document_for_revision",
        lambda r, p: doc_obj,
    )

    pdf_bytes = pu.documents_to_pdf(project, [page])
    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 0

    # Ensure generated PDF is valid and readable
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    assert len(doc) == 1
    text = doc[0].get_text()
    assert "Heading Title" in text or "Paragraph text" in text
    doc.close()


def test_documents_to_pdf__full_project_mixed_bboxes(monkeypatch):
    from unittest.mock import MagicMock
    import fitz
    from kalanjiyam.utils.page_document import PageDocument, Block

    project = MagicMock()
    project.slug = "proj-multi"

    # Page 1: normal coordinates
    page1 = MagicMock()
    page1.slug = "1"
    page1.page_width = 600
    page1.page_height = 800
    rev1 = MagicMock()
    rev1.content = "Page 1 content"
    b1 = Block(id="b1", type="paragraph", bbox=[50, 50, 500, 200], content="Page 1 Text", reading_order=1)
    doc1 = PageDocument(
        page_width=600,
        page_height=800,
        content_format="blocks",
        pipeline="test",
        layout_html=None,
        blocks=[b1],
    )
    page1.revisions = [rev1]

    # Page 2: mixed coordinates (one valid, one [0, 0, 0, 0], one table with small bbox, one figure)
    page2 = MagicMock()
    page2.slug = "2"
    page2.page_width = 600
    page2.page_height = 800
    rev2 = MagicMock()
    rev2.content = "Page 2 content"
    b2_1 = Block(id="b2_1", type="paragraph", bbox=[50, 50, 500, 150], content="Page 2 Block 1", reading_order=1)
    b2_2 = Block(id="b2_2", type="paragraph", bbox=[0, 0, 0, 0], content="Page 2 Added Block", reading_order=2)
    b2_3 = Block(id="b2_3", type="table", bbox=[50, 200, 55, 205], content="Small Table", reading_order=3)
    b2_4 = Block(id="b2_4", type="figure", bbox=[0, 0, 0, 0], content="Figure Block", reading_order=4)
    doc2 = PageDocument(
        page_width=600,
        page_height=800,
        content_format="blocks",
        pipeline="test",
        layout_html=None,
        blocks=[b2_1, b2_2, b2_3, b2_4],
    )
    page2.revisions = [rev2]

    # Page 3: fallback to raw content (no structured doc)
    page3 = MagicMock()
    page3.slug = "3"
    page3.page_width = 600
    page3.page_height = 800
    rev3 = MagicMock()
    rev3.content = "Raw page 3 content"
    page3.revisions = [rev3]

    docs_map = {"1": doc1, "2": doc2}

    monkeypatch.setattr(
        "kalanjiyam.utils.document_storage.load_revision_document",
        lambda r: {"has_doc": True} if r in (rev1, rev2) else None,
    )
    monkeypatch.setattr(
        "kalanjiyam.utils.page_document.document_for_revision",
        lambda r, p: docs_map[p.slug],
    )

    pdf_bytes = pu.documents_to_pdf(project, [page1, page2, page3])
    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 0

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    assert len(doc) == 3
    doc.close()


def test_documents_to_pdf__empty_pages():
    import fitz
    from unittest.mock import MagicMock

    project = MagicMock()
    project.slug = "empty-proj"

    # Calling with empty list should return a valid PDF with 1 blank page rather than crashing
    pdf_bytes = pu.documents_to_pdf(project, [])
    assert isinstance(pdf_bytes, bytes)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    assert len(doc) == 1
    doc.close()


def test_documents_to_pdf__heading_subheading_footnote_formatting(monkeypatch):
    from unittest.mock import MagicMock
    import fitz
    from kalanjiyam.utils.page_document import Block, PageDocument

    project = MagicMock()
    project.slug = "formatted-pdf-export"

    page = MagicMock()
    page.slug = "1"
    page.page_width = 595
    page.page_height = 842

    rev = MagicMock()
    rev.content = "Heading Subheading Footnote"
    blocks = [
        Block(id="b1", type="heading", bbox=[40, 40, 550, 100], content="Main Heading", reading_order=1),
        Block(id="b2", type="subheading", bbox=[40, 110, 550, 160], content="Sub Heading", reading_order=2),
        Block(id="b3", type="paragraph", bbox=[40, 170, 550, 260], content="Body <strong>bold</strong> text.", reading_order=3),
        Block(id="b4", type="footnote", bbox=[40, 740, 550, 800], content="1. Footnote note.", reading_order=4),
    ]
    doc_obj = PageDocument(
        page_width=595,
        page_height=842,
        content_format="blocks",
        pipeline="pdf_native",
        layout_html=None,
        blocks=blocks,
    )
    page.revisions = [rev]

    monkeypatch.setattr(
        "kalanjiyam.utils.document_storage.load_revision_document",
        lambda r: {"blocks": [b.to_dict() for b in blocks]},
    )
    monkeypatch.setattr(
        "kalanjiyam.utils.page_document.document_for_revision",
        lambda r, p: doc_obj,
    )

    pdf_bytes = pu.documents_to_pdf(project, [page])
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    assert len(doc) == 1
    text = doc[0].get_text()
    assert "Main Heading" in text
    assert "Sub Heading" in text
    assert "Body bold text." in text
    assert "Footnote note." in text

    # Check rendered font sizes differentiate heading > body > footnote
    span_sizes = {}
    for blk in doc[0].get_text("dict")["blocks"]:
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            for span in line.get("spans", []):
                stext = (span.get("text") or "").strip()
                if "Main" in stext:
                    span_sizes["heading"] = span["size"]
                elif "Body" in stext:
                    span_sizes["body"] = span["size"]
                elif "Footnote" in stext:
                    span_sizes["footnote"] = span["size"]
    doc.close()
    assert span_sizes["heading"] > span_sizes["body"] > span_sizes["footnote"]


def test_documents_to_pdf__resolves_overlapping_bboxes_and_preserves_columns(monkeypatch):
    from unittest.mock import MagicMock
    import fitz
    from kalanjiyam.utils.page_document import Block, PageDocument

    project = MagicMock()
    project.slug = "overlap-pdf-test"

    page = MagicMock()
    page.slug = "1"
    page.page_width = 595
    page.page_height = 842

    rev = MagicMock()
    rev.content = "Overlap test"
    blocks = [
        Block(id="b1", type="paragraph", bbox=[40, 40, 550, 140], content="UpperBlockText", reading_order=1),
        Block(id="b2", type="paragraph", bbox=[40, 100, 270, 180], content="LeftColText", reading_order=2),
        Block(id="b3", type="paragraph", bbox=[300, 100, 550, 180], content="RightColText", reading_order=3),
        # Unpositioned block when another block is already near page bottom
        Block(id="b4", type="paragraph", bbox=[40, 740, 550, 810], content="BottomAnchorText", reading_order=4),
        Block(id="b5", type="paragraph", bbox=[0, 0, 0, 0], content="AddedUnpositionedText", reading_order=5),
    ]
    doc_obj = PageDocument(
        page_width=595,
        page_height=842,
        content_format="blocks",
        pipeline="test",
        layout_html=None,
        blocks=blocks,
    )
    page.revisions = [rev]

    monkeypatch.setattr(
        "kalanjiyam.utils.document_storage.load_revision_document",
        lambda r: {"blocks": [b.to_dict() for b in blocks]},
    )
    monkeypatch.setattr(
        "kalanjiyam.utils.page_document.document_for_revision",
        lambda r, p: doc_obj,
    )

    pdf_bytes = pu.documents_to_pdf(project, [page])
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    assert len(doc) == 1

    text_boxes = {}
    for blk in doc[0].get_text("dict")["blocks"]:
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            for span in line.get("spans", []):
                txt = (span.get("text") or "").strip()
                for key in ("UpperBlockText", "LeftColText", "RightColText", "BottomAnchorText", "AddedUnpositionedText"):
                    if key in txt:
                        text_boxes[key] = span["bbox"]
    doc.close()

    assert set(text_boxes.keys()) == {
        "UpperBlockText",
        "LeftColText",
        "RightColText",
        "BottomAnchorText",
        "AddedUnpositionedText",
    }
    # Left and Right columns pushed strictly below UpperBlockText
    assert text_boxes["LeftColText"][1] >= text_boxes["UpperBlockText"][3]
    assert text_boxes["RightColText"][1] >= text_boxes["UpperBlockText"][3]
    # Left and Right columns remain side-by-side (vertical overlap, horizontal separation)
    assert abs(text_boxes["LeftColText"][1] - text_boxes["RightColText"][1]) < 5.0
    assert text_boxes["RightColText"][0] > text_boxes["LeftColText"][2]
    # Unpositioned block placed below BottomAnchorText without overlapping it
    assert text_boxes["AddedUnpositionedText"][1] >= text_boxes["BottomAnchorText"][3]


def test_documents_to_pdf__preserves_bold_italic_underline_newlines_and_indic_bold(monkeypatch):
    import os
    from unittest.mock import MagicMock
    import fitz
    from kalanjiyam.utils.page_document import Block, PageDocument

    project = MagicMock()
    project.slug = "styled-pdf-test"

    page = MagicMock()
    page.slug = "1"
    page.page_width = 595
    page.page_height = 842

    rev = MagicMock()
    rev.content = "Styled content"
    blocks = [
        Block(
            id="b1",
            type="paragraph",
            bbox=[40, 40, 550, 120],
            content="Plain <b>BoldWord</b> <strong>StrongWord</strong> <i>ItalicWord</i> <u>UnderWord</u>",
            reading_order=1,
        ),
        Block(
            id="b2",
            type="paragraph",
            bbox=[40, 130, 550, 210],
            content='<span style="font-weight: bold;">SpanBold</span>\nSecondLine <Name>',
            reading_order=2,
        ),
        Block(
            id="b3",
            type="paragraph",
            bbox=[40, 220, 550, 300],
            content="सामान्य <b>हिन्दीबोल्ड</b>",
            reading_order=3,
        ),
    ]
    doc_obj = PageDocument(
        page_width=595,
        page_height=842,
        content_format="blocks",
        pipeline="test",
        layout_html=None,
        blocks=blocks,
    )
    page.revisions = [rev]

    monkeypatch.setattr(
        "kalanjiyam.utils.document_storage.load_revision_document",
        lambda r: {"blocks": [b.to_dict() for b in blocks]},
    )
    monkeypatch.setattr(
        "kalanjiyam.utils.page_document.document_for_revision",
        lambda r, p: doc_obj,
    )

    pdf_bytes = pu.documents_to_pdf(project, [page])
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    assert len(doc) == 1

    spans = []
    for blk in doc[0].get_text("dict")["blocks"]:
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            spans.extend(line.get("spans", []))

    drawings = doc[0].get_drawings()
    full_text = doc[0].get_text()
    doc.close()

    def _span_for(token):
        return next(s for s in spans if token in (s.get("text") or ""))

    # Bold and italic flags preserved on Latin text (bit 4 = 16 bold, bit 1 = 2 italic)
    assert _span_for("BoldWord")["flags"] & 16
    assert _span_for("StrongWord")["flags"] & 16
    assert _span_for("SpanBold")["flags"] & 16
    assert _span_for("ItalicWord")["flags"] & 2
    assert not (_span_for("Plain")["flags"] & 16)

    # Underline produced a vector line drawing
    assert len(drawings) >= 1

    # Newlines preserved and angle-bracket placeholders not stripped as HTML tags
    assert _span_for("SecondLine")["bbox"][1] >= _span_for("SpanBold")["bbox"][1] + 10
    assert "<Name>" in full_text

    # Indic bold uses Bold font when NotoSansDevanagari-Bold is installed
    if os.path.isfile("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"):
        deva_bold_spans = [
            s
            for s in spans
            if "devanagari" in (s.get("font") or "").lower()
            and (s["flags"] & 16)
        ]
        assert deva_bold_spans


def test_prepare_html_for_pdf_newlines_in_cells_lists_and_before_blocks():
    out_table, _ = pu._prepare_html_for_pdf("<table>\n  <tr>\n    <td>Line1\nLine2</td>\n  </tr>\n</table>")
    assert "<td>Line1<br>Line2</td>" in out_table
    assert "<table><br>" not in out_table
    assert "<tr><br>" not in out_table

    out_list, _ = pu._prepare_html_for_pdf("<ul>\n  <li>Item1\nItem2</li>\n</ul>")
    assert "<li>Item1<br>Item2</li>" in out_list
    assert "<ul><br>" not in out_list

    out_mixed, _ = pu._prepare_html_for_pdf("First line\n<p>Second</p>")
    assert out_mixed == "First line<p>Second</p>"


def test_documents_to_pdf__font_subsetting_keeps_multi_block_pdf_compact(monkeypatch):
    from unittest.mock import MagicMock
    from kalanjiyam.utils.page_document import Block, PageDocument

    project = MagicMock()
    project.slug = "compact-pdf-test"

    page = MagicMock()
    page.slug = "1"
    page.page_width = 595
    page.page_height = 842

    rev = MagicMock()
    rev.content = "Compact"
    blocks = [
        Block(
            id=f"b{i}",
            type="paragraph",
            bbox=[40, 20 + i * 24, 550, 42 + i * 24],
            content=f"Block {i} <b>Bold</b> हिन्दी <b>बोल्ड</b>",
            reading_order=i + 1,
        )
        for i in range(30)
    ]
    doc_obj = PageDocument(
        page_width=595,
        page_height=842,
        content_format="blocks",
        pipeline="test",
        layout_html=None,
        blocks=blocks,
    )
    page.revisions = [rev]

    monkeypatch.setattr(
        "kalanjiyam.utils.document_storage.load_revision_document",
        lambda r: {"blocks": [b.to_dict() for b in blocks]},
    )
    monkeypatch.setattr(
        "kalanjiyam.utils.page_document.document_for_revision",
        lambda r, p: doc_obj,
    )

    pdf_bytes = pu.documents_to_pdf(project, [page])
    # Without subsetting + garbage collection, 30 blocks embeds 90 full TTFs (>30 MB).
    assert len(pdf_bytes) < 512 * 1024


def test_documents_to_pdf__alignment_pipe_table_and_missing_noto_dir(monkeypatch):
    from unittest.mock import MagicMock
    import fitz
    from kalanjiyam.utils.page_document import Block, PageDocument

    project = MagicMock()
    project.slug = "align-table-fallback-test"

    page = MagicMock()
    page.slug = "1"
    page.page_width = 595
    page.page_height = 842

    rev = MagicMock()
    rev.content = "Align and table"
    blocks = [
        Block(
            id="b1",
            type="paragraph",
            bbox=[40, 40, 550, 80],
            content='<p align="left">LeftAligned</p>',
            reading_order=1,
        ),
        Block(
            id="b2",
            type="paragraph",
            bbox=[40, 90, 550, 130],
            content='<div style="text-align: center;">CenterAligned</div>',
            reading_order=2,
        ),
        Block(
            id="b3",
            type="paragraph",
            bbox=[40, 140, 550, 180],
            content='<p align="right">RightAligned</p>',
            reading_order=3,
        ),
        Block(
            id="b4",
            type="table",
            bbox=[40, 200, 550, 320],
            content="ColAlpha | ColBeta\nRowOneA | RowOneB",
            reading_order=4,
        ),
    ]
    doc_obj = PageDocument(
        page_width=595,
        page_height=842,
        content_format="blocks",
        pipeline="test",
        layout_html=None,
        blocks=blocks,
    )
    page.revisions = [rev]

    monkeypatch.setattr(
        "kalanjiyam.utils.document_storage.load_revision_document",
        lambda r: {"blocks": [b.to_dict() for b in blocks]},
    )
    monkeypatch.setattr(
        "kalanjiyam.utils.page_document.document_for_revision",
        lambda r, p: doc_obj,
    )

    # 1. With system Noto dir (or fallback): verify alignment and pipe-table cells
    pdf_bytes = pu.documents_to_pdf(project, [page])
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    spans = [
        s
        for blk in doc[0].get_text("dict")["blocks"]
        if blk.get("type") == 0
        for line in blk.get("lines", [])
        for s in line.get("spans", [])
    ]
    doc.close()

    def _x0(token):
        return next(s for s in spans if token in (s.get("text") or ""))["bbox"][0]

    assert _x0("LeftAligned") < _x0("CenterAligned") < _x0("RightAligned")
    # Pipe table rendered as separate columns (ColBeta to the right of ColAlpha) and rows (RowOneA below ColAlpha)
    col_a = next(s for s in spans if "ColAlpha" in (s.get("text") or ""))
    col_b = next(s for s in spans if "ColBeta" in (s.get("text") or ""))
    row_a = next(s for s in spans if "RowOneA" in (s.get("text") or ""))
    assert col_b["bbox"][0] > col_a["bbox"][2]
    assert row_a["bbox"][1] > col_a["bbox"][1]

    # 2. Missing _NOTO_FONT_DIR path (has_latin_face=False fallback) still renders valid PDF
    monkeypatch.setattr(pu, "_NOTO_FONT_DIR", "/nonexistent/noto-font-dir")
    fallback_pdf = pu.documents_to_pdf(project, [page])
    doc2 = fitz.open(stream=fallback_pdf, filetype="pdf")
    text2 = doc2[0].get_text()
    doc2.close()
    assert "LeftAligned" in text2
    assert "CenterAligned" in text2
    assert "ColAlpha" in text2


def test_insert_styled_text_logs_warning_and_falls_back(caplog):
    import logging
    import fitz

    class BrokenHtmlPage:
        def __init__(self):
            self.called_textbox = None

        def insert_htmlbox(self, *args, **kwargs):
            raise RuntimeError("boom htmlbox")

        def insert_textbox(self, rect, text, fontname="helv", fontsize=10, align=0):
            self.called_textbox = (rect, text, fontname, fontsize)

    mock_page = BrokenHtmlPage()
    with caplog.at_level(logging.WARNING):
        pu._insert_styled_text(
            mock_page,
            fitz.Rect(10, 10, 200, 100),
            "<b>Hello</b> world",
            lambda txt: "latin",
            10,
        )

    assert mock_page.called_textbox is not None
    assert mock_page.called_textbox[1] == "Hello world"
    assert mock_page.called_textbox[2] == "latin"
    assert any("insert_htmlbox failed" in r.message for r in caplog.records)

