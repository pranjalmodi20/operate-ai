import re
from collections import defaultdict
from datetime import date, timedelta
from fractions import Fraction
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
Priority = Literal["low", "normal", "high", "urgent"]
Lines = Annotated[list[Line], Field(max_length=12)]
Criteria = Annotated[list[Line], Field(min_length=1, max_length=6)]


def strict_date(value):
    if type(value) is date:
        return value
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Use a calendar date in YYYY-MM-DD format.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(strict_date)]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Brief(Schema):
    brief: Notes = ""
    start_date: CalendarDate | None = None
    deadline: CalendarDate | None = None
    team_size: Annotated[int, Field(strict=True, ge=1, le=20)] | None = None
    member_ids: Annotated[list[UUID], Field(max_length=20)] = Field(default_factory=list)
    business_requirements: Notes = ""
    constraints: Notes = ""
    priorities: Notes = ""
    clarifications: Notes = ""

    @model_validator(mode="after")
    def check_input(self):
        if self.start_date and self.deadline:
            days = (self.deadline - self.start_date).days
            if not 0 <= days <= 366:
                raise ValueError("Provide an ordered project window of up to 367 days.")
        if len(set(self.member_ids)) != len(self.member_ids):
            raise ValueError("Select each team member once.")
        if self.team_size is not None and len(self.member_ids) > self.team_size:
            raise ValueError("The selected roster exceeds the team size.")
        return self

    def questions(self) -> list[str]:
        needed = (
            (self.brief, "What outcome should this project deliver?"),
            (self.start_date, "What is the project start date?"),
            (self.deadline, "What is the hard project deadline?"),
            (self.team_size, "How many people will work on the project?"),
            (self.business_requirements, "What business requirements must the project satisfy?"),
        )
        return [question for value, question in needed if not value]


class TeamMember(Schema):
    ref: str
    membership_id: UUID
    name: Name
    skills: list[str]
    weekly_hours: int | None

    def for_provider(self):
        return self.model_dump(include={"ref", "skills", "weekly_hours"})


def render_notes(sections: list[tuple[str, list[str]]]) -> str:
    return "\n\n".join(
        title + "\n" + "\n".join(f"- {line}" for line in lines)
        for title, lines in sections
        if lines
    )


class PlannedMilestone(Schema):
    name: Name
    description: Line
    due_date: CalendarDate
    acceptance_criteria: Criteria


class PlannedTask(Schema):
    key: Key
    title: Name
    description: Line
    priority: Priority
    start_date: CalendarDate
    due_date: CalendarDate
    estimated_hours: Annotated[int, Field(strict=True, ge=1, le=160)]
    required_skills: Lines
    assignee_ref: Key | None
    dependency_keys: Annotated[list[Key], Field(max_length=15)]
    subtasks: Annotated[list[Name], Field(max_length=8)]
    acceptance_criteria: Criteria

    def notes(self) -> str:
        return (
            self.description
            + "\n\n"
            + render_notes(
                [
                    ("Required skills", self.required_skills),
                    ("Acceptance criteria", self.acceptance_criteria),
                ]
            )
        )


class Risk(Schema):
    risk: Line
    mitigation: Line


class Plan(Schema):
    project_name: Name
    objectives: Annotated[list[Line], Field(min_length=1, max_length=6)]
    requirements: Annotated[list[Line], Field(min_length=1, max_length=10)]
    assumptions: Lines
    missing_information: Lines
    milestones: Annotated[list[PlannedMilestone], Field(min_length=1, max_length=8)]
    tasks: Annotated[list[PlannedTask], Field(min_length=1, max_length=15)]
    risks: Annotated[list[Risk], Field(max_length=8)]
    acceptance_criteria: Criteria

    def notes(self) -> str:
        return render_notes(
            [
                ("Objectives", self.objectives),
                ("Requirements", self.requirements),
                ("Assumptions", self.assumptions),
                ("Acceptance criteria", self.acceptance_criteria),
                (
                    "Risks and mitigation",
                    [f"{risk.risk} — {risk.mitigation}" for risk in self.risks],
                ),
            ]
        )


