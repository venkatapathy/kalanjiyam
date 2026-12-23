import tempfile

import fitz
from PIL import Image

import kalanjiyam.database as db
import kalanjiyam.queries as q
import kalanjiyam.tasks.projects as projects
import kalanjiyam.tasks.utils
from kalanjiyam.utils.storage import (
    get_storage,
    page_image_key,
    pdf_key,
    project_raw_image_key,
)


def _create_sample_pdf(output_path: str, num_pages: int):
    """Create a toy PDF with 10 pages."""
    doc = fitz.open()
    for i in range(1, num_pages + 1):
        page = doc.new_page()
        where = fitz.Point(50, 50)
        page.insert_text(where, f"This is page {i}", fontsize=30)
    doc.save(output_path)


def test_create_project_inner(flask_app):
    with flask_app.app_context():
        project = q.project("cool-project")
        assert project is None

        f = tempfile.NamedTemporaryFile()
        _create_sample_pdf(f.name, num_pages=10)

        source_pdf_key = pdf_key("cool-project")
        get_storage().save(source_pdf_key, f.name)

        projects.create_project_inner(
            display_title="Cool project",
            pdf_key=source_pdf_key,
            app_environment=flask_app.config["KALANJIYAM_ENVIRONMENT"],
            creator_id=1,
            task_status=kalanjiyam.tasks.utils.LocalTaskStatus(),
        )

        project = q.project("cool-project")
        assert project
        assert len(project.pages) == 10
        # Page images land in storage under the project's key prefix.
        storage = get_storage()
        assert storage.exists(page_image_key("cool-project", "1"))
        assert storage.exists(page_image_key("cool-project", "10"))
        # Source PDF is deleted after page extraction to save space, and its size is saved in DB
        assert not storage.exists(source_pdf_key)
        assert project.extracted_metadata is not None
        assert project.extracted_metadata["source_file"]["size_bytes"] > 0
        assert project.extracted_metadata["source_file"]["deleted_after_extraction"] is True


def test_create_project_inner_with_images(flask_app):
    with flask_app.app_context():
        project = q.project("images-project")
        assert project is None

        storage = get_storage()
        image_keys = []
        for i in range(1, 4):
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                im = Image.new("RGB", (100, 100), color="blue")
                im.save(tmp.name, "JPEG")
                raw_key = project_raw_image_key("images-project", f"{i}.jpg")
                storage.save(raw_key, tmp.name)
                image_keys.append(raw_key)

        projects.create_project_inner(
            display_title="Images project",
            image_keys=image_keys,
            app_environment=flask_app.config["KALANJIYAM_ENVIRONMENT"],
            creator_id=1,
            task_status=kalanjiyam.tasks.utils.LocalTaskStatus(),
        )

        project = q.project("images-project")
        assert project
        assert len(project.pages) == 3
        # Page images exist
        assert storage.exists(page_image_key("images-project", "1"))
        assert storage.exists(page_image_key("images-project", "2"))
        assert storage.exists(page_image_key("images-project", "3"))
        # Raw staging images were deleted
        for raw_key in image_keys:
            assert not storage.exists(raw_key)
        assert project.extracted_metadata is not None
        assert project.extracted_metadata["source_file"]["type"] == "images"
        assert project.extracted_metadata["source_file"]["num_images"] == 3
        assert project.extracted_metadata["source_file"]["deleted_after_extraction"] is True

        # Verify output image has 200 DPI metadata
        page1_path = storage.local_copy(page_image_key("images-project", "1"))
        with Image.open(page1_path) as saved_im:
            assert saved_im.info.get("dpi") == (200, 200)


def test_process_page_image_for_storage_high_dpi():
    """Verify 300 DPI scan is resampled down to 200 DPI."""
    from kalanjiyam.tasks.projects import process_page_image_for_storage

    im = Image.new("RGB", (3000, 3000), color="white")
    im.info["dpi"] = (300, 300)
    processed = process_page_image_for_storage(im)
    assert processed.size == (2000, 2000)


def test_process_page_image_for_storage_phone_camera():
    """Verify high-res phone camera photo is resampled to 200 DPI standard document height (max edge 2400)."""
    from kalanjiyam.tasks.projects import process_page_image_for_storage

    im = Image.new("RGB", (3000, 4000), color="white")
    im.info["dpi"] = (72, 72)
    processed = process_page_image_for_storage(im)
    assert processed.size == (1800, 2400)


