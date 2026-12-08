from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth_security import BrowserAuth
from app.domain import identity
from app.domain.account_mail import deliver_password_reset
from app.domain.auth_rate_limit import consume_limits
from app.persistence.identity import User

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Password = Annotated[str, Field(min_length=1, max_length=128)]
NewPassword = Annotated[str, Field(min_length=12, max_length=128)]
Token = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    @model_validator(mode="before")
    @classmethod
    def reject_null_bytes(cls, data):
        pending = [data]
        while pending:
            value = pending.pop()
            if isinstance(value, str) and "\x00" in value:
                raise ValueError("Request text contains a null character.")
            if isinstance(value, dict):
                pending.extend(value)
                pending.extend(value.values())
            elif isinstance(value, list):
                pending.extend(value)
        return data


class EmailInput(Input):
    email: Annotated[EmailStr, Field(max_length=254)]

    @property
    def normalized_email(self) -> str:
        return self.email.casefold()


class Credentials(EmailInput):
    password: Password


class Registration(EmailInput):
    name: Name
    password: NewPassword


class Reset(Input):
    token: Token
    new_password: NewPassword


class PasswordChange(Input):
    current_password: Password
    new_password: NewPassword


class ProfileChange(Input):
    name: Name


class Profile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    email: str
    status: Literal["active", "disabled"]
    email_verified_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CsrfProof(BaseModel):
    csrf_token: str


def get_db(request: Request) -> Iterator[Session]:
    with Session(request.app.state.database_engine, expire_on_commit=False) as db:
        yield db


def get_auth(request: Request) -> BrowserAuth:
    return request.app.state.browser_auth


Database = Annotated[Session, Depends(get_db)]
Auth = Annotated[BrowserAuth, Depends(get_auth)]


def require_csrf(request: Request, auth: Auth) -> None:
    auth.require_csrf(request)


csrf_protected = [Depends(require_csrf)]


def throttle(
    request: Request,
    action: str,
    ip_limit: int,
    account: tuple[str, int] | None = None,
    seconds: int = 900,
) -> None:
    host = request.client.host if request.client else "unknown"
    subjects = [(f"ip:{host}", ip_limit)]
    if account:
        name, limit = account
        subjects.append((f"account:{name}", limit))
    consume_limits(
        request.app.state.database_engine, get_auth(request).key, action, subjects, seconds
    )


@router.get("/csrf")
def csrf(request: Request, response: Response, auth: Auth) -> CsrfProof:
    return CsrfProof(csrf_token=auth.issue_csrf(request, response))


@router.post("/register", status_code=201, dependencies=csrf_protected)
def register(
    data: Registration, request: Request, response: Response, db: Database, auth: Auth
) -> Profile:
    throttle(request, "register", 10)
    user = identity.register(db, data.name, data.normalized_email, data.password)
    establish_browser_session(request, response, db, auth, user)
    return Profile.model_validate(user)


def establish_browser_session(
    request: Request, response: Response, db: Session, auth: BrowserAuth, user: User
) -> None:
    identity.revoke_session(
        db, auth.cookie(request, auth.refresh), auth.cookie(request, auth.access)
    )
    tokens = identity.start_session(
        db, user, auth.settings.access_token_seconds, auth.settings.refresh_token_seconds
    )
    db.commit()
    auth.set_session(response, tokens)


@router.post("/login", dependencies=csrf_protected)
def login(
    data: Credentials, request: Request, response: Response, db: Database, auth: Auth
) -> Profile:
    throttle(request, "login", 20, (data.normalized_email, 8))
    user = identity.authenticate(db, data.normalized_email, data.password)
    establish_browser_session(request, response, db, auth, user)
    return Profile.model_validate(user)


@router.get("/session")
def session(request: Request, db: Database, auth: Auth) -> Profile:
    return Profile.model_validate(identity.current_user(db, auth.cookie(request, auth.access)))


@router.post("/refresh", status_code=204, dependencies=csrf_protected)
def refresh(request: Request, response: Response, db: Database, auth: Auth) -> None:
    throttle(request, "refresh", 60, seconds=60)
    tokens = identity.refresh_session(
        db, auth.cookie(request, auth.refresh), auth.settings.access_token_seconds
    )
    db.commit()
    auth.set_session(response, tokens)


@router.post("/logout", status_code=204, dependencies=csrf_protected)
def logout(request: Request, response: Response, db: Database, auth: Auth) -> None:
    identity.revoke_session(
        db, auth.cookie(request, auth.refresh), auth.cookie(request, auth.access)
    )
    db.commit()
    auth.clear_session(response)


@router.post("/password-reset/request", status_code=202, dependencies=csrf_protected)
def password_reset_request(
    data: EmailInput, request: Request, tasks: BackgroundTasks, db: Database, auth: Auth
) -> dict[str, str]:
    throttle(request, "reset_request", 15, (data.normalized_email, 4))
    user = db.scalar(select(User).where(User.email == data.normalized_email).with_for_update())
    if user and user.status == "active":
        token = identity.issue_password_reset(db, user)
        db.commit()
        tasks.add_task(deliver_password_reset, auth.settings, user.email, token)
    return {"status": "accepted"}


@router.post("/password-reset/confirm", status_code=204, dependencies=csrf_protected)
def password_reset_confirm(data: Reset, request: Request, db: Database) -> None:
    throttle(request, "reset_confirm", 20)
    identity.redeem_password_reset(db, data.token, data.new_password)
    db.commit()


@router.patch("/profile", dependencies=csrf_protected)
def update_profile(data: ProfileChange, request: Request, db: Database, auth: Auth) -> Profile:
    user = identity.current_user(db, auth.cookie(request, auth.access), lock=True)
    user.name = data.name
    db.commit()
    return Profile.model_validate(user)


@router.post("/password", status_code=204, dependencies=csrf_protected)
def change_password(
    data: PasswordChange, request: Request, response: Response, db: Database, auth: Auth
) -> None:
    # Resolve the account before the throttling transaction, then revalidate it under its lock.
    user = identity.current_user(db, auth.cookie(request, auth.access))
    user_id = str(user.id)
    db.rollback()
    throttle(request, "password_change", 20, (user_id, 8))
    user = identity.current_user(db, auth.cookie(request, auth.access), lock=True)
    if not identity.matches_password(user.password_hash, data.current_password):
        raise identity.IdentityError(
            400, "password_incorrect", "The current password is incorrect."
        )
    identity.replace_password(db, user, data.new_password)
    db.commit()
    auth.clear_session(response)
