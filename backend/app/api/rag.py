import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import AfterValidator, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.ai.providers import ProviderError
from app.api.auth import Database, Input, csrf_protected
from app.api.organizations import Actor, ReadScope, WriteScope
from app.core.logging import logger
from app.domain import organizations, projects, rag
from app.domain.auth_rate_limit import consume_limits
from app.domain.identity import IdentityError, current_user
from app.persistence.rag import RagThread, RagTurn

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/assistant", tags=["Assistant"])


def valid_text(value: str) -> str:
    if any(ord(char) < 32 and char not in "\n\t\r" for char in value):
        raise ValueError("Question contains invalid characters.")
    return value


class NewThread(Input):
    project_id: UUID | None = None


class Question(Input):
    question: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=2, max_length=1200),
        AfterValidator(valid_text),
    ]


@router.get("/threads")
def list_threads(db: Database, scope: ReadScope, page: Annotated[int, Query(ge=1, le=1000)] = 1):
    title = (
        select(RagTurn.question)
        .where(RagTurn.thread_id == RagThread.id)
        .order_by(
            RagTurn.created_at,
            RagTurn.id,
        )
        .limit(1)
        .scalar_subquery()
    )
    rows = db.execute(
        select(RagThread.id, RagThread.project_id, title.label("title"))
        .where(*rag.thread_filter(scope))
        .order_by(RagThread.created_at.desc(), RagThread.id)
        .offset((page - 1) * 30)
        .limit(31)
    ).all()
    return {
        "items": [
            {"id": entry.id, "project_id": entry.project_id, "title": entry.title}
            for entry in rows[:30]
        ],
        "has_more": len(rows) > 30,
    }


@router.post("/threads", status_code=201, dependencies=csrf_protected)
def create_thread(data: NewThread, db: Database, scope: WriteScope, actor: Actor):
    if data.project_id:
        projects.authorize(db, scope, data.project_id)
    row = RagThread(
        organization_id=scope.organization.id, user_id=actor.id, project_id=data.project_id
    )
    db.add(row)
    db.commit()
    return {"id": row.id, "project_id": row.project_id, "title": None}


@router.get("/threads/{thread_id}")
def history(
    thread_id: UUID,
    db: Database,
    scope: ReadScope,
    request: Request,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
):
    row = rag.thread(db, scope, thread_id)
    turns = db.scalars(
        select(RagTurn)
        .where(RagTurn.thread_id == row.id)
        .order_by(RagTurn.created_at.desc(), RagTurn.id.desc())
        .offset((page - 1) * 25)
        .limit(26)
    ).all()
    settings = request.app.state.settings
    source_ids = {id for turn in turns[:25] for id in rag.result_source_ids(turn.result)}
    sources = rag.previews(db, scope, row.project_id, settings, list(source_ids))
    items = []
    for turn in reversed(turns[:25]):
        kind, parts = rag.materialize(db, scope, row.project_id, settings, turn.result, sources)
        items.append({"id": turn.id, "question": turn.question, "kind": kind, "parts": parts})
    return {"items": items, "has_more": len(turns) > 25, "project_id": row.project_id}


@router.get("/sources/{chunk_id}")
def preview(chunk_id: UUID, db: Database, scope: ReadScope, request: Request):
    settings = request.app.state.settings
    row = rag.previews(db, scope, None, settings, [chunk_id]).get(str(chunk_id))
    if row is None:
        raise organizations.missing()
    return rag.citation(row) | {"content": row.content}


@router.get("/index")
def index(db: Database, scope: ReadScope, request: Request, project_id: UUID | None = None):
    if project_id:
        projects.authorize(db, scope, project_id)
    settings = request.app.state.settings
    return {"enabled": settings.rag_enabled} | rag.status(db, scope, settings, project_id)


def event(type, **fields):
    return json.dumps({"type": type, **fields}, ensure_ascii=False) + "\n"


def context(db, access, workspace, thread_id):
    actor = current_user(db, access)
    organizations.identify(db, actor)
    scope = organizations.authorize(db, actor, workspace)
    return scope, rag.thread(db, scope, thread_id)


def answer(application, access, workspace, thread_id, question):
    yield event("status", message="Looking up authorized workspace information…")
    engine = application.state.database_engine
    settings = application.state.settings
    try:
        mode = rag.intent(question)
        if mode:
            result = {"kind": "facts", "mode": mode}
        elif not settings.rag_enabled:
            result = {"kind": "disabled"}
        else:
            embedding = rag.query_embedding(settings, question, application.state.rag_embedder)
            with Session(engine) as db:
                scope, thread = context(db, access, workspace, thread_id)
                evidence = rag.search(db, scope, thread.project_id, settings, question, embedding)
            if evidence:
                yield event("status", message="Verifying source excerpts…")
            try:
                result = rag.select_result(
                    settings,
                    question,
                    evidence,
                    application.state.rag_provider,
                    include_synthesis=True,
                )
            except ValueError:
                result = {"kind": "insufficient"}
        with Session(engine) as db, db.begin():
            scope, thread = context(db, access, workspace, thread_id)
            kind, parts = rag.materialize(db, scope, thread.project_id, settings, result)
            turn = RagTurn(thread_id=thread.id, question=question, result=result)
            db.add(turn)
            db.flush()
            key = str(turn.id)
        for part in parts:
            yield event("part", kind=kind, **part)
        yield event("done", id=key)
    except IdentityError as error:
        yield event("error", message=error.message)
    except ProviderError:
        yield event("error", message="The answer provider is unavailable. Try again.")
    except SQLAlchemyError as error:
        logger.warning("assistant_query_failed", extra={"exception_type": type(error).__name__})
        yield event("error", message="Workspace information could not be loaded. Try again.")


@router.post("/threads/{thread_id}/ask", dependencies=csrf_protected)
def ask(thread_id: UUID, data: Question, db: Database, scope: ReadScope, request: Request):
    rag.thread(db, scope, thread_id)
    workspace, user = scope.organization.id, scope.membership.user_id
    app = request.app
    auth = app.state.browser_auth
    access = auth.cookie(request, auth.access)
    db.commit()
    consume_limits(
        app.state.database_engine,
        auth.key,
        "assistant_question",
        [(f"actor:{user}", 30), (f"organization:{workspace}", 240)],
        3600,
    )
    return StreamingResponse(
        answer(app, access, workspace, thread_id, data.question),
        media_type="application/x-ndjson",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )
