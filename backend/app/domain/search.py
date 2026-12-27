from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain import chat, documents, organizations, projects
from app.persistence.chat import Channel, Message
from app.persistence.documents import Document
from app.persistence.projects import Project
from app.persistence.tasks import Task

RESULTS_PER_TYPE = 5


def search_workspace(db: Session, scope: organizations.Scope, term: str):
    project_scope = projects.visibility(scope)
    project_hits = db.execute(
        select(Project.id, Project.name)
        .where(project_scope, Project.name.icontains(term, autoescape=True))
        .order_by(Project.name, Project.id)
        .limit(RESULTS_PER_TYPE)
    )
    task_hits = db.execute(
        select(Task.id, Task.project_id, Task.title, Project.name.label("project_name"))
        .join(
            Project,
            (Task.project_id == Project.id) & (Task.organization_id == Project.organization_id),
        )
        .where(
            project_scope, Task.deleted_at.is_(None), Task.title.icontains(term, autoescape=True)
        )
        .order_by(Task.title, Task.id)
        .limit(RESULTS_PER_TYPE)
    )
    document_hits = db.execute(
        select(Document.id, Document.title)
        .where(documents.visibility(scope), Document.title.icontains(term, autoescape=True))
        .order_by(Document.title, Document.id)
        .limit(RESULTS_PER_TYPE)
    )
    match_position = func.strpos(func.lower(Message.body), func.lower(term))
    message_hits = db.execute(
        select(
            Message.id,
            Message.channel_id,
            Message.thread_root_id,
            Channel.name,
            func.substr(Message.body, func.greatest(match_position - 24, 1), 160).label("excerpt"),
        )
        .join(
            Channel,
            (Message.channel_id == Channel.id)
            & (Message.organization_id == Channel.organization_id),
        )
        .where(
            chat.visibility(scope),
            Message.deleted_at.is_(None),
            Message.body.icontains(term, autoescape=True),
        )
        .order_by(Message.created_at.desc(), Message.id)
        .limit(RESULTS_PER_TYPE)
    )
    return {
        "projects": [dict(row._mapping) for row in project_hits],
        "tasks": [dict(row._mapping) for row in task_hits],
        "documents": [dict(row._mapping) for row in document_hits],
        "messages": [dict(row._mapping) for row in message_hits],
    }
