import pytest
from werkzeug.exceptions import HTTPException

import kalanjiyam.database as db
from kalanjiyam.queries import get_session
from kalanjiyam.utils.quotas import (
    ensure_translation_quota_for_project,
    consume_translation_credit_for_project,
)

def test_translation_quota_enforcement(client):
    session = get_session()
    
    # 1. Setup test organization, users and project
    org = db.Group(
        name="Test Org Quotas",
        slug="test-org-quotas",
        translation_credit_limit=10,
        default_user_translation_limit=5,
    )
    session.add(org)
    session.flush()

    user = db.User(
        username="quota-user",
        email="quota-user@siddhasagaram.in",
        organization_id=org.id,
    )
    user.set_password("quota-password")
    session.add(user)
    session.flush()

    board = db.Board(title="Quota Board")
    session.add(board)
    session.flush()

    project = db.Project(
        slug="quota-project",
        display_title="Quota Project",
        creator_id=user.id,
        board_id=board.id,
    )
    # Associate project with organization
    project.groups.append(org)
    session.add(project)
    session.flush()
    session.commit()

    try:
        # Check quota when within limits (both user and org limits are 0 initially)
        ensure_translation_quota_for_project(project)  # Should not raise any error

        # 2. Test user limit enforcement
        user.translation_credits_used = 5
        session.add(user)
        session.commit()

        # Should raise 402 Payment Required for personal limit
        with pytest.raises(HTTPException) as exc_info:
            ensure_translation_quota_for_project(project)
        assert exc_info.value.code == 402
        assert "personal Translation credit limit" in exc_info.value.description

        # Reset user credits, test org limit enforcement
        user.translation_credits_used = 0
        org.translation_credits_used = 10
        session.add(user)
        session.add(org)
        session.commit()

        # Should raise 402 Payment Required for organization limit
        with pytest.raises(HTTPException) as exc_info:
            ensure_translation_quota_for_project(project)
        assert exc_info.value.code == 402
        assert "Organization/Tenant Translation credits" in exc_info.value.description

        # 3. Test consume credits
        user.translation_credits_used = 2
        org.translation_credits_used = 4
        session.add(user)
        session.add(org)
        session.commit()

        consume_translation_credit_for_project(project)

        session.refresh(user)
        session.refresh(org)
        assert user.translation_credits_used == 3
        assert org.translation_credits_used == 5

    finally:
        # Cleanup
        session.delete(project)
        session.delete(board)
        session.delete(user)
        session.delete(org)
        session.commit()


def test_docx_translation_quota_and_estimation(client):
    from docx import Document
    from kalanjiyam.utils.quotas import (
        estimate_docx_pages,
        ensure_translation_quota_for_user,
        consume_translation_credits_for_user,
    )
    
    # 1. Test estimate_docx_pages
    doc = Document()
    doc.add_paragraph("Paragraph 1 of content")
    doc.add_page_break()
    doc.add_paragraph("Paragraph 2 of content")
    # Add a paragraph with >1500 characters to trigger second page threshold
    long_text = "A" * 1501
    doc.add_paragraph(long_text)
    # Add paragraph 3 which should go on page 3 since page 2 was flushed
    doc.add_paragraph("Paragraph 3 of content")
    
    pages = estimate_docx_pages(doc)
    # page 1: Paragraph 1 (ends with page break -> page count + 1)
    # page 2: Paragraph 2 + Paragraph 3 (Paragraph 3 has > 1500 chars -> page count + 1)
    # page 3: Paragraph 4 -> (remaining page -> page count + 1)
    # total should be 3 pages
    assert pages == 3

    # 2. Test ensure_translation_quota_for_user and consume_translation_credits_for_user
    session = get_session()
    org = db.Group(
        name="Docx Org Quotas",
        slug="docx-org-quotas",
        translation_credit_limit=10,
        default_user_translation_limit=5,
    )
    session.add(org)
    session.flush()

    user = db.User(
        username="docx-quota-user",
        email="docx-quota-user@siddhasagaram.in",
        organization_id=org.id,
    )
    user.set_password("quota-password")
    session.add(user)
    session.flush()
    session.commit()

    try:
        # Should not raise any error for 2 pages (requires 2 credits, 0 used)
        ensure_translation_quota_for_user(user, required_credits=2)

        # Exceed personal limit
        with pytest.raises(HTTPException) as exc_info:
            ensure_translation_quota_for_user(user, required_credits=6)
        assert exc_info.value.code == 402
        assert "personal Translation credit limit" in exc_info.value.description

        # Exceed org limit
        org.translation_credits_used = 9
        session.add(org)
        session.commit()
        with pytest.raises(HTTPException) as exc_info:
            ensure_translation_quota_for_user(user, required_credits=2)
        assert exc_info.value.code == 402
        assert "Organization/Tenant Translation credits" in exc_info.value.description

        # Reset limits and consume
        org.translation_credits_used = 1
        user.translation_credits_used = 1
        session.add(org)
        session.add(user)
        session.commit()

        consume_translation_credits_for_user(user, credits=3)
        session.refresh(user)
        session.refresh(org)
        assert user.translation_credits_used == 4
        assert org.translation_credits_used == 4

    finally:
        session.delete(user)
        session.delete(org)
        session.commit()


