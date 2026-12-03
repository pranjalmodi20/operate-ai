from dataclasses import asdict
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import planner, providers
from app.ai import planning_schema as schemas
from app.core.config import Settings
from app.domain import organizations, projects, tasks
from app.domain.identity import IdentityError
from app.persistence.identity import User, utcnow
from app.persistence.organizations import MemberAvailability, Membership, MemberSkill
from app.persistence.planning import PlanningRun


def roster_for(db: Session, organization_id: UUID, ids: list[UUID]) -> list[schemas.TeamMember]:
    rows = db.execute(
        select(Membership.id, User.name, MemberAvailability.weekly_hours)
        .join(User, User.id == Membership.user_id)
        .outerjoin(
            MemberAvailability,
            (MemberAvailability.organization_id == Membership.organization_id)
            & (MemberAvailability.membership_id == Membership.id),
        )
        .where(
            Membership.organization_id == organization_id,
            Membership.id.in_(ids),
            User.status == "active",
        )
    ).all()
    people = {row.id: row for row in rows}
    if people.keys() != set(ids):
        raise IdentityError(
            422, "planner_invalid_roster", "Choose active members of this workspace."
        )
    skills: dict[UUID, list[str]] = {id: [] for id in ids}
    for member_id, skill in db.execute(
        select(MemberSkill.membership_id, MemberSkill.name)
        .where(MemberSkill.organization_id == organization_id, MemberSkill.membership_id.in_(ids))
        .order_by(MemberSkill.name)
    ):
        skills[member_id].append(skill)
    return [
        schemas.TeamMember(
            ref=f"m{index}",
            membership_id=id,
            name=people[id].name,
            skills=skills[id],
            weekly_hours=people[id].weekly_hours,
        )
        for index, id in enumerate(ids, start=1)
    ]


def serialized_roster(roster):
    return [item.model_dump(mode="json") for item in roster]


def get(db: Session, workspace: organizations.Scope, run_id: UUID, *, own: bool) -> PlanningRun:
    query = select(PlanningRun).where(
        PlanningRun.id == run_id, PlanningRun.organization_id == workspace.organization.id
    )
    if own:
        query = query.where(PlanningRun.initiator_id == workspace.membership.user_id)
    run = db.scalar(query)
    if run is None:
        raise organizations.missing()
    return run


def recent(db: Session, workspace: organizations.Scope) -> list[PlanningRun]:
    return list(
        db.scalars(
            select(PlanningRun)
            .where(
                PlanningRun.organization_id == workspace.organization.id,
                PlanningRun.initiator_id == workspace.membership.user_id,
            )
            .order_by(PlanningRun.created_at.desc(), PlanningRun.id.desc())
            .limit(10)
        )
    )


def reserve(
    db: Session,
    workspace: organizations.Scope,
    actor: User,
    data: schemas.Brief,
    settings: Settings,
) -> PlanningRun:
    people = roster_for(db, workspace.organization.id, data.member_ids)
    questions = data.questions()
    run = PlanningRun(
        organization_id=workspace.organization.id,
        initiator_id=actor.id,
        status="clarification" if questions else "running",
        questions=questions,
        input_data=data.model_dump(mode="json"),
        roster=serialized_roster(people),
        model=settings.ai_model if not questions else None,
        provider=settings.ai_provider if not questions else None,
        prompt_version=providers.PROMPT_VERSION,
        attempts=[],
    )
    db.add(run)
    db.flush()
    return run


def cost(attempts: list[providers.Attempt], settings: Settings) -> Decimal | None:
    prices = (settings.ai_input_usd_per_million, settings.ai_output_usd_per_million)
    known = [item.usage for item in attempts if item.usage is not None]
    price_input, price_output = prices
    if not known or price_input is None or price_output is None:
        return None
    return (
        sum((item.input * price_input + item.output * price_output for item in known), Decimal(0))
        / 1_000_000
    )