def test_process_page_image_for_storage_never_upscales():
    """Verify lower resolution images are never upscaled."""
    from kalanjiyam.tasks.projects import process_page_image_for_storage

    im = Image.new("RGB", (800, 1200), color="white")
    im.info["dpi"] = (150, 150)
    processed = process_page_image_for_storage(im)
    assert processed.size == (800, 1200)


def test_create_batch_image_projects_inner(flask_app):
    with flask_app.app_context():
        storage = get_storage()
        projects_data = []

        for name in ["batch-proj-1", "batch-proj-2"]:
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                im = Image.new("RGB", (100, 100), color="green")
                im.save(tmp.name, "JPEG")
                raw_key = project_raw_image_key(name, "1.jpg")
                storage.save(raw_key, tmp.name)
                projects_data.append({
                    "display_title": name.replace("-", " ").title(),
                    "image_keys": [raw_key],
                })

        res = projects.create_batch_image_projects_inner(
            projects_data=projects_data,
            app_environment=flask_app.config["KALANJIYAM_ENVIRONMENT"],
            creator_id=1,
            task_status=kalanjiyam.tasks.utils.LocalTaskStatus(),
        )

        assert res["total"] == 2
        assert res["current"] == 2
        assert res["doc_type"] == "batch_images"
        assert len(res["created_slugs"]) == 2

        p1 = q.project("batch-proj-1")
        p2 = q.project("batch-proj-2")
        assert p1 is not None
        assert p2 is not None
        assert len(p1.pages) == 1
        assert len(p2.pages) == 1
        assert storage.exists(page_image_key("batch-proj-1", "1"))
        assert storage.exists(page_image_key("batch-proj-2", "1"))


def test_create_batch_pdf_projects_inner(flask_app):
    with flask_app.app_context():
        storage = get_storage()
        projects_data = []

        for name, page_count in [("batch-pdf-1", 2), ("batch-pdf-2", 3)]:
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                _create_sample_pdf(tmp.name, num_pages=page_count)
                source_key = pdf_key(name)
                storage.save(source_key, tmp.name)
                projects_data.append({
                    "display_title": name.replace("-", " ").title(),
                    "pdf_key": source_key,
                })

        res = projects.create_batch_pdf_projects_inner(
            projects_data=projects_data,
            app_environment=flask_app.config["KALANJIYAM_ENVIRONMENT"],
            creator_id=1,
            task_status=kalanjiyam.tasks.utils.LocalTaskStatus(),
        )

        assert res["total"] == 2
        assert res["current"] == 2
        assert res["doc_type"] == "batch_pdfs"
        assert len(res["created_slugs"]) == 2

        p1 = q.project("batch-pdf-1")
        p2 = q.project("batch-pdf-2")
        assert p1 is not None
        assert p2 is not None
        assert len(p1.pages) == 2
        assert len(p2.pages) == 3

        # Page images exist
        assert storage.exists(page_image_key("batch-pdf-1", "1"))
        assert storage.exists(page_image_key("batch-pdf-1", "2"))
        assert storage.exists(page_image_key("batch-pdf-2", "1"))
        assert storage.exists(page_image_key("batch-pdf-2", "3"))

        # Staged PDFs should have been cleaned up after page extraction
        for item in projects_data:
            assert not storage.exists(item["pdf_key"])


