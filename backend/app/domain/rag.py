import re
from uuid import UUID

from sqlalchemy import func, select, text

from app.ai import rag as ai
from app.ai.providers import ProviderError
from app.domain import organizations, projects
from app.persistence.projects import Project
from app.persistence.rag import RagSource, RagThread
from app.persistence.tasks import Task

INSUFFICIENT = "I don’t have enough supporting information in the sources you can access."
WITHDRAWN = "The sources for this answer changed or are no longer available."
DISABLED = "Workspace retrieval is disabled for this deployment."

AUTHORIZED = """
    FROM rag_chunks c JOIN rag_sources s
      ON (s.organization_id, s.source_type, s.source_id) =
         (c.organization_id, c.source_type, c.source_id)
    WHERE c.organization_id = :org AND c.space = :space
      AND (CAST(:project AS uuid) IS NULL OR c.project_id = CAST(:project AS uuid))
      AND s.state = 'ready' AND NOT s.deleted AND s.space = c.space
      AND s.revision = c.source_version AND s.indexed_revision = s.revision
      AND s.access_resource = c.access_resource AND s.project_id IS NOT DISTINCT FROM c.project_id
      AND public.rag_can_read(
          c.organization_id, c.project_id, c.source_type, c.access_resource, :actor
      )
"""
LEXICAL = text(f"""
    SELECT c.id, c.label, c.locator, c.content, c.source_type, c.source_id
    {AUTHORIZED}
    AND c.search @@ to_tsquery('simple', :terms)
    ORDER BY ts_rank_cd(c.search, to_tsquery('simple', :terms)) DESC, c.id
    LIMIT 12
""")
HYBRID = text(f"""
    WITH allowed AS NOT MATERIALIZED (SELECT c.* {AUTHORIZED}),
    lexical AS (
      SELECT id, row_number() OVER (ORDER BY score DESC, id) AS position
      FROM (
        SELECT id, ts_rank_cd(search, to_tsquery('simple', nullif(:terms, ''))) AS score
        FROM allowed WHERE search @@ to_tsquery('simple', nullif(:terms, ''))
        ORDER BY score DESC, id LIMIT 12
      ) candidates
    ),
    semantic AS (
      SELECT id, row_number() OVER (ORDER BY distance, id) AS position
      FROM (
        SELECT id, embedding <=> CAST(:embedding AS vector) AS distance
        FROM allowed
        WHERE embedding IS NOT NULL AND CAST(:embedding AS vector) IS NOT NULL
          AND (embedding <=> CAST(:embedding AS vector)) <= 0.50
        ORDER BY distance, id LIMIT 12
      ) candidates
    ),
    ranked AS (
      SELECT coalesce(l.id, s.id) AS id,
        coalesce(1.0 / (25 + l.position), 0) + coalesce(1.0 / (25 + s.position), 0) AS score
      FROM lexical l FULL OUTER JOIN semantic s ON l.id = s.id
    )
    SELECT c.id, c.label, c.locator, c.content, c.source_type, c.source_id
    FROM ranked r JOIN allowed c ON c.id = r.id ORDER BY r.score DESC, c.id LIMIT 12
""")
PREVIEW = text(f"""
    SELECT c.id, c.label, c.locator, c.content, c.source_type, c.source_id
    {AUTHORIZED} AND c.id = ANY(CAST(:ids AS uuid[]))
""")


def params(scope, project, settings):
    return {
        "org": scope.organization.id,
        "project": project,
        "actor": scope.membership.user_id,
        "space": ai.space(settings),
    }


def query_embedding(settings, question, embedder=None):
    if ai.space(settings) == ai.KEYWORD_SPACE:
        return None
    try:
        return ai.literal((embedder or ai.Embeddings(settings)).embed([question])[0])
    except (ProviderError, IndexError):
        # The configured index still has a keyword projection when the embedding service is down.
        return None


def search(db, scope, project, settings, question, embedding):
    terms = ai.keywords(question)
    query = params(scope, project, settings) | {"terms": terms}
    if embedding is None:
        return db.execute(LEXICAL, query).all() if terms else []
    return db.execute(HYBRID, query | {"embedding": embedding}).all()


def previews(db, scope, project, settings, ids):
    if not settings.rag_enabled or not ids:
        return {}
    rows = db.execute(PREVIEW, params(scope, project, settings) | {"ids": ids})
    return {str(row.id): row for row in rows}


def citation(row):
    return {
        "id": str(row.id),
        "label": row.label,
        "locator": row.locator,
        "source_type": row.source_type,
        "source_id": str(row.source_id),
    }


def thread_filter(scope):
    return (
        RagThread.organization_id == scope.organization.id,
        RagThread.user_id == scope.membership.user_id,
        func.public.rag_can_read(
            RagThread.organization_id,
            RagThread.project_id,
            "thread",
            RagThread.id,
            scope.membership.user_id,
        ),
    )


def thread(db, scope, id):
    row = db.scalar(select(RagThread).where(RagThread.id == id, *thread_filter(scope)))
    if row is None:
        raise organizations.missing()
    if row.project_id:
        projects.authorize(db, scope, row.project_id)
    return row


def status(db, scope, settings, project):
    query = select(RagSource.state, RagSource.space, func.count()).where(
        RagSource.organization_id == scope.organization.id,
        ~RagSource.deleted,
        func.public.rag_can_read(
            RagSource.organization_id,
            RagSource.project_id,
            RagSource.source_type,
            RagSource.access_resource,
            scope.membership.user_id,
        ),
    )
    if project is not None:
        query = query.where(RagSource.project_id == project)
    result = {"ready": 0, "indexing": 0, "failed": 0}
    for state, space, count in db.execute(query.group_by(RagSource.state, RagSource.space)):
        category = (
            state if space == ai.space(settings) and state in ("ready", "failed") else "indexing"
        )
        result[category] += count
    return result


