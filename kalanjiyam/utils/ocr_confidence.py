"""OCR confidence: scoring LLM output, and rolling scores up to a project.

Vision LLMs called through ``/v1/chat/completions`` report no confidence of
their own, but the server can return the log-probability of every token it
generated. A line's score here is the geometric mean probability of its
characters: how sure the model was of what it wrote, not a measured accuracy.

A missing score is always None, never 0 or 1.
"""

from __future__ import annotations

import html
import json
import math
import re

_TEXT_LITERAL_RE = re.compile(
    r'"(?:text|content|text_content)"\s*:\s*"((?:[^"\\]|\\.)*)"', re.DOTALL
)
_BBOX_TAG_RE = re.compile(
    r"<[a-zA-Z][^>]*\s(?:data-bbox|data-box|bbox)\s*=[^>]*>", re.IGNORECASE
)
_LINE_BREAK_RE = re.compile(r"\n|<br\s*/?>|</(?:tr|p|li|div|h[1-6])>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^<>]*>")
_JSON_ESCAPE_RE = re.compile(r"(?:\\u[0-9a-fA-F]{4})+|\\.", re.DOTALL)

#: Below this share of aligned characters the log-probabilities clearly do not
#: describe this text, so no score is better than a misleading one.
_MIN_ALIGNED = 0.8


def _align_logprobs(raw: str, tokens: list) -> list[float | None] | None:
    """Return one log-probability per character of `raw`, or None.

    Tokens may split a multi-byte character (common in Indic scripts), in which
    case the server reports U+FFFD. Those tokens are held back and their mean is
    given to the characters skipped before the next readable token.
    """
    scores: list[float | None] = [None] * len(raw)
    cursor = 0
    pending: list[float] = []

    def fill_gap(end: int) -> None:
        if pending:
            mean = sum(pending) / len(pending)
            for i in range(cursor, end):
                scores[i] = mean

    for entry in tokens:
        if not isinstance(entry, dict):
            continue
        token, logprob = entry.get("token"), entry.get("logprob")
        if not isinstance(token, str) or not isinstance(logprob, (int, float)):
            continue
        logprob = min(0.0, float(logprob))
        at = -1
        if token and "\ufffd" not in token:
            window = cursor + len(token) + 4 * len(pending) + 8
            at = raw.find(token, cursor, window)
        if at == -1:
            pending.append(logprob)
            continue
        fill_gap(at)
        pending = []
        cursor = at + len(token)
        scores[at:cursor] = [logprob] * len(token)

    aligned = sum(1 for s in scores if s is not None)
    if not raw or aligned < _MIN_ALIGNED * len(raw):
        return None
    return scores


def _decode_json_string(
    body: str, scores: list[float | None]
) -> tuple[str, list[float | None]] | None:
    """Unescape a JSON string body, keeping one score per decoded character."""
    chars: list[str] = []
    out: list[float | None] = []
    pos = 0
    try:
        for m in _JSON_ESCAPE_RE.finditer(body):
            chars.append(body[pos : m.start()])
            out.extend(scores[pos : m.start()])
            decoded = json.loads(f'"{m.group(0)}"')
            chars.append(decoded)
            out.extend([scores[m.start()]] * len(decoded))
            pos = m.end()
    except ValueError:
        return None
    chars.append(body[pos:])
    out.extend(scores[pos:])
    return "".join(chars), out


def _score_lines(text: str, scores: list[float | None]) -> list[dict]:
    """Split text into lines (or table rows) and score each one."""
    lines = []
    start = 0
    breaks = [(m.start(), m.end()) for m in _LINE_BREAK_RE.finditer(text)]
    for end, next_start in [*breaks, (len(text), len(text))]:
        segment, seg_scores = text[start:end], scores[start:end]
        start = next_start
        # Markup is highly predictable and would inflate the score
        visible = [True] * len(segment)
        for tag in _TAG_RE.finditer(segment):
            visible[tag.start() : tag.end()] = [False] * (tag.end() - tag.start())
        known = [
            s
            for char, s, keep in zip(segment, seg_scores, visible)
            if keep and s is not None and not char.isspace()
        ]
        line = " ".join(html.unescape(_TAG_RE.sub(" ", segment)).split())
        if not known or not any(c.isalnum() for c in line):
            continue
        confidence = round(math.exp(sum(known) / len(known)), 4)
        lines.append({"text": line, "confidence": confidence})
    return lines