class Generation(Schema):
    questions: Lines
    plan: Plan | None

    @model_validator(mode="after")
    def exclusive(self):
        if bool(self.questions) == (self.plan is not None):
            raise ValueError("Return either clarification questions or a complete plan.")
        return self


class InvalidPlan(ValueError):
    pass


def ordered_tasks(plan: Plan) -> list[PlannedTask]:
    tasks = {task.key: task for task in plan.tasks}
    if len(tasks) != len(plan.tasks):
        raise InvalidPlan("Task keys must be unique.")
    for task in plan.tasks:
        deps = set(task.dependency_keys)
        if len(deps) != len(task.dependency_keys) or not deps.issubset(tasks) or task.key in deps:
            raise InvalidPlan("Each task must reference distinct, existing prerequisites.")
    try:
        order = tuple(
            TopologicalSorter(
                {key: task.dependency_keys for key, task in tasks.items()}
            ).static_order()
        )
    except CycleError:
        raise InvalidPlan("The task dependencies contain a cycle.") from None
    for task in tasks.values():
        if any(tasks[dep].due_date > task.start_date for dep in task.dependency_keys):
            raise InvalidPlan("A prerequisite must finish by the dependent task’s start date.")
    return [tasks[key] for key in order]


def validate_plan(plan: Plan, brief: Brief, roster: list[TeamMember]) -> list[PlannedTask]:
    if brief.questions() or plan.missing_information:
        raise InvalidPlan("Resolve essential planning questions before completing the draft.")
    start, deadline = brief.start_date, brief.deadline
    if start is None or deadline is None:
        raise InvalidPlan("Provide a project start date and deadline.")
    if len(plan.notes()) > 5000 or any(len(task.notes()) > 5000 for task in plan.tasks):
        raise InvalidPlan("Shorten combined project or task notes to 5,000 characters.")
    ordered = ordered_tasks(plan)
    members = {member.ref: member for member in roster}
    total_daily: dict[date, Fraction] = defaultdict(Fraction)
    daily: dict[tuple[str, date], Fraction] = defaultdict(Fraction)
    weekly: dict[tuple[str, int, int], Fraction] = defaultdict(Fraction)
    if any(not start <= milestone.due_date <= deadline for milestone in plan.milestones):
        raise InvalidPlan("Milestones must be inside the project window.")
    for task in ordered:
        if not start <= task.start_date <= task.due_date <= deadline:
            raise InvalidPlan("Task dates must be ordered and inside the project window.")
        dates = [
            task.start_date + timedelta(days=i)
            for i in range((task.due_date - task.start_date).days + 1)
        ]
        business_days = [day for day in dates if day.weekday() < 5]
        if not business_days or task.estimated_hours > 8 * len(business_days):
            raise InvalidPlan("Task effort must fit its working days at up to eight hours per day.")
        portion = Fraction(task.estimated_hours, len(business_days))
        for day in business_days:
            total_daily[day] += portion
            if total_daily[day] > 8 * (brief.team_size or 0):
                raise InvalidPlan("Total scheduled effort exceeds the selected team size.")
        if task.assignee_ref is None:
            continue
        member = members.get(task.assignee_ref)
        if member is None or member.weekly_hours is None:
            raise InvalidPlan("Assign tasks only to selected members with known availability.")
        if not {s.casefold() for s in task.required_skills}.issubset(
            {s.strip().casefold() for s in member.skills}
        ):
            raise InvalidPlan("An assignee lacks a required skill.")
        for day in business_days:
            year, week, _ = day.isocalendar()
            daily[(member.ref, day)] += portion
            weekly[(member.ref, year, week)] += portion
            if (
                daily[(member.ref, day)] > 8
                or weekly[(member.ref, year, week)] > member.weekly_hours
            ):
                raise InvalidPlan("Suggested assignments exceed member availability.")
    return ordered
