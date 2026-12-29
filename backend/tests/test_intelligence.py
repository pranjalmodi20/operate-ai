from datetime import date, timedelta
from uuid import UUID

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session
from test_projects import join
from test_tasks import make_task, task_collection
from test_workspaces import actors as actors
from test_workspaces import create, write
from test_workspaces import runtime_database as runtime_database

from app.domain import dependency_graph as graph
from app.domain import intelligence
from app.persistence.database import create_database_engine
from app.persistence.identity import utcnow
from app.persistence.intelligence import DomainEvent, ProjectHealth
from app.workers.outbox import MAX_ATTEMPTS, drain, process_next

MONDAY = date(2026, 12, 7)
FRIDAY = date(2026, 12, 11)


def task(id, *, minutes=480, status="todo", done=0, start=None, due=None, assignees=()):
    return graph.Work(id, id, status, minutes, done, start, due, assignees)


def data(tasks, edges=(), deadline=FRIDAY, as_of=MONDAY, milestones=(), availability=None):
    return graph.Inputs(
        MONDAY, deadline, as_of, list(tasks), list(edges), list(milestones), availability or {}
    )


def test_cycles_and_invalid_nodes_are_rejected():
    for edges in ([("a", "b"), ("b", "a")], [("a", "missing")], [("a", "a")]):
        with pytest.raises(graph.InvalidGraph):
            graph.analyze(data([task("a"), task("b")], edges))


def test_disconnected_graph_critical_path_and_deadline_slack():
    work = [
        task("brief", minutes=480),
        task("build", minutes=960),
        task("ship", minutes=480),
        task("documentation", minutes=480),
    ]
    edges = [("brief", "build"), ("build", "ship")]
    report = graph.analyze(data(work, edges))
    assert report["estimated_completion_date"] == "2026-12-10"
    assert report["forecast_minutes"] == 1920
    assert report["critical_path"] == ["brief", "build", "ship"]
    assert set(report["blocked_tasks"]) == {"build", "ship"}
    order = report["topological_order"]
    assert order.index("brief") < order.index("build") < order.index("ship")
    assert {item["id"]: item["slack_minutes"] for item in report["tasks"]} == {
        "brief": 480,
        "build": 480,
        "ship": 480,
        "documentation": 1920,
    }


def test_delay_propagates_only_where_it_changes_forecast():
    work = [
        task("a"),
        task("b", start=MONDAY + timedelta(days=2)),
        task("c"),
        task("independent", minutes=1920),
    ]
    source = data(work, [("a", "b"), ("b", "c")])
    absorbed = graph.impact(source, "a", 1)
    assert absorbed["dependents"] == ["b"]
    assert absorbed["downstream"] == ["b", "c"]
    assert absorbed["affected"] == [] and absorbed["project_delay_minutes"] == 0
    shifted = graph.impact(source, "a", 2)
    assert shifted["delayed_completion"] == "2026-12-11"
    assert shifted["project_delay_minutes"] == 480
    assert [(item["task_id"], item["delay_minutes"]) for item in shifted["affected"]] == [
        ("b", 480),
        ("c", 480),
    ]
    assert graph.impact(source, "c", 0)["upstream"] == ["a", "b"]


def test_weekend_completed_prerequisites_and_risk_evidence():
    work = [
        task("done", status="done", done=100),
        task("remaining", minutes=960, done=50, due=FRIDAY, assignees=("member",)),
        task("parallel", minutes=960, assignees=("member",)),
        task("unknown", minutes=None),
    ]
    report = graph.analyze(
        data(
            work,
            [("done", "remaining")],
            deadline=FRIDAY,
            as_of=date(2026, 12, 12),
            availability={"member": 8},
            milestones=[graph.Milestone("launch", "Launch", "planned", FRIDAY)],
        )
    )
    assert report["blocked_tasks"] == []
    assert report["health"] == "critical"
    assert report["estimated_completion_date"] == "2026-12-15"
    evidence = {risk["code"]: risk for risk in report["risks"]}
    assert evidence["task_overdue"]["task_ids"] == ["remaining"]
    assert evidence["milestone_overdue"]["milestone_ids"] == ["launch"]
    assert evidence["project_finish_late"]["metrics"]["deadline"] == "2026-12-11"
    assert evidence["workload_exceeds_availability"]["metrics"]["effort_minutes"] == 1440
    assert evidence["missing_estimate"]["task_ids"] == ["unknown"]
    assert graph.analyze(data([]))["health"] == "no_data"


@pytest.fixture
def worker_engine(runtime_database):
    url, admin, _ = runtime_database
    role = "operate_intelligence_worker"
    with admin.begin() as db:
        existing = db.scalar(text("SELECT 1 FROM pg_roles WHERE rolname=:role"), {"role": role})
        if existing:
            pytest.skip("Use a disposable cluster without a provisioned intelligence worker role.")
        db.execute(text(f"CREATE ROLE {role} NOLOGIN NOBYPASSRLS NOSUPERUSER"))
        db.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
        db.execute(
            text(
                "GRANT SELECT ON projects, tasks, task_assignees, task_dependencies, milestones, "
                f"organization_settings, member_availability TO {role}"
            )
        )
        db.execute(text(f"GRANT SELECT, INSERT, UPDATE ON domain_events, project_health TO {role}"))
        db.execute(
            text(
                "GRANT SELECT (id, organization_id, user_id, role) "
                f"ON organization_memberships TO {role}"
            )
        )
        db.execute(
            text(
                "GRANT SELECT (organization_id, project_id, membership_id, role) "
                f"ON project_members TO {role}"
            )
        )
    engine = create_database_engine(url)

    @event.listens_for(engine, "connect")
    def assume_role(conn, _record):
        with conn.cursor() as cursor:
            cursor.execute(f"SET ROLE {role}")
        conn.commit()

    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as db:
            db.execute(text(f"DROP OWNED BY {role}"))
            db.execute(text(f"DROP ROLE {role}"))