def generate(run: PlanningRun, settings: Settings, provider: providers.Provider | None) -> dict:
    brief = schemas.Brief.model_validate(run.input_data)
    roster = [schemas.TeamMember.model_validate(item) for item in run.roster]
    changes, attempts = planner.generate(brief, roster, settings, provider)
    return {
        **changes,
        "attempts": [asdict(attempt) for attempt in attempts],
        "estimated_usd": cost(attempts, settings),
        "updated_at": utcnow(),
    }


def validate_current(
    db: Session,
    workspace: organizations.Scope,
    run: PlanningRun,
    plan: schemas.Plan,
):
    if run.status != "draft":
        raise IdentityError(409, "planner_draft_required", "Only a complete draft can be reviewed.")
    brief = schemas.Brief.model_validate(run.input_data)
    roster = roster_for(db, workspace.organization.id, brief.member_ids)
    snapshots = [schemas.TeamMember.model_validate(item).for_provider() for item in run.roster]
    if [item.for_provider() for item in roster] != snapshots:
        raise IdentityError(
            409,
            "planner_roster_changed",
            "Team skills or availability changed. Generate a fresh draft.",
        )
    try:
        return brief, roster, schemas.validate_plan(plan, brief, roster)
    except schemas.InvalidPlan as error:
        raise IdentityError(422, "planner_invalid_plan", str(error)) from None


def save(
    db: Session, workspace: organizations.Scope, run: PlanningRun, plan: schemas.Plan, version: int
):
    if run.approval_id or run.version != version:
        raise IdentityError(409, "planner_version_conflict", "Reload the draft before editing.")
    validate_current(db, workspace, run, plan)
    run.plan = plan.model_dump(mode="json")
    run.version += 1
    run.updated_at = utcnow()


def publish(
    db: Session, workspace: organizations.Scope, actor: User, run: PlanningRun, plan: schemas.Plan
):
    brief, roster, ordered = validate_current(db, workspace, run, plan)
    project = projects.create_project(
        db,
        workspace,
        actor,
        {
            "name": plan.project_name,
            "description": plan.notes(),
            "start_date": brief.start_date,
            "deadline": brief.deadline,
            "priority": "normal",
            "status": "planned",
        },
    )
    db.flush()
    scope = projects.ProjectScope(project, "owner")
    member_map = {item.ref: item.membership_id for item in roster}
    requester = db.scalar(
        select(Membership.id).where(
            Membership.organization_id == workspace.organization.id,
            Membership.user_id == run.initiator_id,
        )
    )
    team = set(member_map.values()) | ({requester} if requester is not None else set())
    for id in sorted(team - {project.owner_membership_id}):
        projects.save_member(db, scope, actor, id, "editor")
    milestones = [
        projects.create_milestone(
            db,
            scope,
            actor,
            {
                "name": item.name,
                "description": item.description
                + "\n\n"
                + schemas.render_notes([("Acceptance criteria", item.acceptance_criteria)]),
                "due_date": item.due_date,
                "status": "planned",
            },
        )
        for item in plan.milestones
    ]
    created: dict[str, UUID] = {}
    for item in ordered:
        task = tasks.create(
            db,
            scope,
            actor,
            {
                "title": item.title,
                "description": item.notes(),
                "priority": item.priority,
                "status": "backlog",
                "start_date": item.start_date,
                "due_date": item.due_date,
                "estimated_minutes": item.estimated_hours * 60,
                "completion_percentage": 0,
            },
            [member_map[item.assignee_ref]] if item.assignee_ref else [],
            [created[key] for key in item.dependency_keys],
        )
        created[item.key] = task.id
        for title in item.subtasks:
            tasks.save_subtask(db, task, actor, title, False, None)
    db.flush()
    return {
        "project_id": str(project.id),
        "task_ids": [str(id) for id in created.values()],
        "milestone_ids": [str(item.id) for item in milestones],
    }
