"""Batch OCR must ride out HTTP 429s from the OCR gateway."""

from unittest.mock import MagicMock, patch

import pytest
from celery.exceptions import Retry

from kalanjiyam.tasks import ocr as ocr_tasks
from kalanjiyam.utils.ocr_client import OcrRateLimitError, run_ocr_remote

KWARGS = dict(app_env="testing", project_slug="p", page_slug="1", engine="chandra")
TASKS = [
    (ocr_tasks.run_ocr_for_page, "_run_ocr_for_page_inner"),
    (ocr_tasks.run_enhanced_ocr_for_page, "_run_enhanced_ocr_for_page_inner"),
]


@pytest.mark.parametrize("retry_after, expected", [("7", 7.0), (None, None)])
def test_client_raises_typed_error_on_429(flask_app, tmp_path, retry_after, expected):
    img = tmp_path / "page.jpg"
    img.write_bytes(b"fake")

    not_found = MagicMock(status_code=404, text="Not Found")
    limited = MagicMock(
        status_code=429,
        text="limited",
        headers={"Retry-After": retry_after} if retry_after else {},
    )
    limited.json.return_value = {
        "error": {"message": "rate limit exceeded: team_tpm_limit_exceeded"}
    }
    with flask_app.app_context():
        flask_app.config.update(OCR_SERVICE_URL="http://ocr", OCR_SERVICE_URL_2="")
        with patch("kalanjiyam.utils.ocr_client.httpx.Client") as client_cls:
            client = client_cls.return_value.__enter__.return_value
            client.post.side_effect = [not_found, limited]
            with pytest.raises(OcrRateLimitError, match="team_tpm") as err:
                run_ocr_remote(img, "chandra", "ml")
    assert err.value.retry_after == expected


@pytest.mark.parametrize("task, inner", TASKS)
def test_rate_limited_page_is_retried_until_it_succeeds(task, inner):
    limited = OcrRateLimitError("429")
    with patch.object(ocr_tasks, inner, side_effect=[limited, limited, 1]) as run:
        result = task.apply(kwargs=KWARGS)
    assert result.state == "SUCCESS"
    assert run.call_count == 3


@pytest.mark.parametrize("task, inner", TASKS)
def test_other_errors_are_not_retried(task, inner):
    with patch.object(ocr_tasks, inner, side_effect=RuntimeError("bad")) as run:
        result = task.apply(kwargs=KWARGS)
    assert result.state == "FAILURE"
    assert run.call_count == 1


@pytest.mark.parametrize(
    "retries, retry_after, low, high",
    [(0, None, 60, 90), (1, None, 120, 180), (30, None, 300, 450), (0, 5, 5, 35)],
)
def test_retry_delay(retries, retry_after, low, high):
    task = MagicMock()
    task.request.retries = retries
    task.retry.side_effect = Retry()
    with pytest.raises(Retry):
        ocr_tasks._retry_rate_limited(task, OcrRateLimitError("429", retry_after))
    assert low <= task.retry.call_args.kwargs["countdown"] <= high