def test_create_batch_pdf_projects_with_org_and_creator_access(flask_app, monkeypatch):
    """Verify that batch created PDF projects have their groups assigned and creator can view in proofing."""
    from kalanjiyam.utils.org_access import user_can_view_proofing_project

    monkeypatch.setitem(flask_app.config, "MULTI_TENANT_MODE", True)
    monkeypatch.setitem(flask_app.config, "ENFORCE_ORG_ACCESS", True)

    with flask_app.app_context():
        session = q.get_session()
        group = db.Group(name="Batch Org", slug="batch-org")
        session.add(group)
        session.flush()

        creator = db.User(
            username="batchcreator",
            email="batchcreator@test.local",
            organization_id=group.id,
        )
        creator.set_password("pass")
        session.add(creator)
        session.flush()
        session.add(db.UserGroups(user_id=creator.id, group_id=group.id))
        session.commit()

        storage = get_storage()
        projects_data = []

        for name, page_count in [("batch-org-pdf-1", 1), ("batch-org-pdf-2", 1)]:
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                _create_sample_pdf(tmp.name, num_pages=page_count)
                source_key = pdf_key(name, org_slug="batch-org")
                storage.save(source_key, tmp.name)
                projects_data.append(
                    {
                        "display_title": name.replace("-", " ").title(),
                        "pdf_key": source_key,
                        "org_slug": "batch-org",
                    }
                )

        res = projects.create_batch_pdf_projects_inner(
            projects_data=projects_data,
            app_environment=flask_app.config["KALANJIYAM_ENVIRONMENT"],
            creator_id=creator.id,
            org_slug="batch-org",
            task_status=kalanjiyam.tasks.utils.LocalTaskStatus(),
        )

        assert res["total"] == 2
        p1 = q.project("batch-org-pdf-1")
        p2 = q.project("batch-org-pdf-2")
        assert p1 is not None
        assert p2 is not None

        # Verify projects are associated with the organization
        assert any(g.slug == "batch-org" for g in p1.groups)
        assert any(g.slug == "batch-org" for g in p2.groups)

        # Verify creator can open/view both projects even when is_publicly_viewable is False
        assert p1.is_publicly_viewable is False
        assert p2.is_publicly_viewable is False
        session = q.get_session()
        creator = session.query(db.User).get(creator.id)
        assert user_can_view_proofing_project(creator, p1) is True
        assert user_can_view_proofing_project(creator, p2) is True

        # Clean up created records to avoid polluting shared test DB
        p1 = session.query(db.Project).filter_by(slug="batch-org-pdf-1").first()
        p2 = session.query(db.Project).filter_by(slug="batch-org-pdf-2").first()
        if p1:
            session.delete(p1)
        if p2:
            session.delete(p2)
        session.query(db.UserGroups).filter_by(user_id=creator.id).delete()
        creator = session.query(db.User).get(creator.id)
        if creator:
            session.delete(creator)
        group_obj = session.query(db.Group).get(group.id)
        if group_obj:
            session.delete(group_obj)
        session.commit()


def test_machine_readable_pdf_extracts_without_ocr_and_creates_images(flask_app):
    """Machine-readable PDFs extract formatted blocks without OCR and still render page images."""
    import io
    import kalanjiyam.database as db
    from kalanjiyam.tasks.ocr import _get_unedited_pages
    from kalanjiyam.utils.document_storage import load_revision_document
    from kalanjiyam.views.proofing.page import resolve_version_keys

    with flask_app.app_context():
        storage = get_storage()
        session = q.get_session()

        with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
            doc = fitz.open()
            p1 = doc.new_page(width=595, height=842)
            p1.insert_text(fitz.Point(50, 80), "Chapter Heading", fontsize=20)
            p1.insert_htmlbox(
                fitz.Rect(50, 120, 540, 200),
                "<p style='font-size:11pt;'>Body with <b>bold</b> text.</p>",
            )
            p2 = doc.new_page(width=595, height=842)
            im = Image.new("RGB", (200, 200), color="white")
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            p2.insert_image(fitz.Rect(50, 50, 545, 792), stream=buf.getvalue())
            doc.save(tmp.name)
            doc.close()

            source_pdf_key = pdf_key("hybrid-pdf-proj")
            storage.save(source_pdf_key, tmp.name)

        projects.create_project_inner(
            display_title="Hybrid PDF Proj",
            pdf_key=source_pdf_key,
            app_environment=flask_app.config["KALANJIYAM_ENVIRONMENT"],
            creator_id=1,
            task_status=kalanjiyam.tasks.utils.LocalTaskStatus(),
        )

        project = q.project("hybrid-pdf-proj")
        assert project is not None
        assert len(project.pages) == 2

        # Both pages were converted to JPG images (so OCR remains available)
        assert storage.exists(page_image_key("hybrid-pdf-proj", "1"))
        assert storage.exists(page_image_key("hybrid-pdf-proj", "2"))

        # Metadata records OCR token savings and page stats
        src_meta = project.extracted_metadata["source_file"]
        assert src_meta["is_machine_readable"] is True
        assert src_meta["extracted_pages_count"] == 1
        assert src_meta["total_pages"] == 2
        assert src_meta["ocr_tokens_saved"] is True

        # Page 1 has pdf:extracted track with formatted blocks; Page 2 (scanned image) has none
        page1 = q.page(project.id, "1")
        page2 = q.page(project.id, "2")
        assert page1.page_width and page1.page_height
        assert page2.page_width and page2.page_height

        pv1 = session.query(db.PageVersion).filter_by(page_id=page1.id, version_key="pdf:extracted").first()
        pv2 = session.query(db.PageVersion).filter_by(page_id=page2.id, version_key="pdf:extracted").first()
        assert pv1 is not None
        assert pv2 is None

        doc1 = load_revision_document(pv1.revisions[-1])
        assert doc1 is not None
        assert any("<strong>bold</strong>" in b["content"] for b in doc1["blocks"])
        assert any(b["type"] == "heading" for b in doc1["blocks"])

        # Editor resolves to pdf:extracted by default
        u = session.query(db.User).filter_by(id=1).first()
        _, active_key = resolve_version_keys(u, page1)
        assert active_key == "pdf:extracted"

        # Both pages remain eligible for batch OCR if user still prefers OCR
        bot = q.user("kalanjiyam-bot")
        eligible = _get_unedited_pages(session, project, bot.id if bot else None)
        assert {p.slug for p in eligible} == {"1", "2"}


