from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from hashlib import sha256
from secrets import token_urlsafe

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.persistence.identity import AuthSession, EmailChallenge, RefreshToken, User, utcnow

passwords = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, type=Type.ID)


class IdentityError(Exception):
    def __init__(self, status: int, code: str, message: str, retry_after: int | None = None):
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


def unauthorized() -> IdentityError:
    return IdentityError(401, "session_required", "Sign in to continue.")


def invalid_link() -> IdentityError:
    return IdentityError(400, "invalid_link", "This link is invalid or expired. Request a new one.")


def new_token() -> str:
    return token_urlsafe(32)


def digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


@cache
def dummy_hash() -> str:
    return passwords.hash(new_token())


def matches_password(password_hash: str, password: str) -> bool:
    try:
        return passwords.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        return False


def register(db: Session, name: str, email: str, password: str) -> User:
    user = db.scalars(
        insert(User)
        .values(name=name, email=email, password_hash=passwords.hash(password))
        .on_conflict_do_nothing(index_elements=[User.email])
        .returning(User)
    ).one_or_none()
    if user is None:
        raise IdentityError(409, "email_in_use", "An account already uses this email.")
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    if not matches_password(user.password_hash if user else dummy_hash(), password) or (
        user is None or user.status != "active"
    ):
        raise IdentityError(401, "invalid_credentials", "The email or password is incorrect.")
    if passwords.check_needs_rehash(user.password_hash):
        user.password_hash = passwords.hash(password)
    return user


@dataclass(frozen=True)
class SessionTokens:
    access: str
    refresh: str
    expires_at: datetime


def issue_tokens(db: Session, session: AuthSession, access_seconds: int) -> SessionTokens:
    access, refresh = new_token(), new_token()
    session.access_digest = digest(access)
    session.access_expires_at = min(
        utcnow() + timedelta(seconds=access_seconds), session.expires_at
    )
    db.add(session)
    db.flush()
    db.add(RefreshToken(digest=digest(refresh), session_id=session.id))
    return SessionTokens(access, refresh, session.expires_at)


def start_session(
    db: Session, user: User, access_seconds: int, refresh_seconds: int
) -> SessionTokens:
    session = AuthSession(user_id=user.id, expires_at=utcnow() + timedelta(seconds=refresh_seconds))
    return issue_tokens(db, session, access_seconds)


def current_user(db: Session, raw_access: str | None, *, lock: bool = False) -> User:
    if raw_access is None or len(raw_access) != 43:
        raise unauthorized()
    query = (
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            AuthSession.access_digest == digest(raw_access),
            AuthSession.access_expires_at > utcnow(),
            AuthSession.expires_at > utcnow(),
            AuthSession.revoked_at.is_(None),
            User.status == "active",
        )
    )
    if lock and db.scalar(query.with_for_update(of=User)) is None:
        raise unauthorized()
    # A concurrent rotation or logout can change the session while the account lock is acquired.
    user = db.scalar(query)
    if user is None:
        raise unauthorized()
    return user


def refresh_session(db: Session, raw_refresh: str | None, access_seconds: int) -> SessionTokens:
    if raw_refresh is None or len(raw_refresh) != 43:
        raise unauthorized()
    token_digest = digest(raw_refresh)
    account_id = db.scalar(
        select(AuthSession.user_id)
        .join(RefreshToken, RefreshToken.session_id == AuthSession.id)
        .where(RefreshToken.digest == token_digest)
    )
    if account_id is None:
        raise unauthorized()
    user = db.get(User, account_id, with_for_update=True)
    if user is None or user.status != "active":
        raise unauthorized()
    token = db.get(RefreshToken, token_digest)
    session = db.get(AuthSession, token.session_id, with_for_update=True) if token else None
    now = utcnow()
    if session is None or session.revoked_at is not None or session.expires_at <= now:
        raise unauthorized()
    if token.used_at is not None:
        session.revoked_at = now
        db.commit()
        raise unauthorized()
    token.used_at = now
    return issue_tokens(db, session, access_seconds)


def revoke_session(db: Session, raw_refresh: str | None, raw_access: str | None) -> None:
    conditions = []
    if raw_refresh and len(raw_refresh) == 43:
        conditions.append(
            AuthSession.id.in_(
                select(RefreshToken.session_id).where(RefreshToken.digest == digest(raw_refresh))
            )
        )
    if raw_access and len(raw_access) == 43:
        conditions.append(AuthSession.access_digest == digest(raw_access))
    if conditions:
        db.execute(
            update(AuthSession)
            .where(or_(*conditions), AuthSession.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )


def issue_password_reset(db: Session, user: User) -> str:
    token = new_token()
    db.add(
        EmailChallenge(
            digest=digest(token),
            user_id=user.id,
            purpose="reset",
            expires_at=utcnow() + timedelta(minutes=30),
        )
    )
    return token


def redeem_password_reset(db: Session, raw_token: str, password: str) -> None:
    token_digest = digest(raw_token)
    user_id = db.scalar(select(EmailChallenge.user_id).where(EmailChallenge.digest == token_digest))
    if user_id is None:
        raise invalid_link()
    user = db.get(User, user_id, with_for_update=True)
    token = db.get(EmailChallenge, token_digest)
    now = utcnow()
    if (
        user is None
        or user.status != "active"
        or token is None
        or token.purpose != "reset"
        or token.used_at is not None
        or token.expires_at <= now
    ):
        raise invalid_link()
    replace_password(db, user, password)


def replace_password(db: Session, user: User, password: str) -> None:
    user.password_hash = passwords.hash(password)
    now = utcnow()
    db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.execute(
        update(EmailChallenge)
        .where(
            EmailChallenge.user_id == user.id,
            EmailChallenge.purpose == "reset",
            EmailChallenge.used_at.is_(None),
        )
        .values(used_at=now)
    )
