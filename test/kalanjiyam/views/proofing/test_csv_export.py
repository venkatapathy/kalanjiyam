from datetime import datetime, timedelta

from sqlalchemy import event

import kalanjiyam.database as db
from kalanjiyam.queries import get_engine, get_session


def _add_track(session, page, user, title, age_days):
    version = db.PageVersion(
        page_id=page.id,
        version_key=f"chat-structure:user:{user.id}-{age_days}",
        updated_at=datetime.utcnow() - timedelta(days=age_days),
    )
    session.add(version)
    session.flush()
    session.add(
        db.Revision(
            project_id=page.project_id,
            page_id=page.id,
            page_version_id=version.id,
            author_id=user.id,
            status_id=page.status_id,
            content="",
            document={"type": "chat-structure", "entries": [{"heading": title}]},
        )
    )


def test_csv_export_uses_latest_track_per_page(rama_client):
    session = get_session()
    user = session.query(db.User).filter_by(username="u-basic").one()
    status = session.query(db.PageStatus).first()
    board = db.Board(title="csv board")
    session.add(board)
    session.flush()
    project = db.Project(
        slug="csv-book",
        display_title="CSV",
        creator_id=user.id,
        board_id=board.id,
    )
    session.add(project)
    session.flush()
    for n in range(1, 6):
        page = db.Page(project_id=project.id, slug=str(n), order=n, status_id=status.id)
        session.add(page)
        session.flush()
        _add_track(session, page, user, f"old-{n}", age_days=2)
        _add_track(session, page, user, f"new-{n}", age_days=1)
    session.commit()

    statements = []

    def record(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(get_engine(), "before_cursor_execute", record)
    try:
        resp = rama_client.get("/proofing/csv-book/download/csv")
    finally:
        event.remove(get_engine(), "before_cursor_execute", record)

    text = resp.data.decode("utf-8-sig")
    assert resp.status_code == 200
    assert [text.index(f"new-{n}") for n in range(1, 6)] == sorted(
        text.index(f"new-{n}") for n in range(1, 6)
    )
    assert "old-" not in text
    version_queries = [s for s in statements if "FROM proof_page_versions" in s]
    assert len(version_queries) == 1