def test_pdf_ocr_only_mode_skips_direct_extraction(flask_app):
    """When pdf_extract_mode='ocr_only', PDF is converted to images without text extraction."""
    import kalanjiyam.database as db

    with flask_app.app_context():
        storage = get_storage()
        session = q.get_session()

        with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
            _create_sample_pdf(tmp.name, num_pages=2)
            source_pdf_key = pdf_key("prefer-ocr-pdf")
            storage.save(source_pdf_key, tmp.name)

        projects.create_project_inner(
            display_title="Prefer OCR PDF",
            pdf_key=source_pdf_key,
            app_environment=flask_app.config["KALANJIYAM_ENVIRONMENT"],
            creator_id=1,
            task_status=kalanjiyam.tasks.utils.LocalTaskStatus(),
            pdf_extract_mode="ocr_only",
        )

        project = q.project("prefer-ocr-pdf")
        assert project is not None
        assert len(project.pages) == 2
        assert storage.exists(page_image_key("prefer-ocr-pdf", "1"))
        assert storage.exists(page_image_key("prefer-ocr-pdf", "2"))

        src_meta = project.extracted_metadata["source_file"]
        assert src_meta["pdf_extract_mode"] == "ocr_only"
        assert src_meta["ocr_tokens_saved"] is False
        assert src_meta["extracted_pages_count"] == 0

        page1 = q.page(project.id, "1")
        assert session.query(db.PageVersion).filter_by(page_id=page1.id).count() == 0