def test_reserved_translation_credit_and_refund(client):
    from kalanjiyam.utils.quotas import reserved_translation_credit

    session = get_session()
    org = db.Group(
        name="Reserve Org",
        slug="reserve-org",
        translation_credit_limit=2,
        translation_credits_used=1,
        default_user_translation_limit=5,
    )
    session.add(org)
    session.flush()

    user = db.User(
        username="reserve-user",
        email="reserve-user@siddhasagaram.in",
        organization_id=org.id,
        translation_credits_used=0,
    )
    user.set_password("reserve-password")
    session.add(user)
    session.flush()

    board = db.Board(title="Reserve Board")
    session.add(board)
    session.flush()

    project = db.Project(
        slug="reserve-project",
        display_title="Reserve Project",
        creator_id=user.id,
        board_id=board.id,
    )
    project.groups.append(org)
    session.add(project)
    session.commit()

    try:
        # Failure inside context refunds the reserved credit
        with pytest.raises(RuntimeError):
            with reserved_translation_credit(project):
                session.refresh(org)
                session.refresh(user)
                assert org.translation_credits_used == 2
                assert user.translation_credits_used == 1
                raise RuntimeError("boom")

        session.refresh(org)
        session.refresh(user)
        assert org.translation_credits_used == 1
        assert user.translation_credits_used == 0

        # Success keeps the reserved credit, and a second attempt hits 402
        with reserved_translation_credit(project):
            pass
        with pytest.raises(HTTPException) as exc_info:
            with reserved_translation_credit(project):
                pass
        assert exc_info.value.code == 402
    finally:
        session.delete(project)
        session.delete(board)
        session.delete(user)
        session.delete(org)
        session.commit()


def test_reserved_credits_attribute_to_acting_user(client):
    from kalanjiyam.utils.quotas import (
        refund_translation_credit,
        reserved_ocr_credit,
        reserved_translation_credit,
    )

    session = get_session()
    org = db.Group(
        name="Actor Credit Org",
        slug="actor-credit-org",
        ocr_credit_limit=10,
        translation_credit_limit=10,
    )
    session.add(org)
    session.flush()

    creator = db.User(
        username="actor-creator",
        email="actor-creator@siddhasagaram.in",
        organization_id=org.id,
        ocr_credits_used=0,
        translation_credits_used=0,
    )
    creator.set_password("pw")
    member = db.User(
        username="actor-member",
        email="actor-member@siddhasagaram.in",
        organization_id=org.id,
        ocr_credits_used=0,
        translation_credits_used=0,
    )
    member.set_password("pw")
    session.add_all([creator, member])
    session.flush()

    board = db.Board(title="Actor Board")
    session.add(board)
    session.flush()

    project = db.Project(
        slug="actor-credit-project",
        display_title="Actor Credit Project",
        creator_id=creator.id,
        board_id=board.id,
    )
    project.groups.append(org)
    session.add(project)
    session.commit()

    try:
        with reserved_ocr_credit(project, user_id=member.id):
            pass
        with reserved_translation_credit(project, user_id=member.id):
            pass
        with reserved_translation_credit(project, user_id=member.id):
            refund_translation_credit(project, user_id=member.id)

        session.refresh(org)
        session.refresh(creator)
        session.refresh(member)

        assert creator.ocr_credits_used == 0
        assert creator.translation_credits_used == 0
        assert member.ocr_credits_used == 1
        assert member.translation_credits_used == 1
        assert org.ocr_credits_used == 1
        assert org.translation_credits_used == 1
    finally:
        session.delete(project)
        session.delete(board)
        session.delete(member)
        session.delete(creator)
        session.delete(org)
        session.commit()