def test_edge_api_scoping_snapshot_and_duplicate_delivery(actors, worker_engine):
    clients, accounts, _, admin, _ = actors
    owner, other, viewer = clients["Alpha owner"], clients["Beta owner"], clients["New member"]
    workspace = create(owner, "Intelligence test")
    foreign = create(other, "Foreign intelligence")
    viewer_id = join(owner, workspace, accounts["New member"], viewer)
    collection = task_collection(owner, workspace)
    project = collection.removesuffix("/tasks")
    project_id = UUID(project.split("/")[-1])
    destination = project + "/intelligence"
    assert (
        write(owner, f"{project}/members/{viewer_id}", {"role": "viewer"}, "PATCH").status_code
        == 200
    )
    first = make_task(owner, collection, title="Design", estimated_minutes=480)
    second = make_task(owner, collection, title="Build", estimated_minutes=480)
    a, b = first["id"], second["id"]
    foreign_task = make_task(other, task_collection(other, foreign))
    edge = collection + f"/{b}/dependencies"
    payload = {"prerequisite_id": a, "version": 1}
    assert write(viewer, edge, payload).status_code == 403
    assert write(owner, edge, payload | {"prerequisite_id": foreign_task["id"]}).status_code == 422
    assert write(owner, edge, payload).json()["version"] == 2
    assert (
        write(
            owner,
            collection + f"/{a}/dependencies",
            {
                "prerequisite_id": b,
                "version": 1,
            },
        ).json()["error"]["code"]
        == "task_dependency_cycle"
    )
    assert viewer.get(destination).json()["blocked_tasks"] == [b]
    assert other.get(destination).status_code == 404
    assert viewer.get(destination + f"/tasks/{foreign_task['id']}/impact").status_code == 404
    impact = viewer.get(destination + f"/tasks/{a}/impact?delay_workdays=2").json()
    assert impact["downstream"] == [b] and impact["project_delay_minutes"] == 960

    with Session(worker_engine) as db:
        assert db.scalar(text("SELECT count(*) FROM projects")) == 0
    assert drain(worker_engine, 3000) > 0
    assert drain(worker_engine, 3000) == 0
    snapshot = viewer.get(destination).json()
    assert snapshot["source"] == "snapshot" and snapshot["blocked_tasks"] == [b]
    with Session(admin) as db:
        kinds = db.scalars(
            select(DomainEvent.event_type).where(DomainEvent.project_id == project_id)
        ).all()
        assert kinds.count("TASK_BLOCKED") == 1
        assert {"PROJECT_UPDATED", "TASK_CREATED", "DEPENDENCY_CHANGED"}.issubset(kinds)

    change = write(owner, f"{collection}/{a}/status", {"status": "done", "version": 1}, "PATCH")
    assert change.status_code == 200, change.json()
    completed = viewer.get(destination + f"/tasks/{a}/impact?delay_workdays=2")
    assert completed.status_code == 422
    assert completed.json()["error"]["code"] == "task_already_completed"
    assert viewer.get(destination + f"/tasks/{a}/impact").json()["downstream"] == [b]
    assert drain(worker_engine) > 0
    assert viewer.get(destination).json()["blocked_tasks"] == []
    assert write(owner, f"{edge}/{a}?version=2", method="DELETE").json()["version"] == 3
    assert viewer.get(destination).json()["edges"] == []


def test_worker_retries_and_atomically_rolls_back_partial_results(actors, worker_engine):
    clients, _, _, admin, _ = actors
    assert drain(worker_engine, 3000) >= 0
    owner = clients["Alpha owner"]
    workspace = create(owner, "Retry intelligence")
    collection = task_collection(owner, workspace)
    project_id = UUID(collection.split("/")[-2])
    org_id = UUID(workspace["id"])

    def fail_after_snapshot(db, row):
        intelligence.calculate_event(db, row)
        db.flush()
        raise RuntimeError("simulated interruption")

    with Session(worker_engine) as db, db.begin():
        assert process_next(db, fail_after_snapshot)
    with Session(admin) as db:
        assert db.get(ProjectHealth, (org_id, project_id)) is None
        row = db.scalar(select(DomainEvent).where(DomainEvent.project_id == project_id))
        row_id = row.id
        assert row.attempts == 1 and row.processed_at is None
        assert row.available_at > row.created_at
    assert drain(worker_engine) == 0
    with Session(admin) as db, db.begin():
        row = db.get(DomainEvent, row_id)
        row.available_at = utcnow() - timedelta(seconds=1)
    assert drain(worker_engine) == 1
    assert drain(worker_engine) == 0
    with Session(admin) as db:
        row = db.get(DomainEvent, row_id)
        assert row.attempts == 2 and row.processed_at and row.error_code is None
        assert db.get(ProjectHealth, (org_id, project_id)).last_event_id == row_id

    with Session(admin) as db, db.begin():
        db.add(
            DomainEvent(
                organization_id=org_id,
                project_id=project_id,
                event_type="PROJECT_UPDATED",
                attempts=MAX_ATTEMPTS - 1,
            )
        )
    with Session(worker_engine) as db, db.begin():
        assert process_next(db, fail_after_snapshot)
    with Session(admin) as db:
        dead = db.scalar(
            select(DomainEvent).where(
                DomainEvent.project_id == project_id, DomainEvent.dead_at.is_not(None)
            )
        )
        assert dead.attempts == MAX_ATTEMPTS and dead.processed_at is None
        assert db.get(ProjectHealth, (org_id, project_id)).last_event_id == row_id
    assert drain(worker_engine) == 0
