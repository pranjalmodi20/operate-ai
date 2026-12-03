from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import logger
from app.domain.intelligence import calculate_event
from app.persistence.identity import utcnow
from app.persistence.intelligence import DomainEvent

MAX_ATTEMPTS = 6

Processor = Callable[[Session, DomainEvent], None]


def process_next(db: Session, processor: Processor = calculate_event) -> bool:
    now = utcnow()
    event = db.scalar(
        select(DomainEvent)
        .where(
            DomainEvent.processed_at.is_(None),
            DomainEvent.dead_at.is_(None),
            DomainEvent.available_at <= now,
        )
        .order_by(DomainEvent.available_at, DomainEvent.created_at, DomainEvent.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if event is None:
        return False

    event.attempts += 1
    try:
        with db.begin_nested():
            processor(db, event)
            db.flush()
    except Exception as error:
        event.error_code = "intelligence_calculation_failed"
        if event.attempts >= MAX_ATTEMPTS:
            event.dead_at = utcnow()
        else:
            event.available_at = utcnow() + timedelta(seconds=min(300, 2**event.attempts))
        logger.warning(
            "intelligence_event_failed",
            extra={
                "exception_type": type(error).__name__,
                "event_attempt": event.attempts,
                "sqlstate": getattr(getattr(error, "orig", None), "sqlstate", None),
            },
        )
    else:
        event.error_code = None
        event.processed_at = utcnow()
    return True


def drain(engine, limit: int = 100) -> int:
    processed = 0
    for _ in range(limit):
        with Session(engine) as db, db.begin():
            if not process_next(db):
                break
            processed += 1
    return processed
