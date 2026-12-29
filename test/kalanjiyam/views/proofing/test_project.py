import json
import pytest
from unittest.mock import MagicMock, patch

import kalanjiyam.queries as q
from kalanjiyam.database import Project


def test_summary(client):
    resp = client.get("/proofing/test-project/")
    assert resp.status_code == 200


def test_summary__bad_project(client):
    resp = client.get("/proofing/unknown/")
    assert resp.status_code == 404


def test_activity(client):
    resp = client.get("/proofing/test-project/activity")
    assert resp.status_code == 200
    assert "activities in the past 12 months" in resp.text


def test_activity_with_date_filter(client):
    resp = client.get("/proofing/test-project/activity?date=2026-08-15")
    assert resp.status_code == 200
    assert "Filtered by date" in resp.text
    assert "2026-08-15" in resp.text


def test_activity__bad_project(client):
    resp = client.get("/proofing/unknown/activity")
    assert resp.status_code == 404


def test_summary_with_revisions(client):
    from kalanjiyam import database as db
    from kalanjiyam.utils.revisions import add_revision

    session = q.get_session()
    project = q.project("test-project")
    page = project.pages[0]
    pv = (
        session.query(db.PageVersion)
        .filter_by(page_id=page.id, version_key="role:p1")
        .first()
    )
    cur_ver = pv.version if pv else 0
    add_revision(
        page, "test edit summary", "Hello summary revision", "reviewed-1", cur_ver, None
    )
    resp = client.get("/proofing/test-project/")
    assert resp.status_code == 200
    assert "test edit summary" in resp.text


def test_activity_with_revisions(client):
    from kalanjiyam import database as db
    from kalanjiyam.utils.revisions import add_revision

    session = q.get_session()
    project = q.project("test-project")
    page = project.pages[0]
    pv = (
        session.query(db.PageVersion)
        .filter_by(page_id=page.id, version_key="role:p1")
        .first()
    )
    cur_ver = pv.version if pv else 0
    add_revision(
        page, "first edit", "First revision content", "reviewed-1", cur_ver, None
    )

    pv = (
        session.query(db.PageVersion)
        .filter_by(page_id=page.id, version_key="role:p1")
        .first()
    )
    cur_ver = pv.version if pv else 0
    add_revision(
        page, "second edit", "Second revision content", "reviewed-2", cur_ver, None
    )
    resp = client.get("/proofing/test-project/activity")
    assert resp.status_code == 200
    assert "second edit" in resp.text


# For "Talk:" tests, see test_talk.py.


def test_edit__unauth(client):
    resp = client.get("/proofing/test-project/edit")
    assert resp.status_code == 403


def test_edit__auth(rama_client):
    resp = rama_client.get("/proofing/test-project/edit")
    assert "Edit:" in resp.text


def test_edit__auth__post_succeeds(rama_client):
    resp = rama_client.post(
        "/proofing/test-project/edit",
        data={
            "display_title": "Test Project",
            "description": "some description",
            "page_numbers": "",
            "author": "some author",
            "editor": "",
            "publisher": "some publisher",
            "publication_year": "",
        },
    )
    assert resp.status_code == 302


def test_edit__condition_tags(rama_client):
    import json

    tags = [
        {"name": "Shmushing", "pages": "1-2"},
        {"name": "Torn", "pages": "3"},
    ]
    resp = rama_client.post(
        "/proofing/test-project/edit",
        data={
            "display_title": "Test Project",
            "condition_tags": json.dumps(tags),
        },
    )
    assert resp.status_code == 302

    proj = q.project("test-project")
    assert len(proj.condition_tag_list) == 2
    assert proj.condition_tag_list[0]["name"] == "Shmushing"
    assert proj.condition_tag_list[0]["page_numbers"] == [1, 2]
    assert proj.condition_tag_list[1]["name"] == "Torn"
    assert proj.condition_tag_list[1]["page_numbers"] == [3]

    # Check summary page renders the tags and page issues
    summary_resp = rama_client.get("/proofing/test-project/")
    assert summary_resp.status_code == 200
    assert "Shmushing" in summary_resp.text
    assert "Torn" in summary_resp.text

    # Check edit page contains the saved tags in initial-condition-tags JSON script
    edit_resp = rama_client.get("/proofing/test-project/edit")
    assert edit_resp.status_code == 200
    assert "Shmushing" in edit_resp.text
    assert "initial-condition-tags" in edit_resp.text


def test_edit__auth__post_fails(rama_client):
    resp = rama_client.post(
        "/proofing/test-project/edit",
        data={
            # Bade page spec forces form to fail validation
            "page_numbers": "garbage in, garbage out",
        },
    )
    assert resp.status_code == 200.0
    assert "page number spec" in resp.text


