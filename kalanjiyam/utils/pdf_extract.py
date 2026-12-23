"""Machine-readable PDF detection and formatting-preserving extraction.

Extracts structured blocks (headings, paragraphs, verses, tables, figures,
footnotes, headers/page numbers) with pixel-aligned bounding boxes and inline
formatting directly from native digital PDFs using PyMuPDF (``fitz``), avoiding
OCR token/credit usage while still allowing page images to be generated for
visual proofing or optional OCR.
"""

from __future__ import annotations

import html
import io
import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import fitz
from PIL import Image

from kalanjiyam.utils.page_document import Block, PageDocument
from kalanjiyam.utils.text_utils import normalize_unicode_text

LOG = logging.getLogger(__name__)

PDF_EXTRACTED_VERSION_KEY = "pdf:extracted"

_CAPTION_RE = re.compile(
    r"^(fig|figure|table|plate|illustration|diagram|chart|map|चित्र|आकृति|रेखाचित्र|படம்|அட்டவணை)\b",
    re.IGNORECASE,
)
_PAGE_NUMBER_RE = re.compile(
    r"^[\s\-–—\[\(\.]*(?:\d{1,5}|[ivxlcdm]{1,7}|page\s+\d{1,5})[\s\-–—\]\)\.]*$",
    re.IGNORECASE,
)


@dataclass
class PdfExtractOptions:
    """Formatting and extraction controls for machine-readable PDFs."""

    preserve_formatting: bool = True
    extract_tables: bool = True
    extract_images: bool = True
    reflow_paragraphs: bool = True
    include_headers_footers: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> PdfExtractOptions:
        if not data or not isinstance(data, dict):
            return cls()
        return cls(
            preserve_formatting=bool(data.get("preserve_formatting", True)),
            extract_tables=bool(data.get("extract_tables", True)),
            extract_images=bool(data.get("extract_images", True)),
            reflow_paragraphs=bool(data.get("reflow_paragraphs", True)),
            include_headers_footers=bool(data.get("include_headers_footers", True)),
        )


def _is_garbled_char(ch: str) -> bool:
    code = ord(ch)
    if ch == "\ufffd":
        return True
    if 0xE000 <= code <= 0xF8FF or 0xF0000 <= code <= 0x10FFFD:
        return True
    if code < 32 and ch not in ("\n", "\r", "\t"):
        return True
    if 0x7F <= code <= 0x9F:
        return True
    return False


def _has_full_page_raster_image(page: fitz.Page, coverage_threshold: float = 0.65) -> bool:
    """Return True if a non-tiny raster image covers most of the page area."""
    try:
        rect = page.rect
        page_area = float(rect.width * rect.height)
        if page_area <= 0:
            return False
        infos = page.get_image_info(xrefs=False)
    except Exception:
        return False

    covered_area = 0.0
    for info in infos:
        w_px = info.get("width")
        h_px = info.get("height")
        if w_px is not None and h_px is not None and (w_px <= 10 or h_px <= 10):
            continue
        bbox = info.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        clipped = fitz.Rect(bbox) & rect
        if not clipped.is_empty:
            covered_area += clipped.width * clipped.height
            if covered_area / page_area >= coverage_threshold:
                return True
    return False


def is_pdf_page_machine_readable(page: fitz.Page, min_chars: int = 5) -> bool:
    """Return True if a PDF page contains clean, extractable embedded text."""
    try:
        raw = page.get_text("text") or ""
    except Exception:
        return False

    non_ws = [ch for ch in raw if not ch.isspace()]
    if len(non_ws) < min_chars:
        return False

    garbled = sum(1 for ch in non_ws if _is_garbled_char(ch))
    if garbled / len(non_ws) > 0.30:
        return False

    alnum_like = sum(
        1 for ch in non_ws if unicodedata.category(ch)[0] in ("L", "N")
    )
    if alnum_like < min(3, min_chars):
        return False

    # Avoid treating full-page scans that only carry a watermark or page number as native text
    if len(non_ws) < 40 and _has_full_page_raster_image(page):
        return False

    return True