def intent(question):
    question = question.casefold()
    if re.search(
        r"\b(meeting|transcript|messages?|comments?|notes|documents?|handbook|discussed|suggested)\b",
        question,
    ):
        return None
    if re.search(r"\b(deadlines?|due dates?|when (?:is|are) .*due)\b", question):
        return "task_dates" if re.search(r"\btasks?\b", question) else "project_dates"
    if re.search(r"\b(completion percent(?:age)?|percent complete|progress)\b", question):
        return "progress"
    if re.search(r"\b(how many|count|number of)\b", question) and re.search(
        r"\btasks?\b", question
    ):
        if re.search(r"\b(complete|completed|done|finished)\b", question):
            return "completed"
        if re.search(r"\b(open|active|remaining|incomplete)\b", question):
            return "open"
        return "count"
    return None


def exact(db, scope, project, mode):
    visible_projects = select(Project.id).where(projects.visibility(scope))
    label = "Accessible projects"
    if project:
        target = projects.authorize(db, scope, project).project
        visible_projects = visible_projects.where(Project.id == project)
        label = target.name
    else:
        visible_projects = visible_projects.where(Project.archived_at.is_(None))
    if mode == "project_dates":
        rows = db.execute(
            select(Project.name, Project.deadline)
            .where(Project.id.in_(visible_projects))
            .order_by(Project.deadline, Project.id)
            .limit(13)
        ).all()
        if not rows:
            return [INSUFFICIENT]
        values = [f"{name} is due {day.isoformat()}." for name, day in rows[:12]]
        return values + (["Select a project to narrow the results."] if len(rows) > 12 else [])
    filter_tasks = (
        Task.organization_id == scope.organization.id,
        Task.project_id.in_(visible_projects),
        Task.deleted_at.is_(None),
    )
    if mode == "task_dates":
        rows = db.execute(
            select(Task.title, Task.due_date)
            .where(*filter_tasks, Task.due_date.is_not(None))
            .order_by(Task.due_date, Task.id)
            .limit(13)
        ).all()
        if not rows:
            return [INSUFFICIENT]
        values = [f"{name} is due {day.isoformat()}." for name, day in rows[:12]]
        return values + (["Showing the first 12 task deadlines."] if len(rows) > 12 else [])
    total, done, average = db.execute(
        select(
            func.count(Task.id),
            func.count(Task.id).filter(Task.status == "done"),
            func.coalesce(func.avg(Task.completion_percentage), 0),
        ).where(*filter_tasks)
    ).one()
    match mode:
        case "progress":
            return [f"{label} · {round(average)}% complete across {total} tasks ({done} done)."]
        case "completed":
            return [f"{label} · {done} completed tasks."]
        case "open":
            return [f"{label} · {total - done} open tasks."]
        case _:
            return [f"{label} · {total} tasks, {done} complete."]


def select_result(settings, question, evidence, provider=None, *, include_synthesis=False):
    if not evidence:
        return {"kind": "insufficient"}
    synthesis = None
    if provider is None and not settings.ai_provider:
        # Lexical/vector search works in development without an answer model.
        excerpts = [(str(row.id), row.content[:350]) for row in evidence[:3]]
        kind = "matches"
    else:
        excerpts, synthesis = ai.select_excerpts(
            settings, question, evidence, provider, include_synthesis=include_synthesis
        )
        kind = "answer"
    verified = [(id, quote) for id, quote in excerpts if not ai.INJECTION.search(quote)]
    if not verified:
        return {"kind": "insufficient"}
    by_id = {str(row.id): row.content for row in evidence}
    result = {
        "kind": kind,
        "spans": [
            {"id": id, "start": by_id[id].index(quote), "length": len(quote)}
            for id, quote in verified
        ],
    }
    if (
        include_synthesis
        and synthesis
        and excerpts == verified
        and not ai.INJECTION.search(synthesis)
    ):
        sources = {str(row.id): (row.source_type, row.source_id) for row in evidence}
        if len({sources[id] for id, _ in verified}) >= 2:
            result["synthesis"] = synthesis
            result["synthesis_sources"] = list(sources)
    return result


def result_source_ids(result):
    return {UUID(span["id"]) for span in result.get("spans", [])} | {
        UUID(id) for id in result.get("synthesis_sources", [])
    }


def materialize(db, scope, project, settings, result, sources=None):
    kind = result["kind"]
    if kind == "facts":
        return kind, [
            {"text": value, "citation": None} for value in exact(db, scope, project, result["mode"])
        ]
    if kind in ("answer", "matches"):
        spans = result["spans"]
        if sources is None:
            sources = previews(db, scope, project, settings, list(result_source_ids(result)))
        if all(span["id"] in sources for span in spans):
            parts = [
                {
                    "text": sources[span["id"]].content[
                        span["start"] : span["start"] + span["length"]
                    ],
                    "citation": citation(sources[span["id"]]),
                }
                for span in spans
            ]
            if result.get("synthesis") and all(id in sources for id in result["synthesis_sources"]):
                parts.insert(0, {"text": result["synthesis"], "citation": None, "generated": True})
            return kind, parts
        return "withdrawn", [{"text": WITHDRAWN, "citation": None}]
    return kind, [{"text": DISABLED if kind == "disabled" else INSUFFICIENT, "citation": None}]