def test_edit__auth__bad_project(rama_client):
    resp = rama_client.get("/proofing/unknown/edit")
    assert resp.status_code == 404


def test_download(client):
    resp = client.get("/proofing/test-project/download/")
    assert resp.status_code == 200


def test_download__bad_project(client):
    resp = client.get("/proofing/unknown/download/")
    assert resp.status_code == 404


def test_download_as_text(client):
    resp = client.get("/proofing/test-project/download/text")
    assert resp.status_code == 200


def test_download_as_text__bad_project(client):
    resp = client.get("/proofing/unknown/download/text")
    assert resp.status_code == 404


def test_download_as_xml(client):
    resp = client.get("/proofing/test-project/download/xml")
    assert resp.status_code == 200


def test_download_as_xml__bad_project(client):
    resp = client.get("/proofing/unknown/download/xml")
    assert resp.status_code == 404


@pytest.fixture
def three_page_project(flask_app):
    from kalanjiyam import database as db

    session = q.get_session()
    base = q.project("test-project")
    project = Project(
        slug="range-project",
        display_title="Range Project",
        board_id=base.board_id,
        is_publicly_viewable=True,
    )
    session.add(project)
    session.flush()
    for n in (1, 2, 3):
        session.add(
            db.Page(
                project_id=project.id,
                slug=f"p{n}",
                order=n,
                status_id=base.pages[0].status_id,
            )
        )
    session.commit()
    yield project
    # Requests close the session, so load the project afresh before deleting it.
    session = q.get_session()
    session.delete(q.project("range-project"))
    session.commit()


def test_download__has_page_range_input(client):
    resp = client.get("/proofing/test-project/download/")
    assert 'id="page-range"' in resp.text
    assert "e.g. 1 - 22" in resp.text


@pytest.mark.parametrize(
    "query,slugs",
    [
        ("", ["p1", "p2", "p3"]),
        ("?pages=1-2", ["p1", "p2"]),
        ("?pages=2+-+3", ["p2", "p3"]),
        ("?pages=3", ["p3"]),
    ],
)
def test_download__page_range(client, three_page_project, query, slugs):
    resp = client.get(f"/proofing/range-project/download/json{query}")
    assert resp.status_code == 200
    assert [p["slug"] for p in resp.json["pages"]] == slugs


def test_download__page_range_filename(client, three_page_project):
    resp = client.get("/proofing/range-project/download/json?pages=1-2")
    disposition = resp.headers["Content-Disposition"]
    assert "range-project-pages-1-2-documents.json" in disposition


def test_download_as_xml__page_range_keeps_page_numbers(client, three_page_project):
    resp = client.get("/proofing/range-project/download/xml?pages=2-3")
    assert '<pb n="1" />' not in resp.text
    assert '<pb n="2" />' in resp.text
    assert '<pb n="3" />' in resp.text


@pytest.mark.parametrize("fmt", ["text", "xml", "json", "html", "docx", "pdf"])
def test_download__invalid_page_range(client, fmt):
    resp = client.get(f"/proofing/test-project/download/{fmt}?pages=1-99")
    assert resp.status_code == 400


@pytest.mark.parametrize("fmt", ["text", "xml", "json", "html", "docx", "pdf"])
def test_download__valid_page_range(client, fmt):
    resp = client.get(f"/proofing/test-project/download/{fmt}?pages=1-1")
    assert resp.status_code == 200


def test_download_as_csv__ignores_page_range(client):
    url = "/proofing/test-project/download/csv"
    assert (
        client.get(f"{url}?pages=1-99").status_code == client.get(url).status_code != 400
    )


def test_stats(moderator_client, rama_client, client):
    resp = moderator_client.get("/proofing/test-project/stats")
    assert resp.status_code == 200
    assert "Roman characters" in resp.text

    resp = rama_client.get("/proofing/test-project/stats")
    assert resp.status_code == 200

    resp = client.get("/proofing/test-project/stats")
    assert resp.status_code == 200


def test_search(rama_client):
    resp = rama_client.get("/proofing/test-project/search")
    assert "Search:" in resp.text


def test_search__bad_project(rama_client):
    resp = rama_client.get("/proofing/unknown/search")
    assert resp.status_code == 404


def test_replace(moderator_client):
    resp = moderator_client.get("/proofing/test-project/replace")
    assert "Replace:" in resp.text


def test_replace_post(moderator_client):
    resp = moderator_client.post(
        "/proofing/test-project/replace",
        data={
            "query": "the",
            "replace": "the",
        },
    )
    assert resp.status_code == 200