def test_ensure_quota_helpers_attribute_to_acting_user(client):
    from kalanjiyam.utils.quotas import (
        ensure_ocr_quota_for_project,
        ensure_translation_quota_for_project,
    )

    session = get_session()
    org = db.Group(
        name="Ensure Actor Org",
        slug="ensure-actor-org",
        ocr_credit_limit=20,
        translation_credit_limit=20,
        default_user_ocr_limit=2,
        default_user_translation_limit=3,
    )
    session.add(org)
    session.flush()

    creator = db.User(
        username="ensure-creator",
        email="ensure-creator@siddhasagaram.in",
        organization_id=org.id,
        ocr_credits_used=10,
        translation_credits_used=10,
    )
    creator.set_password("pw")
    member = db.User(
        username="ensure-member",
        email="ensure-member@siddhasagaram.in",
        organization_id=org.id,
        ocr_credits_used=0,
        translation_credits_used=0,
    )
    member.set_password("pw")
    session.add_all([creator, member])
    session.flush()

    board = db.Board(title="Ensure Actor Board")
    session.add(board)
    session.flush()

    project = db.Project(
        slug="ensure-actor-project",
        display_title="Ensure Actor Project",
        creator_id=creator.id,
        board_id=board.id,
    )
    project.groups.append(org)
    session.add(project)
    session.commit()

    try:
        # Creator is over personal limit, but acting member has 0 used -> allowed
        ensure_ocr_quota_for_project(project, user_id=member.id)
        ensure_translation_quota_for_project(project, user_id=member.id)

        # Once member reaches their personal limit, 402 is raised for member
        member.ocr_credits_used = 2
        member.translation_credits_used = 3
        session.add(member)
        session.commit()

        with pytest.raises(HTTPException) as ocr_exc:
            ensure_ocr_quota_for_project(project, user_id=member.id)
        assert ocr_exc.value.code == 402

        with pytest.raises(HTTPException) as tr_exc:
            ensure_translation_quota_for_project(project, user_id=member.id)
        assert tr_exc.value.code == 402
    finally:
        session.delete(project)
        session.delete(board)
        session.delete(member)
        session.delete(creator)
        session.delete(org)
        session.commit()