def estimate_body_font_size(doc: fitz.Document, max_sample_pages: int = 40) -> float:
    """Estimate the dominant body font size (in pt) across a PDF document."""
    page_count = doc.page_count
    if page_count <= 0:
        return 11.0

    if page_count <= max_sample_pages:
        indices = list(range(page_count))
    else:
        step = page_count / max_sample_pages
        indices = sorted({min(page_count - 1, int(i * step)) for i in range(max_sample_pages)})

    size_weights: dict[float, int] = {}
    for idx in indices:
        try:
            text_dict = doc[idx].get_text("dict")
        except Exception:
            continue
        for blk in text_dict.get("blocks", []):
            if blk.get("type") != 0:
                continue
            for line in blk.get("lines", []):
                for span in line.get("spans", []):
                    txt = (span.get("text") or "").strip()
                    if not txt:
                        continue
                    size = round(float(span.get("size") or 0), 1)
                    if 6.0 <= size <= 36.0:
                        size_weights[size] = size_weights.get(size, 0) + len(txt)

    if not size_weights:
        return 11.0
    return max(size_weights.items(), key=lambda item: item[1])[0]


def analyze_pdf_readability(doc: fitz.Document) -> dict[str, Any]:
    """Inspect a PDF document for machine-readability and dominant body font size."""
    total_pages = doc.page_count
    readable_pages: list[int] = []
    for page in doc:
        if is_pdf_page_machine_readable(page):
            readable_pages.append(page.number + 1)

    body_font_size = estimate_body_font_size(doc) if readable_pages else 11.0
    return {
        "total_pages": total_pages,
        "readable_pages": readable_pages,
        "is_machine_readable": len(readable_pages) > 0,
        "body_font_size": body_font_size,
    }


def _pdf_rect_to_px(
    coords: tuple[float, float, float, float] | list[float],
    page_rect: fitz.Rect,
    pw: int,
    ph: int,
) -> list[int]:
    x0, y0, x1, y1 = float(coords[0]), float(coords[1]), float(coords[2]), float(coords[3])
    rw = float(page_rect.width) or 1.0
    rh = float(page_rect.height) or 1.0
    sx = pw / rw
    sy = ph / rh

    px1 = max(0, min(pw, int(round((x0 - page_rect.x0) * sx))))
    py1 = max(0, min(ph, int(round((y0 - page_rect.y0) * sy))))
    px2 = max(0, min(pw, int(round((x1 - page_rect.x0) * sx))))
    py2 = max(0, min(ph, int(round((y1 - page_rect.y0) * sy))))

    if px2 <= px1:
        px2 = min(pw, px1 + 1)
    if py2 <= py1:
        py2 = min(ph, py1 + 1)
    return [px1, py1, px2, py2]