def test_replace__unauth(client):
    resp = client.get("/proofing/test-project/replace")
    assert resp.status_code == 302


def test_replace__bad_project(rama_client):
    resp = rama_client.get("/proofing/unknown/replace")
    assert resp.status_code == 404


def test_submit_changes(moderator_client):
    query = "test_query"
    replace = "test_replace"
    form_data = {"query": query, "replace": replace}
    resp = moderator_client.post(
        "/proofing/test-project/submit-changes", data=form_data
    )
    assert "Changes:" in resp.text


def test_submit_changes_post(moderator_client):
    resp = moderator_client.post(
        "/proofing/test-project/submit-changes",
        data={
            "query": "the",
            "replace": "the",
            "matches": [],
            "submit": True,
        },
    )

    assert resp.status_code == 200


def test_submit_unauth(client):
    resp = client.get("/proofing/test-project/submit-changes")
    assert resp.status_code == 302


def test_confirm_changes(moderator_client):
    resp = moderator_client.get("/proofing/test-project/confirm_changes")
    assert "replace" in resp.text


def test_confirm_unauth(client):
    resp = client.get("/proofing/test-project/confirm_changes")
    assert resp.status_code == 302


def test_admin(moderator_client):
    session = q.get_session()

    project = Project(slug="project-123", display_title="Dummy project", board_id=0)
    session.add(project)
    session.commit()

    resp = moderator_client.post(
        "/proofing/project-123/admin",
        data={
            "slug": "project-123",
        },
    )
    # Redirect (to project index page) indicates success.
    assert resp.status_code == 302


def test_admin__slug_mismatch(moderator_client):
    session = q.get_session()

    project = Project(slug="project-1234", display_title="Dummy project", board_id=0)
    session.add(project)
    session.commit()

    # Deletion fails due to a mismatched `slug` value.
    resp = moderator_client.post(
        "/proofing/project-1234/admin",
        data={
            "slug": "project-aoeu",
        },
    )
    assert resp.status_code == 200
    assert "Deletion failed" in resp.text


def test_admin__unauth(client):
    resp = client.get("/proofing/test-project/admin")
    assert resp.status_code == 302


def test_admin__no_admin(rama_client):
    resp = rama_client.get("/proofing/test-project/admin")
    assert resp.status_code == 302


def test_admin__has_moderator_role(moderator_client):
    resp = moderator_client.get("/proofing/test-project/admin")
    assert resp.status_code == 200
    assert "Admin:" in resp.text


def test_admin__has_admin_role(admin_client):
    resp = admin_client.get("/proofing/test-project/admin")
    assert resp.status_code == 200
    assert "Admin:" in resp.text


def test_admin__has_moderator_role__bad_project(admin_client):
    resp = admin_client.get("/proofing/unknown/admin")
    assert resp.status_code == 404


def test_batch_ocr(moderator_client):
    with patch("kalanjiyam.views.proofing.project.redis_client") as mock_redis:
        mock_redis.get.return_value = None
        resp = moderator_client.get("/proofing/test-project/batch-ocr")
    assert resp.status_code == 200


def test_batch_ocr__unauth(client):
    resp = client.get("/proofing/test-project/batch-ocr")
    assert resp.status_code == 302


def test_batch_translate_view_engines_list(rama_client):
    from unittest.mock import patch

    with patch(
        "kalanjiyam.utils.translation_engine.build_translation_choices"
    ) as mock_engines:
        mock_engines.return_value = [
            {
                "value": "test-engine",
                "label": "Test Dynamic Engine",
                "is_recommended": False,
                "is_default": True,
            }
        ]
        resp = rama_client.get("/proofing/test-project/batch-translate")
        assert resp.status_code == 200
        assert "Test Dynamic Engine" in resp.text
        assert 'value="test-engine"' in resp.text


@patch("redis.Redis.from_url")
@patch("kalanjiyam.views.proofing.project.GroupResult")
def test_batch_ocr_status_cancelled(
    mock_group_result, mock_redis_from_url, rama_client
):
    mock_redis = MagicMock()
    mock_redis.scan_iter.return_value = []
    mock_redis_from_url.return_value = mock_redis

    mock_group = MagicMock()
    mock_group.results = [MagicMock()]
    mock_group.results[0].state = "REVOKED"
    mock_group.results[0].failed.return_value = False
    mock_group.completed_count.return_value = 0
    mock_group_result.restore.return_value = mock_group

    resp = rama_client.get("/proofing/batch-ocr-status/task-123")
    assert resp.status_code == 200
    assert "OCR Cancelled" in resp.text