def _weighted_mean(items: list[tuple[float, int]]) -> float | None:
    total = sum(weight for _, weight in items)
    if not total:
        return None
    return round(sum(score * weight for score, weight in items) / total, 4)


def _mean_of_lines(lines: list[dict]) -> float | None:
    return _weighted_mean([(ln["confidence"], len(ln["text"])) for ln in lines])


def score_chat_output(
    raw: str, blocks: list[dict] | None, logprobs: dict | None
) -> float | None:
    """Score `blocks` in place from token log-probabilities; return the page score.

    Each block gets a `confidence` and one `words` item per line, which the OCR
    contract allows for line-level engines.
    """
    tokens = logprobs.get("content") if isinstance(logprobs, dict) else None
    if not raw or not isinstance(tokens, list) or not tokens:
        return None
    scores = _align_logprobs(raw, tokens)
    if scores is None:
        return None
    if not blocks:
        return _mean_of_lines(_score_lines(raw, scores))

    tags = list(_BBOX_TAG_RE.finditer(raw))
    literals = [] if tags else list(_TEXT_LITERAL_RE.finditer(raw))
    next_literal = 0
    page: list[tuple[float, int]] = []

    for block in blocks:
        source = None
        if tags:
            # Parsers number blocks by element, including any they skipped
            index = int(str(block["id"])[1:]) - 1
            if index < len(tags):
                start = tags[index].end()
                end = tags[index + 1].start() if index + 1 < len(tags) else len(raw)
                source = raw[start:end], scores[start:end]
        elif block.get("content"):
            for i in range(next_literal, len(literals)):
                m = literals[i]
                decoded = _decode_json_string(m.group(1), scores[m.start(1) : m.end(1)])
                if decoded and decoded[0].strip() == block["content"]:
                    source = decoded
                    next_literal = i + 1
                    break
        if source is None or block.get("type") == "figure":
            continue
        lines = _score_lines(*source)
        confidence = _mean_of_lines(lines)
        if confidence is None:
            continue
        block["confidence"] = confidence
        block["words"] = lines
        page.append((confidence, sum(len(ln["text"]) for ln in lines)))

    return _weighted_mean(page)


def project_confidence(session, project_id: int) -> dict:
    """Latest OCR confidence of every page, and the project average.

    Returns ``average``, ``scored``, ``total`` and ``pages`` (page id ->
    score). Pages without a score are left out of the average, not counted as 0.
    """
    from kalanjiyam import database as db

    page_rows = (
        session.query(db.Page.id, db.Page.order, db.Page.slug)
        .filter(db.Page.project_id == project_id)
        .all()
    )
    empty = {"average": None, "scored": 0, "total": len(page_rows), "pages": {}}
    if not page_rows:
        return empty

    # OCR runs number pages by `Page.order`, or by the slug when it is numeric
    id_by_number = {int(slug): pid for pid, _, slug in page_rows if slug.isdecimal()}
    id_by_number.update({order: pid for pid, order, _ in page_rows})

    # Translation runs add rows too; only OCR runs record an OCR latency.
    runs = (
        session.query(
            db.BatchOcrPage.page_number,
            db.BatchOcrPage.confidence,
            db.BatchOcrPage.p05,
        )
        .join(db.BatchItem, db.BatchOcrPage.batch_item_id == db.BatchItem.id)
        .filter(
            db.BatchItem.project_id == project_id,
            db.BatchOcrPage.status == "COMPLETED",
            db.BatchOcrPage.ocr_latency_ms.isnot(None),
        )
        .order_by(db.BatchOcrPage.completed_at, db.BatchOcrPage.id)
    )
    latest: dict[int, float | None] = {}
    for number, confidence, p05 in runs:
        page_id = id_by_number.get(number)
        if page_id is None:
            continue
        # LLM runs used to store a placeholder 1.0, recognisable by its missing p05
        placeholder = confidence == 1.0 and p05 is None
        latest[page_id] = None if placeholder else confidence

    pages = {pid: score for pid, score in latest.items() if score is not None}
    if not pages:
        return empty
    return {
        "average": sum(pages.values()) / len(pages),
        "scored": len(pages),
        "total": len(page_rows),
        "pages": pages,
    }
