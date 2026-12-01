from datetime import timedelta
from hmac import digest
from math import ceil

from sqlalchemy import case
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.domain.identity import IdentityError
from app.persistence.identity import AuthRateLimit, utcnow


def consume_limits(
    engine: Engine, key: bytes, action: str, subjects: list[tuple[str, int]], seconds: int
) -> None:
    now = utcnow()
    reset_at = now + timedelta(seconds=seconds)
    retry_after = 0
    with Session(engine) as db, db.begin():
        for subject, limit in subjects:
            expired = AuthRateLimit.expires_at <= now
            insert_bucket = insert(AuthRateLimit).values(
                key_digest=digest(key, f"{action}:{subject}".encode(), "sha256").hex(),
                count=1,
                expires_at=reset_at,
            )
            count, expiry = db.execute(
                insert_bucket.on_conflict_do_update(
                    index_elements=[AuthRateLimit.key_digest],
                    set_={
                        "count": case(
                            (expired, 1),
                            (AuthRateLimit.count <= limit, AuthRateLimit.count + 1),
                            else_=AuthRateLimit.count,
                        ),
                        "expires_at": case((expired, reset_at), else_=AuthRateLimit.expires_at),
                    },
                ).returning(AuthRateLimit.count, AuthRateLimit.expires_at)
            ).one()
            if count > limit:
                retry_after = max(retry_after, ceil((expiry - now).total_seconds()))
                break
    if retry_after:
        raise IdentityError(429, "rate_limited", "Too many attempts. Try again later.", retry_after)