def test_routes_and_tasks_forward_acting_user_id(flask_app):
    from unittest.mock import MagicMock, patch
    from kalanjiyam.enums import SiteRole
    from kalanjiyam.tasks.ocr import run_enhanced_ocr_for_project, run_ocr_for_project
    from kalanjiyam.tasks.s3_batch import run_multi_batch_operation
    from kalanjiyam.tasks.translation import run_translation_for_project
    from kalanjiyam.utils.ocr_types import OcrResponse

    with flask_app.app_context():
        session = get_session()
        org = db.Group(
            name="Route Actor Org",
            slug="route-actor-org",
            ocr_credit_limit=20,
            translation_credit_limit=20,
        )
        session.add(org)
        session.flush()

        p2_role = session.query(db.Role).filter_by(name=SiteRole.P2.value).first()
        creator = db.User(
            username="route-creator",
            email="route-creator@siddhasagaram.in",
            organization_id=org.id,
            ocr_credits_used=0,
            translation_credits_used=0,
        )
        creator.set_password("pw")
        member = db.User(
            username="route-member",
            email="route-member@siddhasagaram.in",
            organization_id=org.id,
            ocr_credits_used=0,
            translation_credits_used=0,
        )
        member.set_password("pw")
        if p2_role:
            member.roles.append(p2_role)
        session.add_all([creator, member])
        session.flush()
        session.add_all([
            db.UserGroups(user_id=creator.id, group_id=org.id),
            db.UserGroups(user_id=member.id, group_id=org.id),
        ])

        board = session.query(db.Board).first()
        created_board = False
        if not board:
            board = db.Board(title="Route Actor Board")
            session.add(board)
            session.flush()
            created_board = True

        status = session.query(db.PageStatus).first()
        project = db.Project(
            slug="route-actor-project",
            display_title="Route Actor Project",
            creator_id=creator.id,
            board_id=board.id,
        )
        project.groups.append(org)
        session.add(project)
        session.flush()

        page = db.Page(project_id=project.id, order=1, slug="1", status_id=status.id)
        page_batch = db.Page(project_id=project.id, order=2, slug="2", status_id=status.id)
        session.add_all([page, page_batch])
        session.flush()

        rev = db.Revision(
            project_id=project.id,
            page_id=page.id,
            author_id=creator.id,
            status_id=status.id,
            content="Source sanskrit text",
            summary="seed",
        )
        session.add(rev)
        session.commit()

        creator_id = creator.id
        member_id = member.id
        project_id = project.id
        project_slug = project.slug
        page_slug = page.slug
        org_id = org.id

    mock_ocr_resp = OcrResponse(
        text_content="Extracted line",
        bounding_boxes=[(0.0, 0.0, 100.0, 50.0, "Extracted line")],
        blocks=[],
        content_format="blocks",
        page_width=200,
        page_height=300,
    )

    try:
        with flask_app.app_context():
            member_user = get_session().query(db.User).get(member_id)
        member_client = flask_app.test_client(user=member_user)

        # 1. Single-page OCR & translation attribute credits to member, not creator
        with patch("kalanjiyam.views.proofing.page.get_page_image_filepath", return_value=None), \
             patch("kalanjiyam.utils.ocr_runner.run_ocr", return_value=mock_ocr_resp), \
             patch("kalanjiyam.views.proofing.page._translate_html_content", return_value="Translated"):
            resp_ocr = member_client.get(f"/api/ocr/{project_slug}/{page_slug}/?engine=gemma_ocr&language=sa")
            assert resp_ocr.status_code == 200

            resp_tr = member_client.post(
                f"/api/translate/{project_slug}/{page_slug}/",
                json={"source_lang": "sa", "target_lang": "en", "engine": "indictrans3", "content": "<p>Text</p>"},
            )
            assert resp_tr.status_code == 200

        with flask_app.app_context():
            s = get_session()
            s.expire_all()
            c_ref = s.query(db.User).get(creator_id)
            m_ref = s.query(db.User).get(member_id)
            assert c_ref.ocr_credits_used == 0
            assert c_ref.translation_credits_used == 0
            assert m_ref.ocr_credits_used == 1
            assert m_ref.translation_credits_used == 1

        # 2. Batch routes forward user_id=member_id
        with patch("kalanjiyam.views.proofing.project.ocr_tasks.run_ocr_for_project", return_value=MagicMock(id="t1")) as m_ocr_proj, \
             patch("kalanjiyam.views.proofing.project.ocr_tasks.run_enhanced_ocr_for_project", return_value=MagicMock(id="t2")) as m_eocr_proj, \
             patch("kalanjiyam.tasks.translation.run_translation_for_project", return_value=MagicMock(id="t3")) as m_tr_proj, \
             patch("kalanjiyam.tasks.s3_batch.run_multi_batch_operation.apply_async", return_value=MagicMock(id="t4")) as m_mb, \
             patch("kalanjiyam.utils.ocr_client.get_available_engines", return_value={"status": "ok", "engines": ["dots-ocr", "gemma-ocr"]}), \
             patch("kalanjiyam.views.proofing.project.redis_client") as mock_redis:
            mock_redis.get.return_value = None
            mock_redis.scan_iter.return_value = []

            member_client.post(f"/proofing/{project_slug}/batch-ocr", data={"engine": "2", "language": "sa"})
            assert m_ocr_proj.call_args.kwargs.get("user_id") == member_id

            member_client.post(f"/proofing/{project_slug}/batch-enhanced-ocr", data={"engine": "dots_ocr", "profile": "hybrid_binarization"})
            assert m_eocr_proj.call_args.kwargs.get("user_id") == member_id

            member_client.post(f"/proofing/{project_slug}/batch-translate", data={"source_lang": "sa", "target_lang": "en", "engine": "indictrans3"})
            assert m_tr_proj.call_args.kwargs.get("user_id") == member_id

            resp_mb = member_client.post(
                "/proofing/multi-batch/run",
                json={"project_ids": [project_id], "do_ocr": True, "do_translate": True},
            )
            assert resp_mb.status_code == 200
            assert m_mb.call_args.kwargs.get("kwargs", {}).get("user_id") == member_id

        # 3. Task wrappers forward user_id=member_id to page tasks / inner runners
        with flask_app.app_context():
            proj_obj = get_session().query(db.Project).get(project_id)

        with patch("kalanjiyam.tasks.ocr.run_ocr_for_page.s") as s_ocr, \
             patch("kalanjiyam.tasks.ocr.group", side_effect=lambda gen: (list(gen), MagicMock())[1]):
            run_ocr_for_project("testing", proj_obj, engine="dots_ocr", user_id=member_id)
            assert s_ocr.call_args.kwargs.get("user_id") == member_id

        with patch("kalanjiyam.tasks.ocr.run_enhanced_ocr_for_page.s") as s_eocr, \
             patch("kalanjiyam.tasks.ocr.group", side_effect=lambda gen: (list(gen), MagicMock())[1]):
            run_enhanced_ocr_for_project("testing", proj_obj, engine="dots_ocr", user_id=member_id)
            assert s_eocr.call_args.kwargs.get("user_id") == member_id

        with patch("kalanjiyam.tasks.translation.run_translation_for_page.s") as s_tr, \
             patch("kalanjiyam.tasks.translation.group", side_effect=lambda gen: (list(gen), MagicMock())[1]):
            run_translation_for_project("testing", proj_obj, user_id=member_id)
            assert s_tr.call_args.kwargs.get("user_id") == member_id

        with flask_app.app_context():
            from kalanjiyam.models.batch import BatchItem, BatchJob
            s = get_session()
            mb_job = BatchJob(target_uri="ui://multi-batch", status="IN_PROGRESS", job_type="MULTI_BATCH")
            s.add(mb_job)
            s.flush()
            mb_item = BatchItem(job_id=mb_job.id, file_path=project_slug, project_id=project_id, status="PENDING", total_pages=1)
            s.add(mb_item)
            s.commit()
            mb_job_id = mb_job.id

        with patch("kalanjiyam.tasks.ocr._run_ocr_for_page_inner") as inner_ocr, \
             patch("kalanjiyam.tasks.translation._run_translation_for_page_inner") as inner_tr, \
             patch("redis.Redis.from_url") as mock_r:
            mock_r.return_value.get.return_value = None
            run_multi_batch_operation(
                batch_job_id=mb_job_id,
                project_ids=[project_id],
                do_ocr=True,
                do_translate=True,
                user_id=member_id,
            )
            assert any(c.kwargs.get("user_id") == member_id for c in inner_ocr.call_args_list)
            assert any(c.kwargs.get("user_id") == member_id for c in inner_tr.call_args_list)
    finally:
        with flask_app.app_context():
            from kalanjiyam.models.batch import BatchItem, BatchJob, BatchOcrPage
            s = get_session()
            item_ids = [i.id for i in s.query(BatchItem).filter_by(project_id=project_id).all()]
            if item_ids:
                s.query(BatchOcrPage).filter(BatchOcrPage.batch_item_id.in_(item_ids)).delete(synchronize_session=False)
                job_ids = [i.job_id for i in s.query(BatchItem).filter(BatchItem.id.in_(item_ids)).all()]
                s.query(BatchItem).filter(BatchItem.id.in_(item_ids)).delete(synchronize_session=False)
                if job_ids:
                    s.query(BatchJob).filter(BatchJob.id.in_(job_ids)).delete(synchronize_session=False)
            s.query(db.Revision).filter_by(project_id=project_id).delete(synchronize_session=False)
            s.query(db.PageVersion).filter(db.PageVersion.page_id.in_(s.query(db.Page.id).filter_by(project_id=project_id))).delete(synchronize_session=False)
            s.query(db.Page).filter_by(project_id=project_id).delete(synchronize_session=False)
            p_del = s.query(db.Project).get(project_id)
            if p_del:
                s.delete(p_del)
            s.query(db.UserGroups).filter_by(group_id=org_id).delete(synchronize_session=False)
            for uid in (member_id, creator_id):
                u_del = s.query(db.User).get(uid)
                if u_del:
                    s.delete(u_del)
            o_del = s.query(db.Group).get(org_id)
            if o_del:
                s.delete(o_del)
            if created_board:
                b_del = s.query(db.Board).get(board.id)
                if b_del:
                    s.delete(b_del)
            s.commit()

