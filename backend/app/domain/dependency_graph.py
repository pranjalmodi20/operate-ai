"""Deterministic forward/backward scheduling over finish-to-start task dependencies."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from math import ceil
from uuid import UUID

import networkx as nx

DAY = 480


@dataclass(frozen=True)
class Work:
    id: str
    title: str
    status: str
    estimated_minutes: int | None
    completion_percentage: int
    start_date: date | None
    due_date: date | None
    assignees: tuple[str, ...] = ()


@dataclass(frozen=True)
class Milestone:
    id: str
    name: str
    status: str
    due_date: date


@dataclass(frozen=True)
class Inputs:
    start_date: date
    deadline: date
    as_of: date
    tasks: list[Work]
    edges: list[tuple[str, str]]
    milestones: list[Milestone]
    availability: dict[str, int]


class InvalidGraph(ValueError):
    pass


def graph_for(nodes, edges) -> nx.DiGraph:
    graph = nx.DiGraph()
    graph.add_nodes_from(nodes)
    for source, target in edges:
        if source not in graph or target not in graph:
            raise InvalidGraph("A dependency references an unavailable task.")
        graph.add_edge(source, target)
    if not nx.is_directed_acyclic_graph(graph):
        raise InvalidGraph("The dependency graph contains a cycle.")
    return graph


def would_cycle(
    dependent: UUID, prerequisites: set[UUID], upstream: list[tuple[UUID, UUID]]
) -> bool:
    # Edges are prerequisite → dependent. Upstream rows include the reachable subgraph.
    graph = nx.DiGraph()
    graph.add_edges_from(upstream)
    graph.add_node(dependent)
    graph.add_edges_from((prerequisite, dependent) for prerequisite in prerequisites)
    return not nx.is_directed_acyclic_graph(graph)


def workdays_between(start: date, end: date) -> int:
    if end < start:
        return -workdays_between(end, start)
    weeks, remaining = divmod((end - start).days, 7)
    return weeks * 5 + sum((start.weekday() + index) % 7 < 5 for index in range(remaining))


def working_day(day: date) -> date:
    delta = 7 - day.weekday() if day.weekday() >= 5 else 0
    return date.fromordinal(min(date.max.toordinal(), day.toordinal() + delta))


def add_workdays(anchor: date, days: int) -> date:
    weeks, offset = divmod(days + anchor.weekday(), 5)
    ordinal = anchor.toordinal() + weeks * 7 + offset - anchor.weekday()
    return date.fromordinal(min(date.max.toordinal(), ordinal))


def end_of_day(anchor: date, day: date) -> int:
    return (workdays_between(anchor, day) + int(day.weekday() < 5)) * DAY


def finish_date(anchor: date, minutes: int) -> str | None:
    return add_workdays(anchor, (minutes - 1) // DAY).isoformat() if minutes else None


@dataclass(frozen=True)
class Schedule:
    anchor: date
    order: list[str]
    start: dict[str, int]
    finish: dict[str, int]
    slack: dict[str, int]
    critical_path: list[str]
    critical: set[str]
    duration: int


def schedule(data: Inputs, graph: nx.DiGraph, delay: tuple[str, int] | None = None) -> Schedule:
    remaining = {item.id: item for item in data.tasks if item.status != "done"}
    active = graph.subgraph(remaining)
    order = list(nx.lexicographical_topological_sort(active))
    anchor = working_day(max(data.start_date, data.as_of))
    start: dict[str, int] = {}
    finish: dict[str, int] = {}
    effort: dict[str, int] = {}
    prior: dict[str, str | None] = {}
    for id in order:
        item = remaining[id]
        estimated = item.estimated_minutes if item.estimated_minutes is not None else DAY
        effort[id] = ceil(Fraction(estimated * (100 - item.completion_percentage), 100))
        if delay is not None and delay[0] == id:
            effort[id] += delay[1] * DAY
        pred = max(active.predecessors(id), key=lambda key: (finish[key], key), default=None)
        release = max(0, workdays_between(anchor, item.start_date) * DAY) if item.start_date else 0
        start[id] = max(release, finish[pred] if pred is not None else 0)
        finish[id] = start[id] + effort[id]
        prior[id] = pred if pred is not None and finish[pred] == start[id] else None

    last = max(order, key=lambda key: (finish[key], key), default=None)
    duration = finish[last] if last is not None else 0
    project_limit = end_of_day(anchor, data.deadline)
    latest: dict[str, int] = {}
    forecast_latest: dict[str, int] = {}
    for id in reversed(order):
        due = remaining[id].due_date
        limit = min(project_limit, end_of_day(anchor, due)) if due else project_limit
        successors = list(active.successors(id))
        latest[id] = (
            min(limit, *(latest[key] for key in successors)) - effort[id]
            if successors
            else limit - effort[id]
        )
        forecast_latest[id] = (
            min((forecast_latest[key] for key in successors), default=duration) - effort[id]
        )
    path = []
    while last is not None:
        path.append(last)
        last = prior[last]
    return Schedule(
        anchor,
        order,
        start,
        finish,
        {id: latest[id] - start[id] for id in order},
        list(reversed(path)),
        {id for id in order if forecast_latest[id] == start[id]},
        duration,
    )


def direct_blockers(graph: nx.DiGraph, tasks: dict[str, Work], task: str) -> list[str]:
    if tasks[task].status == "done":
        return []
    return sorted(id for id in graph.predecessors(task) if tasks[id].status != "done")


class Evidence:
    def __init__(self):
        self.items: list[dict] = []

    def add(
        self,
        code: str,
        severity: str,
        summary: str,
        explanation: str,
        task_ids=(),
        milestone_ids=(),
        **metrics,
    ):
        self.items.append(
            {
                "code": code,
                "severity": severity,
                "summary": summary,
                "explanation": explanation,
                "task_ids": list(task_ids),
                "milestone_ids": list(milestone_ids),
                "metrics": metrics,
            }
        )


def workload(data: Inputs, forecast: Schedule, tasks: dict[str, Work], evidence: Evidence):
    minutes: dict[tuple[str, date], Fraction] = defaultdict(Fraction)
    sources: dict[tuple[str, date], set[str]] = defaultdict(set)
    first_week_minutes = (5 - forecast.anchor.weekday()) * DAY
    monday = forecast.anchor - timedelta(days=forecast.anchor.weekday())
    for id in forecast.order:
        item = tasks[id]
        if not item.assignees:
            continue
        first, finish = forecast.start[id], forecast.finish[id]
        week = max(0, (first - first_week_minutes) // (5 * DAY) + 1)
        while first < finish:
            upper = first_week_minutes + week * 5 * DAY
            span = min(upper, finish) - first
            week_of = date.fromordinal(min(date.max.toordinal(), monday.toordinal() + 7 * week))
            for assignee in item.assignees:
                key = (assignee, week_of)
                minutes[key] += Fraction(span, len(item.assignees))
                sources[key].add(id)
            first += span
            week += 1
    for (member, week_of), amount in sorted(minutes.items()):
        available = data.availability.get(member)
        if available is None or amount <= available * 60:
            continue
        evidence.add(
            "workload_exceeds_availability",
            "warning",
            "Assigned work exceeds weekly availability",
            "Forecast task effort allocated to this member exceeds the recorded weekly profile.",
            sorted(sources[(member, week_of)]),
            member_id=member,
            week_of=week_of.isoformat(),
            effort_minutes=ceil(amount),
            capacity_minutes=available * 60,
        )


def risks(data: Inputs, forecast: Schedule, tasks: dict[str, Work], blocked: dict[str, list[str]]):
    evidence = Evidence()
    for id in forecast.order:
        item = tasks[id]
        if item.due_date and item.due_date < data.as_of:
            evidence.add(
                "task_overdue",
                "high",
                f"Overdue · {item.title}",
                "The due date passed and the task is still open.",
                [id],
                due_date=item.due_date.isoformat(),
            )
        if blocked[id]:
            evidence.add(
                "dependency_blocked",
                "warning",
                f"Blocked · {item.title}",
                "At least one direct prerequisite is unfinished.",
                [id, *blocked[id]],
                unfinished_prerequisites=len(blocked[id]),
            )
        slack = forecast.slack[id]
        if slack < 0:
            evidence.add(
                "negative_slack",
                "high",
                f"Schedule conflict · {item.title}",
                "The forecast cannot satisfy this task’s applicable due dates.",
                [id],
                slack_minutes=slack,
            )
        elif slack <= DAY:
            evidence.add(
                "tight_slack",
                "warning",
                f"Little schedule margin · {item.title}",
                "The task has one working day or less before an applicable due date.",
                [id],
                slack_minutes=slack,
            )
        if item.estimated_minutes is None:
            evidence.add(
                "missing_estimate",
                "warning",
                f"Missing estimate · {item.title}",
                "The forecast assumes one working day of full effort.",
                [id],
            )
    if forecast.duration > max(0, end_of_day(forecast.anchor, data.deadline)):
        evidence.add(
            "project_finish_late",
            "high",
            "Forecast exceeds the project deadline",
            "The current dependency forecast finishes after the deadline.",
            forecast.critical_path,
            deadline=data.deadline.isoformat(),
            estimated_finish=finish_date(forecast.anchor, forecast.duration),
        )
    for item in sorted(data.milestones, key=lambda row: (row.due_date, row.id)):
        if item.status == "completed":
            continue
        days = workdays_between(data.as_of, item.due_date)
        if item.due_date < data.as_of or days <= 3:
            high = item.due_date < data.as_of
            evidence.add(
                "milestone_overdue" if high else "milestone_due_soon",
                "high" if high else "warning",
                f"Open milestone · {item.name}",
                "The milestone is unfinished and is overdue or due within three workdays.",
                milestone_ids=[item.id],
                due_date=item.due_date.isoformat(),
            )
    workload(data, forecast, tasks, evidence)
    return sorted(evidence.items, key=lambda risk: risk["severity"] != "high")


def analyze(data: Inputs) -> dict:
    tasks = {item.id: item for item in data.tasks}
    graph = graph_for(tasks, data.edges)
    forecast = schedule(data, graph)
    blocked = {id: direct_blockers(graph, tasks, id) for id in tasks}
    evidence = risks(data, forecast, tasks, blocked)
    order = list(nx.lexicographical_topological_sort(graph))
    levels = {
        key: depth for depth, layer in enumerate(nx.topological_generations(graph)) for key in layer
    }
    health = (
        "critical"
        if any(r["severity"] == "high" for r in evidence)
        else ("at_risk" if evidence else "on_track" if tasks or data.milestones else "no_data")
    )
    return {
        "as_of": data.as_of.isoformat(),
        "health": health,
        "estimated_completion_date": finish_date(forecast.anchor, forecast.duration),
        "forecast_minutes": forecast.duration,
        "topological_order": order,
        "critical_path": forecast.critical_path,
        "blocked_tasks": [id for id in order if blocked[id]],
        "milestones_completed": sum(item.status == "completed" for item in data.milestones),
        "milestones_total": len(data.milestones),
        "tasks": [
            {
                "id": id,
                "title": tasks[id].title,
                "status": tasks[id].status,
                "layer": levels[id],
                "blocked_by": blocked[id],
                "critical": id in forecast.critical,
                "slack_minutes": forecast.slack.get(id),
                "estimated_finish": finish_date(forecast.anchor, forecast.finish.get(id, 0)),
            }
            for id in order
        ],
        "edges": [{"source": source, "target": target} for source, target in sorted(graph.edges)],
        "risks": evidence,
        "milestones": [
            {
                "id": item.id,
                "name": item.name,
                "status": item.status,
                "due_date": item.due_date.isoformat(),
            }
            for item in data.milestones
        ],
    }


def impact(data: Inputs, task_id: str, delay_days: int) -> dict:
    graph = graph_for((task.id for task in data.tasks), data.edges)
    upstream = set(nx.ancestors(graph, task_id))
    downstream = set(nx.descendants(graph, task_id))
    order = list(nx.lexicographical_topological_sort(graph))
    base = schedule(data, graph)
    later = schedule(data, graph, (task_id, delay_days))
    return {
        "task_id": task_id,
        "delay_workdays": delay_days,
        "prerequisites": sorted(graph.predecessors(task_id)),
        "dependents": sorted(graph.successors(task_id)),
        "upstream": [id for id in order if id in upstream],
        "downstream": [id for id in order if id in downstream],
        "baseline_completion": finish_date(base.anchor, base.duration),
        "delayed_completion": finish_date(later.anchor, later.duration),
        "project_delay_minutes": later.duration - base.duration,
        "affected": [
            {
                "task_id": id,
                "delay_minutes": later.finish[id] - base.finish[id],
                "baseline_finish": finish_date(base.anchor, base.finish[id]),
                "delayed_finish": finish_date(later.anchor, later.finish[id]),
            }
            for id in later.order
            if id in downstream and later.finish[id] != base.finish[id]
        ],
    }
