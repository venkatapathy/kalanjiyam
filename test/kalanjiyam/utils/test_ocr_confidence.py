import json
import math
from datetime import datetime

import pytest

import kalanjiyam.queries as q
from kalanjiyam import database as db
from kalanjiyam.utils.ocr_client import _parse_chandra_html, _parse_vlm_json_blocks
from kalanjiyam.utils.ocr_confidence import project_confidence, score_chat_output


def _logprobs(*tokens):
    return {"content": [{"token": t, "logprob": math.log(p)} for t, p in tokens]}


def _json_blocks(raw):
    return _parse_vlm_json_blocks(raw, 1000, 1000, is_ymin_first=False)[0]


def test_scores_each_line_box_and_page():
    raw = '[{"type":"paragraph","bbox":[0,0,9,9],"text":"aaaa\\nbbbb"},{"type":"figure","bbox":[0,9,9,20],"text":""}]'
    head, tail = raw.split("aaaa\\nbbbb")
    blocks = _json_blocks(raw)
    page = score_chat_output(
        raw, blocks, _logprobs((head, 1), ("aaaa", 0.9), ("\\n", 1), ("bbbb", 0.5), (tail, 1))
    )
    assert blocks[0]["words"] == [
        {"text": "aaaa", "confidence": 0.9},
        {"text": "bbbb", "confidence": 0.5},
    ]
    assert blocks[0]["confidence"] == page == 0.7
    assert blocks[1]["confidence"] is None


def test_json_escapes_and_skipped_items_do_not_shift_scores():
    items = [
        {"type": "paragraph", "bbox": [5, 5, 5, 5], "text": "dropped"},
        {"type": "paragraph", "bbox": [0, 0, 9, 9], "text": 'say "hi" \u0930\u093e'},
    ]
    raw = json.dumps(items)
    cut = raw.index("say")
    blocks = _json_blocks(raw)
    score_chat_output(raw, blocks, _logprobs((raw[:cut], 1), (raw[cut:], 0.6)))
    assert blocks[0]["words"] == [{"text": 'say "hi" \u0930\u093e', "confidence": 0.6}]


def test_split_characters_use_the_unreadable_tokens_scores():
    raw = '[{"type":"paragraph","bbox":[0,0,9,9],"text":"\u0930\u093e"}]'
    head, tail = raw.split("\u0930\u093e")
    blocks = _json_blocks(raw)
    score_chat_output(
        raw, blocks, _logprobs((head, 1), ("\ufffd", 0.4), ("\ufffd", 0.4), (tail, 1))
    )
    assert blocks[0]["confidence"] == 0.4


def test_html_layout_ignores_markup():
    raw = (
        '<div data-bbox="0 0 9 9"><p>one<br>two</p></div>'
        '<div data-bbox="0 9 9 20" data-label="Table"><table><tr><td>x</td><td>y</td></tr></table></div>'
    )
    blocks = _parse_chandra_html(raw, 1000, 1000)[0]
    tokens, pos = [], 0
    for word, p in (("one", 0.9), ("two", 0.5), ("x</td><td>y", 0.3)):
        at = raw.index(word, pos)
        tokens += [(raw[pos:at], 1), (word, p)]
        pos = at + len(word)
    score_chat_output(raw, blocks, _logprobs(*tokens, (raw[pos:], 1)))
    assert [w["confidence"] for w in blocks[0]["words"]] == [0.9, 0.5]
    assert blocks[1]["words"] == [{"text": "x y", "confidence": 0.3}]


@pytest.mark.parametrize("logprobs", [None, {}, {"content": []}, _logprobs(("unrelated", 0.9))])
def test_no_score_without_usable_logprobs(logprobs):
    raw = '[{"type":"paragraph","bbox":[0,0,9,9],"text":"hello"}]'
    blocks = _json_blocks(raw)
    assert score_chat_output(raw, blocks, logprobs) is None
    assert blocks[0]["confidence"] is None
    assert "words" not in blocks[0]


def test_plain_text_reply_gets_a_page_score():
    assert score_chat_output("hello", None, _logprobs(("hello", 0.8))) == 0.8


def _add_run(session, project, day, latency=10.0, **fields):
    job = db.BatchJob(target_uri="test://confidence")
    session.add(job)
    session.flush()
    item = db.BatchItem(job_id=job.id, file_path="x.pdf", project_id=project.id)
    session.add(item)
    session.flush()
    session.add(
        db.BatchOcrPage(
            batch_item_id=item.id,
            page_number=project.pages[0].order,
            status="COMPLETED",
            ocr_latency_ms=latency,
            completed_at=datetime(2026, 1, day),
            **fields,
        )
    )
    session.commit()
    return job


def test_project_confidence_uses_latest_ocr_run(client):
    session = q.get_session()
    project = q.project("test-project")
    page_id = project.pages[0].id
    total = len(project.pages)
    jobs = []
    try:
        assert project_confidence(session, project.id)["average"] is None
        assert "No scores yet" in client.get("/proofing/test-project/").text

        jobs += [_add_run(session, project, 2, confidence=0.876, p05=0.5)]
        jobs += [_add_run(session, project, 1, confidence=0.3, p05=0.2)]
        jobs += [_add_run(session, project, 3, latency=None)]  # a translation run
        result = project_confidence(session, project.id)
        assert result["pages"] == {page_id: 0.876}
        assert result["average"] == 0.876
        assert (result["scored"], result["total"]) == (1, total)
        assert 'ocr-score--high">87%' in client.get("/proofing/test-project/").text

        jobs += [_add_run(session, project, 4, confidence=1.0, p05=None)]  # old placeholder
        assert project_confidence(session, project.id)["scored"] == 0
    finally:
        session.rollback()
        for job in jobs:
            session.delete(session.merge(job))
        session.commit()