@patch("redis.Redis.from_url")
@patch("kalanjiyam.views.proofing.project.GroupResult")
def test_batch_translate_status_cancelled(
    mock_group_result, mock_redis_from_url, rama_client
):
    mock_redis = MagicMock()
    mock_redis.scan_iter.return_value = []
    mock_redis_from_url.return_value = mock_redis

    mock_group = MagicMock()
    mock_group.results = [MagicMock()]
    mock_group.results[0].state = "REVOKED"
    mock_group.results[0].failed.return_value = False
    mock_group.completed_count.return_value = 0
    mock_group_result.restore.return_value = mock_group

    resp = rama_client.get("/proofing/batch-translate-status/task-123")
    assert resp.status_code == 200
    assert "Cancelled" in resp.text


@patch("redis.Redis.from_url")
@patch("kalanjiyam.views.proofing.project.GroupResult")
def test_batch_ocr_status_progress_math(
    mock_group_result, mock_redis_from_url, rama_client
):
    mock_redis = MagicMock()
    mock_redis.scan_iter.return_value = []
    mock_redis_from_url.return_value = mock_redis

    # 5 out of 10 tasks completed -> 50% progress
    mock_results = [MagicMock() for _ in range(10)]
    for res in mock_results:
        res.state = "STARTED"
        res.failed.return_value = False

    mock_group = MagicMock()
    mock_group.results = mock_results
    mock_group.completed_count.return_value = 5
    mock_group_result.restore.return_value = mock_group

    resp = rama_client.get("/proofing/batch-ocr-status/task-123")
    assert resp.status_code == 200
    assert "50%" in resp.text
    assert "width: 50.0%" in resp.text
    assert "AUTO" in resp.text


@patch("redis.Redis.from_url")
@patch("kalanjiyam.views.proofing.project.GroupResult")
def test_batch_ocr_status_default_language_auto(
    mock_group_result, mock_redis_from_url, rama_client
):
    mock_redis = MagicMock()
    mock_redis.scan_iter.return_value = []
    mock_redis_from_url.return_value = mock_redis

    mock_group = MagicMock()
    mock_results = [MagicMock()]
    mock_results[0].state = "STARTED"
    mock_results[0].failed.return_value = False
    mock_group.results = mock_results
    mock_group.completed_count.return_value = 0
    mock_group_result.restore.return_value = mock_group

    resp = rama_client.get("/proofing/batch-ocr-status/task-123")
    assert resp.status_code == 200
    assert "AUTO" in resp.text


def _mock_ocr_group(states):
    results = []
    for state in states:
        res = MagicMock()
        res.state = state
        res.failed.return_value = state == "FAILURE"
        results.append(res)
    group = MagicMock()
    group.results = results
    group.completed_count.return_value = states.count("SUCCESS")
    return group


@pytest.mark.parametrize("prefix", ["batch-ocr", "batch-enhanced-ocr"])
@pytest.mark.parametrize(
    "states, expected",
    [
        (["SUCCESS", "FAILURE", "RETRY"], "1 queued"),
        (["SUCCESS", "FAILURE", "FAILURE"], "1 of 3 pages were completed"),
    ],
)
def test_batch_ocr_status_fails_only_when_all_pages_finished(
    rama_client, prefix, states, expected
):
    with patch("kalanjiyam.views.proofing.project.GroupResult") as group_result, patch(
        "kalanjiyam.views.proofing.project.redis_client"
    ) as redis_client:
        redis_client.get.return_value = None
        redis_client.scan_iter.return_value = []
        group_result.restore.return_value = _mock_ocr_group(states)
        resp = rama_client.get(f"/proofing/{prefix}-status/task-123")
    assert expected in resp.text
    assert ("OCR Failed" in resp.text) == ("RETRY" not in states)


def test_batch_ocr_status_keeps_engine_label_after_failure(rama_client):
    """The page keeps polling after a failure, so the label must not reset."""
    store = {
        "ocr_task:book": json.dumps({"task_id": "task-123"}),
        "ocr_task_info:task-123": json.dumps({"engine": "chandra", "language": "ml"}),
    }
    with patch("kalanjiyam.views.proofing.project.GroupResult") as group_result, patch(
        "kalanjiyam.views.proofing.project.redis_client"
    ) as redis_client:
        redis_client.get.side_effect = store.get
        redis_client.scan_iter.side_effect = lambda match: [
            k for k in store if k.startswith(match[:-1])
        ]
        redis_client.delete.side_effect = lambda k: store.pop(k)
        group_result.restore.return_value = _mock_ocr_group(["FAILURE"])
        for _ in range(2):
            resp = rama_client.get("/proofing/batch-ocr-status/task-123")
            assert "OCR 3 with ml language" in resp.text
    assert "ocr_task:book" not in store