def _overlap_fraction(inner: tuple[float, float, float, float], outer: tuple[float, float, float, float]) -> float:
    ix1 = max(inner[0], outer[0])
    iy1 = max(inner[1], outer[1])
    ix2 = min(inner[2], outer[2])
    iy2 = min(inner[3], outer[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    area = max(1e-6, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return inter / area


def _span_styles(span: dict[str, Any], line_max_size: float) -> tuple[bool, bool, bool]:
    flags = int(span.get("flags") or 0)
    font_name = (span.get("font") or "").lower()
    size = float(span.get("size") or 0)
    txt = (span.get("text") or "").strip()

    is_bold = bool(flags & fitz.TEXT_FONT_BOLD) or any(
        tok in font_name for tok in ("bold", "black", "heavy", "semibold", "demi")
    )
    is_italic = bool(flags & fitz.TEXT_FONT_ITALIC) or any(
        tok in font_name for tok in ("italic", "oblique", "slant")
    )
    is_super = bool(flags & fitz.TEXT_FONT_SUPERSCRIPT) and (
        size < line_max_size * 0.85 and len(txt) <= 8
    )
    return is_bold, is_italic, is_super


def _format_styled_run(text: str, is_bold: bool, is_italic: bool, is_super: bool) -> str:
    if not text:
        return ""
    if not text.strip():
        return text
    leading = text[: len(text) - len(text.lstrip())]
    trailing = text[len(text.rstrip()) :]
    core = html.escape(text.strip())
    if is_super:
        core = f"<sup>{core}</sup>"
    if is_italic:
        core = f"<em>{core}</em>"
    if is_bold:
        core = f"<strong>{core}</strong>"
    return f"{leading}{core}{trailing}"


def _collect_line_info(
    line: dict[str, Any],
    *,
    preserve_formatting: bool,
) -> tuple[str, list[tuple[str, tuple[bool, bool, bool]]]]:
    """Normalize spans once and return ``(plain_line, styled_runs)``."""
    spans = line.get("spans") or []
    if not spans:
        return "", []

    line_max_size = max((float(s.get("size") or 0) for s in spans), default=0.0)
    plain_parts: list[str] = []
    runs: list[tuple[str, tuple[bool, bool, bool]]] = []

    for span in spans:
        raw_text = normalize_unicode_text(span.get("text") or "")
        if not raw_text:
            continue
        plain_parts.append(raw_text)
        if not preserve_formatting:
            continue
        b, it, sup = _span_styles(span, line_max_size)
        runs.append((raw_text, (b, it, sup)))

    plain_line = "".join(plain_parts).strip()
    if not plain_line:
        return "", []
    return plain_line, runs


def _render_collected_line(
    plain_line: str,
    runs: list[tuple[str, tuple[bool, bool, bool]]],
    *,
    preserve_formatting: bool,
    suppress_bold: bool = False,
) -> str:
    """Format previously collected spans into HTML."""
    if not preserve_formatting:
        return html.escape(plain_line)

    merged: list[tuple[str, tuple[bool, bool, bool]]] = []
    for run_text, (b, it, sup) in runs:
        style_key = (False if suppress_bold else b, it, sup)
        if merged and merged[-1][1] == style_key:
            merged[-1] = (merged[-1][0] + run_text, style_key)
        else:
            merged.append((run_text, style_key))

    return "".join(
        _format_styled_run(run_text, style[0], style[1], style[2])
        for run_text, style in merged
    ).strip()


def _join_lines(
    line_records: list[tuple[str, str, tuple[float, float, float, float]]],
    block_width: float,
    *,
    reflow_paragraphs: bool,
) -> str:
    """Join lines into formatted HTML."""
    if not line_records:
        return ""
    if len(line_records) == 1:
        return line_records[0][0]

    if not reflow_paragraphs:
        return "<br>".join(rec[0] for rec in line_records)

    html_buf: list[str] = []
    prev_plain = ""
    for idx, (line_html, line_plain, lbox) in enumerate(line_records):
        if idx == 0:
            html_buf.append(line_html)
            prev_plain = line_plain
            continue

        prev_lbox = line_records[idx - 1][2]
        prev_w = max(1.0, prev_lbox[2] - prev_lbox[0])
        is_short_line = block_width > 20 and prev_w < block_width * 0.70

        if (
            prev_plain.endswith("-")
            and not prev_plain.endswith("--")
            and len(prev_plain) >= 2
            and prev_plain[-2].isalpha()
            and line_plain
            and line_plain[0].islower()
        ):
            # Dehyphenate word split across line wrap (including nested closing inline tags)
            prev_plain = prev_plain[:-1] + line_plain
            prev_html = html_buf[-1]
            cleaned_prev_html = re.sub(
                r"-((?:</(?:strong|em|sup)>)*)$",
                r"\1",
                prev_html,
            )
            html_buf[-1] = cleaned_prev_html + line_html
        elif is_short_line:
            html_buf.append("<br>" + line_html)
            prev_plain = line_plain
        else:
            html_buf.append(" " + line_html)
            prev_plain = line_plain

    return "".join(html_buf)


def _classify_text_block(
    plain_text: str,
    dom_size: float,
    body_size: float,
    bold_ratio: float,
    line_count: int,
    norm_bbox: tuple[float, float, float, float],
    *,
    preserve_formatting: bool,
) -> str:
    stripped = plain_text.strip()
    if not stripped:
        return "paragraph"

    _, ny0, _, ny1 = norm_bbox

    if len(stripped) <= 16 and (ny1 < 0.12 or ny0 > 0.88) and _PAGE_NUMBER_RE.match(stripped):
        return "page-number"

    if line_count <= 2 and len(stripped) <= 90 and (ny1 < 0.08 or ny0 > 0.92) and dom_size <= body_size * 1.05:
        return "running-header"

    if not preserve_formatting:
        return "verse" if stripped.endswith("॥") else "paragraph"

    if _CAPTION_RE.match(stripped) and len(stripped) <= 260:
        return "caption"

    if dom_size <= body_size * 0.86 and ny0 > 0.62:
        return "footnote"

    if dom_size >= max(body_size * 1.32, body_size + 3.5):
        return "heading"
    if dom_size >= body_size * 1.15 and bold_ratio >= 0.75 and len(stripped) <= 180:
        return "heading"

    if dom_size >= max(body_size * 1.10, body_size + 1.4) and len(stripped) <= 220:
        return "subheading"
    if bold_ratio >= 0.85 and line_count <= 2 and len(stripped) <= 100 and not stripped.endswith("."):
        return "subheading"

    if stripped.endswith("॥"):
        return "verse"

    return "paragraph"


def _table_to_html(rows: list[list[Any]]) -> str:
    cleaned_rows: list[list[str]] = []
    for row in rows:
        cells = [
            normalize_unicode_text(str(cell or "")).strip()
            for cell in row
        ]
        if any(cells):
            cleaned_rows.append(cells)

    if not cleaned_rows:
        return ""

    col_count = max(len(r) for r in cleaned_rows)
    if col_count == 0:
        return ""

    has_header = len(cleaned_rows) > 1
    parts = ['<table class="ocr-detected-table">']
    for r_idx, row in enumerate(cleaned_rows):
        tag = "th" if (has_header and r_idx == 0) else "td"
        parts.append("<tr>")
        for c_idx in range(col_count):
            val = row[c_idx] if c_idx < len(row) else ""
            cell_html = html.escape(val).replace("\n", "<br>")
            parts.append(f"<{tag}>{cell_html}</{tag}>")
        parts.append("</tr>")
    parts.append("</table>")
    return "".join(parts)


def _extract_tables_from_page(
    page: fitz.Page,
    page_rect: fitz.Rect,
    pw: int,
    ph: int,
    now_iso: str,
) -> tuple[list[Block], list[tuple[float, float, float, float]]]:
    table_blocks: list[Block] = []
    table_regions: list[tuple[float, float, float, float]] = []
    try:
        found = page.find_tables()
        tables = getattr(found, "tables", None) or []
    except Exception as exc:
        LOG.debug("find_tables failed on page %s: %s", page.number + 1, exc)
        return table_blocks, table_regions

    for tbl in tables:
        try:
            rows = tbl.extract()
        except Exception:
            continue
        if not rows or len(rows) < 2 and (not rows[0] or len(rows[0]) < 2):
            continue
        table_html = _table_to_html(rows)
        if not table_html:
            continue
        tbbox = tuple(float(v) for v in tbl.bbox)
        px_bbox = _pdf_rect_to_px(tbbox, page_rect, pw, ph)
        table_regions.append(tbbox)
        table_blocks.append(
            Block(
                id=f"b{uuid.uuid4().hex[:8]}",
                type="table",
                bbox=px_bbox,
                content=table_html,
                reading_order=0,
                manually_edited=False,
                source={
                    "engine": "pdf_extract",
                    "model": "pymupdf",
                    "extracted_at": now_iso,
                },
            )
        )
    return table_blocks, table_regions


def _extract_figures_from_page(
    page: fitz.Page,
    page_rect: fitz.Rect,
    pw: int,
    ph: int,
    page_image: Image.Image | None,
    text_bboxes: list[tuple[float, float, float, float]],
    *,
    project_slug: str | None,
    storage: Any | None,
    org_slug: str,
    page_num: int,
    now_iso: str,
) -> list[Block]:
    if page_image is None or not project_slug or storage is None:
        return []

    try:
        img_infos = page.get_image_info(xrefs=True)
    except Exception:
        return []

    page_area = max(1.0, float(page_rect.width) * float(page_rect.height))
    candidate_rects: list[tuple[float, float, float, float]] = []

    for info in img_infos:
        src_w = info.get("width")
        src_h = info.get("height")
        if (src_w is not None and int(src_w) <= 10) or (
            src_h is not None and int(src_h) <= 10
        ):
            continue
        bbox = info.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
        # Clip to visible page
        x0 = max(float(page_rect.x0), x0)
        y0 = max(float(page_rect.y0), y0)
        x1 = min(float(page_rect.x1), x1)
        y1 = min(float(page_rect.y1), y1)
        w = x1 - x0
        h = y1 - y0
        if w <= 18.0 or h <= 18.0:
            continue

        rect_tuple = (x0, y0, x1, y1)
        area = w * h
        # Skip full-page background/watermark images that sit behind text
        if area >= page_area * 0.85 and any(
            _overlap_fraction(tb, rect_tuple) > 0.5 for tb in text_bboxes
        ):
            continue

        # Deduplicate overlapping image masks/layers at nearly the same bbox
        if any(_overlap_fraction(rect_tuple, prev) > 0.85 and _overlap_fraction(prev, rect_tuple) > 0.85 for prev in candidate_rects):
            continue
        candidate_rects.append(rect_tuple)

    if not candidate_rects:
        return []

    from kalanjiyam.utils.storage import editor_image_key

    figure_blocks: list[Block] = []
    for idx, rect_tuple in enumerate(candidate_rects, start=1):
        px_bbox = _pdf_rect_to_px(rect_tuple, page_rect, pw, ph)
        px1, py1, px2, py2 = px_bbox
        if px2 - px1 < 12 or py2 - py1 < 12:
            continue

        cropped = page_image.crop((px1, py1, px2, py2))
        block_id = f"b{uuid.uuid4().hex[:8]}"
        filename = f"extracted_p{page_num}_fig{idx}_{block_id}.png"

        buf = io.BytesIO()
        cropped.save(buf, format="PNG")
        buf.seek(0)
        key = editor_image_key(project_slug, filename, org_slug=org_slug)
        storage.save(key, buf)

        src_url = f"/static/uploads/{project_slug}/images/{filename}"
        figure_blocks.append(
            Block(
                id=block_id,
                type="figure",
                bbox=px_bbox,
                content=f'<img class="max-w-full h-auto rounded-lg" src="{src_url}">',
                reading_order=0,
                manually_edited=False,
                source={
                    "engine": "pdf_extract",
                    "model": "pymupdf",
                    "extracted_at": now_iso,
                },
            )
        )
    return figure_blocks


def _sort_blocks_xy_cut(blocks: list[Block]) -> list[Block]:
    """Order blocks in column-aware reading order using recursive XY-cut."""
    if len(blocks) <= 1:
        return list(blocks)

    def _find_vertical_split(group: list[Block]) -> tuple[list[Block], list[Block]] | None:
        if len(group) < 2:
            return None
        x_sorted = sorted(group, key=lambda b: (b.bbox[0], b.bbox[1]))
        max_x2 = x_sorted[0].bbox[2]
        for idx in range(1, len(x_sorted)):
            if x_sorted[idx].bbox[0] >= max_x2 - 2:
                left_part = x_sorted[:idx]
                right_part = x_sorted[idx:]
                # Only treat as columns if left and right actually overlap vertically
                l_y1 = min(b.bbox[1] for b in left_part)
                l_y2 = max(b.bbox[3] for b in left_part)
                r_y1 = min(b.bbox[1] for b in right_part)
                r_y2 = max(b.bbox[3] for b in right_part)
                if min(l_y2, r_y2) > max(l_y1, r_y1):
                    return left_part, right_part
            max_x2 = max(max_x2, x_sorted[idx].bbox[2])
        return None

    def _find_horizontal_splits(group: list[Block]) -> list[tuple[list[Block], list[Block]]]:
        if len(group) < 2:
            return []
        y_sorted = sorted(group, key=lambda b: (b.bbox[1], b.bbox[0]))
        max_y2 = y_sorted[0].bbox[3]
        splits: list[tuple[list[Block], list[Block]]] = []
        for idx in range(1, len(y_sorted)):
            if y_sorted[idx].bbox[1] >= max_y2 - 2:
                splits.append((y_sorted[:idx], y_sorted[idx:]))
            max_y2 = max(max_y2, y_sorted[idx].bbox[3])
        return splits

    def _cut(group: list[Block]) -> list[Block]:
        if len(group) <= 1:
            return group

        h_splits = _find_horizontal_splits(group)

        # 1. Peel off spanning/single-column headers above a multi-column region
        for top_part, bot_part in h_splits:
            if _find_vertical_split(top_part) is None and _find_vertical_split(bot_part) is not None:
                return _cut(top_part) + _cut(bot_part)

        # 2. Split multi-column region vertically before splitting rows horizontally
        v_split = _find_vertical_split(group)
        if v_split is not None:
            left_part, right_part = v_split
            return _cut(left_part) + _cut(right_part)

        # 3. Otherwise split horizontally top-to-bottom
        if h_splits:
            top_part, bot_part = h_splits[0]
            return _cut(top_part) + _cut(bot_part)

        # 4. Indivisible cluster: sort top-to-bottom, left-to-right
        return sorted(group, key=lambda b: (b.bbox[1], b.bbox[0]))

    ordered = _cut(blocks)
    for order, blk in enumerate(ordered, start=1):
        blk.reading_order = order
    return ordered


def extract_page_document_from_pdf_page(
    page: fitz.Page,
    *,
    page_width_px: int,
    page_height_px: int,
    body_font_size: float = 11.0,
    options: PdfExtractOptions | None = None,
    page_image: Image.Image | None = None,
    project_slug: str | None = None,
    storage: Any | None = None,
    org_slug: str = "open-tenant",
) -> PageDocument:
    """Extract a structured, formatting-preserving PageDocument from a PDF page."""
    opts = options or PdfExtractOptions()
    page_rect = page.rect
    pw = max(1, int(page_width_px or round(page_rect.width)))
    ph = max(1, int(page_height_px or round(page_rect.height)))
    now_iso = datetime.now(UTC).isoformat(timespec="seconds")

    blocks: list[Block] = []
    table_regions: list[tuple[float, float, float, float]] = []

    if opts.extract_tables:
        t_blocks, table_regions = _extract_tables_from_page(
            page, page_rect, pw, ph, now_iso
        )
        blocks.extend(t_blocks)

    text_flags = (
        fitz.TEXT_PRESERVE_WHITESPACE
        | fitz.TEXT_MEDIABOX_CLIP
        | fitz.TEXT_CID_FOR_UNKNOWN_UNICODE
    )
    text_dict = page.get_text("dict", flags=text_flags)
    raw_text_blocks = [
        b for b in text_dict.get("blocks", []) if b.get("type") == 0
    ]
    text_bboxes = [tuple(float(v) for v in b["bbox"]) for b in raw_text_blocks if b.get("bbox")]

    if opts.extract_images:
        fig_blocks = _extract_figures_from_page(
            page,
            page_rect,
            pw,
            ph,
            page_image,
            text_bboxes,
            project_slug=project_slug,
            storage=storage,
            org_slug=org_slug,
            page_num=page.number + 1,
            now_iso=now_iso,
        )
        blocks.extend(fig_blocks)

    rw = float(page_rect.width) or 1.0
    rh = float(page_rect.height) or 1.0

    for blk in raw_text_blocks:
        bbox = blk.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        tbbox = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))

        # Avoid duplicating text already captured inside an extracted table
        if table_regions and any(_overlap_fraction(tbbox, treg) >= 0.50 for treg in table_regions):
            continue

        lines = blk.get("lines") or []
        if not lines:
            continue

        # Single pass over lines/spans to collect font stats, plain text, and styled runs
        total_chars = 0
        bold_chars = 0
        size_weights: dict[float, int] = {}
        collected_lines: list[
            tuple[str, list[tuple[str, tuple[bool, bool, bool]]], tuple[float, float, float, float]]
        ] = []
        for line in lines:
            for span in line.get("spans") or []:
                txt = (span.get("text") or "").strip()
                if not txt:
                    continue
                nchars = len(txt)
                total_chars += nchars
                sz = round(float(span.get("size") or body_font_size), 1)
                size_weights[sz] = size_weights.get(sz, 0) + nchars
                is_b, _, _ = _span_styles(span, sz)
                if is_b:
                    bold_chars += nchars

            plain_line, runs = _collect_line_info(
                line, preserve_formatting=opts.preserve_formatting
            )
            if plain_line:
                lb = line.get("bbox") or tbbox
                collected_lines.append(
                    (plain_line, runs, (float(lb[0]), float(lb[1]), float(lb[2]), float(lb[3])))
                )

        if total_chars == 0 or not collected_lines:
            continue

        dom_size = max(size_weights.items(), key=lambda kv: kv[1])[0] if size_weights else body_font_size
        bold_ratio = bold_chars / max(1, total_chars)

        norm_bbox = (
            (tbbox[0] - page_rect.x0) / rw,
            (tbbox[1] - page_rect.y0) / rh,
            (tbbox[2] - page_rect.x0) / rw,
            (tbbox[3] - page_rect.y0) / rh,
        )

        prelim_plain = "\n".join(rec[0] for rec in collected_lines)
        block_type = _classify_text_block(
            prelim_plain,
            dom_size,
            body_font_size,
            bold_ratio,
            len(collected_lines),
            norm_bbox,
            preserve_formatting=opts.preserve_formatting,
        )

        if not opts.include_headers_footers and block_type in ("running-header", "page-number"):
            continue

        # Suppress redundant outer <strong> on headings where heading tag/CSS handles weight
        suppress_bold = block_type in ("heading", "subheading") and bold_ratio >= 0.90

        rendered_lines = [
            (
                _render_collected_line(
                    plain_line,
                    runs,
                    preserve_formatting=opts.preserve_formatting,
                    suppress_bold=suppress_bold,
                ),
                plain_line,
                lbox,
            )
            for plain_line, runs, lbox in collected_lines
        ]

        block_width = tbbox[2] - tbbox[0]
        content_html = _join_lines(
            rendered_lines,
            block_width,
            reflow_paragraphs=opts.reflow_paragraphs,
        )
        if not content_html.strip():
            continue

        px_bbox = _pdf_rect_to_px(tbbox, page_rect, pw, ph)
        blocks.append(
            Block(
                id=f"b{uuid.uuid4().hex[:8]}",
                type=block_type,
                bbox=px_bbox,
                content=content_html,
                reading_order=0,
                manually_edited=False,
                source={
                    "engine": "pdf_extract",
                    "model": "pymupdf",
                    "extracted_at": now_iso,
                },
            )
        )

    ordered_blocks = _sort_blocks_xy_cut(blocks)
    return PageDocument(
        page_width=pw,
        page_height=ph,
        content_format="blocks",
        pipeline="pdf_native",
        layout_html=None,
        blocks=ordered_blocks,
    )