def test_create_project_inner_resolves_creator_org_for_extracted_figures(flask_app):
    """When org_slug defaults to open-tenant, creator's org is used for both DB and figure assets."""
    import io
    import kalanjiyam.database as db
    from kalanjiyam.utils.storage import editor_image_key

    with flask_app.app_context():
        storage = get_storage()
        session = q.get_session()

        org = db.Group(name="Direct Caller Org", slug="direct-caller-org")
        session.add(org)
        session.flush()

        user = db.User(username="direct-org-user", email="direct_org@example.com", organization_id=org.id)
        user.set_password("pass")
        session.add(user)
        session.commit()

        try:
            with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
                doc = fitz.open()
                p1 = doc.new_page(width=595, height=842)
                p1.insert_text(fitz.Point(50, 80), "Org PDF Title", fontsize=16)
                im = Image.new("RGB", (100, 100), color="red")
                buf = io.BytesIO()
                im.save(buf, format="PNG")
                p1.insert_image(fitz.Rect(50, 140, 200, 290), stream=buf.getvalue())
                doc.save(tmp.name)
                doc.close()

                source_pdf_key = pdf_key("direct-org-pdf")
                storage.save(source_pdf_key, tmp.name)

            projects.create_project_inner(
                display_title="Direct Org PDF",
                pdf_key=source_pdf_key,
                app_environment=flask_app.config["KALANJIYAM_ENVIRONMENT"],
                creator_id=user.id,
                task_status=kalanjiyam.tasks.utils.LocalTaskStatus(),
            )

            proj = q.project("direct-org-pdf")
            assert proj is not None
            assert storage.exists(page_image_key("direct-org-pdf", "1", org_slug="direct-caller-org"))

            page1 = q.page(proj.id, "1")
            pv1 = session.query(db.PageVersion).filter_by(page_id=page1.id, version_key="pdf:extracted").first()
            assert pv1 is not None
            from kalanjiyam.utils.document_storage import load_revision_document
            doc1 = load_revision_document(pv1.revisions[-1])
            fig_blocks = [b for b in doc1["blocks"] if b["type"] == "figure"]
            assert len(fig_blocks) == 1
            filename = fig_blocks[0]["content"].split("/images/")[1].split('"')[0]
            assert storage.exists(editor_image_key("direct-org-pdf", filename, org_slug="direct-caller-org"))
        finally:
            cleanup_sess = q.get_session()
            proj = cleanup_sess.query(db.Project).filter_by(slug="direct-org-pdf").first()
            if proj:
                cleanup_sess.delete(proj)
            u_del = cleanup_sess.query(db.User).filter_by(username="direct-org-user").first()
            if u_del:
                cleanup_sess.delete(u_del)
            g_del = cleanup_sess.query(db.Group).filter_by(slug="direct-caller-org").first()
            if g_del:
                cleanup_sess.delete(g_del)
            cleanup_sess.commit()


def test_create_project_inner_skips_duplicate_pdf_extracted_on_race_retry(flask_app):
    """If _add_project_to_database returns an existing project on race/retry, PageVersion insert does not crash."""
    from unittest.mock import patch
    import kalanjiyam.database as db

    with flask_app.app_context():
        storage = get_storage()
        session = q.get_session()

        with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
            _create_sample_pdf(tmp.name, num_pages=1)
            source_pdf_key_1 = pdf_key("retry-race-pdf")
            storage.save(source_pdf_key_1, tmp.name)

            projects.create_project_inner(
                display_title="Retry Race PDF",
                pdf_key=source_pdf_key_1,
                app_environment=flask_app.config["KALANJIYAM_ENVIRONMENT"],
                creator_id=1,
                task_status=kalanjiyam.tasks.utils.LocalTaskStatus(),
            )

            # Simulate a retried/raced worker that reuses the already-created project
            source_pdf_key_2 = pdf_key("retry-race-pdf-2")
            storage.save(source_pdf_key_2, tmp.name)
            existing_proj = q.project("retry-race-pdf")

            with patch("kalanjiyam.tasks.projects._add_project_to_database", return_value=existing_proj):
                res = projects.create_project_inner(
                    display_title="Retry Race PDF 2",
                    pdf_key=source_pdf_key_2,
                    app_environment=flask_app.config["KALANJIYAM_ENVIRONMENT"],
                    creator_id=1,
                    task_status=kalanjiyam.tasks.utils.LocalTaskStatus(),
                )
            assert res["num_pages"] == 1
            page1 = q.page(existing_proj.id, "1")
            pvs = session.query(db.PageVersion).filter_by(page_id=page1.id, version_key="pdf:extracted").all()
            assert len(pvs) == 1
            assert len(pvs[0].revisions) == 1




def test_create_project_tasks_release_claims_on_failure(slug_claim_store):
    from unittest.mock import patch

    import pytest

    from kalanjiyam.utils.slug_claims import claim_slug

    common = {"app_environment": "testing", "creator_id": 1}
    item = {"display_title": "Claimed Book", "slug": "claimed-book"}
    cases = [
        (projects.create_project, {"display_title": "Claimed Book"}),
        (projects.create_batch_image_projects, {"projects_data": [item]}),
        (projects.create_batch_pdf_projects, {"projects_data": [item]}),
    ]
    for task, kwargs in cases:
        assert claim_slug("claimed-book")
        assert not claim_slug("claimed-book")
        inner = f"kalanjiyam.tasks.projects.{task.__name__.split(".")[-1]}_inner"
        with patch(inner, side_effect=ValueError):
            with pytest.raises(ValueError):
                task.run(**common, **kwargs)
        assert slug_claim_store.data == {}
