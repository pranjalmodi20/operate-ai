from time import monotonic

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logging import logger
from app.domain import agents, integrations, projects
from app.domain.identity import IdentityError
from app.integrations.github import Unavailable
from app.persistence.identity import utcnow
from app.persistence.integrations import Source


def sync_one(business, settings, provider, coordinates):
    source_id, organization_id, user_id, project_id = coordinates
    with Session(business) as db, db.begin():
        scope, _ = agents.authorize(db, organization_id, user_id)
        projects.authorize(db, scope, project_id)
        connection = integrations.connection(db, scope, lock=True)
        row = db.scalar(
            integrations.source_rows(db, scope)
            .where(
                Source.id == source_id,
                Source.project_id == project_id,
                Source.next_at <= utcnow(),
            )
            .with_for_update(of=Source, skip_locked=True)
        )
        if row is not None:
            integrations.sync(db, connection, row, settings, provider)


def drain(control, business, settings):
    try:
        provider = integrations.client(settings)
    except Unavailable:
        return 0
    with Session(control) as db:
        rows = db.execute(text("SELECT * FROM public.integration_due_sources()")).all()
    deadline = monotonic() + 30
    count = 0
    for row in rows:
        if monotonic() >= deadline:
            break
        try:
            sync_one(business, settings, provider, row)
        except IdentityError:
            with Session(control) as db, db.begin():
                db.execute(text("SELECT public.defer_integration_source(:id)"), {"id": row[0]})
        except Exception as exc:
            logger.warning("integration_sync_failed", extra={"exception_type": type(exc).__name__})
            with Session(control) as db, db.begin():
                db.execute(text("SELECT public.defer_integration_source(:id)"), {"id": row[0]})
        count += 1
    return count
