from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from test_intelligence import worker_engine as worker_engine
from test_tasks import make_task, task_collection
from test_workspaces import actors as actors
from test_workspaces import create, write
from test_workspaces import runtime_database as runtime_database

from app.domain.predictions import FEATURE_VERSION, Features, deadline_at
from app.ml import artifacts, training
from app.persistence.identity import utcnow
from app.persistence.predictions import PredictionOutcome, PredictionSnapshot
from app.workers import predictions

REFERENCE = {
    "estimated_minutes": 120,
    "estimate_missing": 0,
    "remaining_hours": 48.0,
    "priority": 1,
    "completion": 20,
    "subtasks": 0,
    "dependencies": 0,
    "blocked_dependencies": 0,
    "assignee_open_work": 2,
    "prior_status_changes": 0,
}


def synthetic_samples():
    # Fictional data for pipeline mechanics. Metrics here have no predictive interpretation.
    start = datetime(2024, 1, 1, tzinfo=UTC)
    for index in range(320):
        captured = start + timedelta(days=index)
        completion = (index * 29) % 100
        missed = int(completion < 50)
        yield training.Sample(
            task_id=UUID(int=index + 1),
            captured_at=captured,
            deadline_at=captured + timedelta(days=2),
            features=Features.model_validate(REFERENCE | {"completion": completion}),
            missed=missed,
            rule_flag=index % 3 == 0,
        )


def test_feature_schema_and_deadline_timezone():
    captured = datetime(2026, 3, 7, 5, tzinfo=UTC)
    cutoff = deadline_at(captured.date(), captured, ZoneInfo("America/New_York"))
    assert cutoff == datetime(2026, 3, 8, 5, tzinfo=UTC)
    assert deadline_at(captured.date() + timedelta(days=20), captured, ZoneInfo("UTC")) is None
    with pytest.raises(ValidationError):
        Features.model_validate(REFERENCE | {"blocked_dependencies": 1})
    with pytest.raises(ValidationError):
        Features.model_validate(REFERENCE | {"completion": 100})
    with pytest.raises(ValidationError):
        Features.model_validate(REFERENCE | {"future_status": "done"})


def test_synthetic_training_chronology_calibration_and_safe_artifacts(tmp_path):
    samples = list(synthetic_samples())
    now = datetime(2026, 12, 10, tzinfo=UTC)
    stages = training.split(samples, now)
    for left, right in zip(stages[:-1], stages[1:], strict=True):
        assert max(row.known_at for row in left) < min(row.captured_at for row in right)
        assert not {row.task_id for row in left} & {row.task_id for row in right}
    with pytest.raises(ValueError, match="not yet observable"):
        training.split(samples, samples[-1].captured_at)
    with pytest.raises(ValueError, match="one sample"):
        training.split([*samples, samples[0]], now)
    with pytest.raises(training.InsufficientHistory):
        training.split(samples[:40], now)

    workspace = uuid4()
    result = training.train(samples, workspace=workspace, as_of=now, source="synthetic")
    assert set(result.test_metrics) == {"logistic", "forest", "boosting", "rules"}
    assert all(
        0 <= value <= 1
        for metrics in result.test_metrics.values()
        for value in metrics.model_dump().values()
    )
    model = result.artifact
    value = artifacts.probability(model, samples[0].features)
    assert 0 <= value <= 1
    assert artifacts.explanations(model, samples[0].features, value)
    assert (
        model.version() == artifacts.Artifact.model_validate_json(model.model_dump_json()).version()
    )
    deployed = tmp_path / f"{workspace}.json"
    deployed.write_text(model.model_dump_json())
    assert artifacts.load_model(str(tmp_path), workspace, FEATURE_VERSION) is None
    # A fabricated manifest tests the positive loader branch only. No fixture is deployable.
    gate_fixture = model.model_copy(update={"source": "workspace_history"})
    assert gate_fixture.eligible()
    deployed.write_text(gate_fixture.model_dump_json())
    assert (
        artifacts.load_model(str(tmp_path), workspace, FEATURE_VERSION).version()
        == gate_fixture.version()
    )
    assert artifacts.load_model(str(tmp_path), workspace, FEATURE_VERSION + 1) is None
    foreign = uuid4()
    (tmp_path / f"{foreign}.json").write_text(gate_fixture.model_dump_json())
    assert artifacts.load_model(str(tmp_path), foreign, FEATURE_VERSION) is None
    deployed.write_text('{"bad":"untrusted"}')
    assert artifacts.load_model(str(tmp_path), workspace, FEATURE_VERSION) is None
    with pytest.raises(ValidationError):
        artifacts.Estimator(family="forest", trees=[[artifacts.Node(feature=0, value=1)]])


def grant_worker(admin):
    with admin.begin() as db:
        db.execute(
            text("""
            GRANT SELECT ON prediction_outcomes, subtasks TO operate_intelligence_worker;
            GRANT SELECT ON prediction_schedule TO operate_intelligence_worker;
            GRANT UPDATE (next_at) ON prediction_schedule TO operate_intelligence_worker;
            GRANT SELECT, INSERT ON prediction_snapshots TO operate_intelligence_worker;
        """)
        )


def test_scoped_collection_and_fallback_api(actors, worker_engine, monkeypatch):
    clients, _, _, admin, _ = actors
    grant_worker(admin)
    owner, outsider = clients["Alpha owner"], clients["Beta owner"]
    workspace = create(owner, "Delay features")
    other = create(outsider, "Other delay workspace")
    path = task_collection(owner, workspace)
    other_path = task_collection(outsider, other)
    captured = utcnow()
    due = (captured.date() + timedelta(days=2)).isoformat()
    upstream = make_task(owner, path, "Unfinished prerequisite", estimated_minutes=90)
    task = make_task(
        owner,
        path,
        "Forecast task",
        priority="high",
        estimated_minutes=240,
        due_date=due,
        dependency_ids=[upstream["id"]],
    )
    foreign = make_task(outsider, other_path, "Other forecast", due_date=due)
    response = write(owner, f"{path}/{task['id']}/subtasks", {"title": "A known subtask"})
    assert response.status_code == 201, response.text
    reply = owner.get(f"{path}/{task['id']}")
    assert reply.status_code == 200
    status = write(
        owner,
        f"{path}/{task['id']}/status",
        {"status": "in_progress", "version": reply.json()["version"]},
        "PATCH",
    )
    assert status.status_code == 200, status.text
    assert owner.get(f"{path}/{task['id']}/prediction").status_code == 404
    project = path.removesuffix("/tasks") + "/intelligence"
    prediction = owner.get(f"{project}/tasks/{task['id']}/prediction")
    assert prediction.status_code == 200, prediction.text
    row = prediction.json()
    assert row["source"] == "rules" and row["delay_probability"] is None
    assert row["rule_flag"] is True and row["model_version"] is None and row["explanations"] == []
    assert "dependency_blocked" in row["rule_reasons"]
    assert owner.get(f"{project}/tasks/{foreign['id']}/prediction").status_code == 404
    assert outsider.get(f"{project}/predictions").status_code == 404
    assert owner.get(f"{project}/predictions?page=0").status_code == 422
    assert (
        owner.get(f"{project}/tasks/{upstream['id']}/prediction").json()["source"] == "unavailable"
    )

    observed = utcnow()
    for _ in range(250):
        if not predictions.collect_one(worker_engine, now=observed):
            break
    with Session(admin) as db:
        snapshot = db.scalar(
            select(PredictionSnapshot).where(PredictionSnapshot.task_id == UUID(task["id"]))
        )
        assert snapshot is not None
        assert snapshot.features["prior_status_changes"] == 1
        assert snapshot.features["subtasks"] == 1 and snapshot.features["blocked_dependencies"] == 1
        assert snapshot.features["priority"] == 2 and snapshot.features["estimated_minutes"] == 240
        assert snapshot.rule_flag
        assert training.dataset(db, UUID(workspace["id"]), observed) == []
    with Session(worker_engine) as db:
        assert not db.scalars(select(PredictionSnapshot)).all()

    class FixtureModel:
        def version(self):
            return "f" * 64

    monkeypatch.setattr(artifacts, "load_model", lambda *_: FixtureModel())
    monkeypatch.setattr(artifacts, "probability", lambda *_: 0.67)
    monkeypatch.setattr(artifacts, "explanations", lambda *_: [])
    live = owner.get(f"{project}/predictions").json()
    assert live["items"][0]["delay_probability"] == 0.67 and live["source"] == "model"


def test_frozen_labels_ignore_late_completion_and_deadline_edits(actors):
    clients, _, _, admin, _ = actors
    owner = clients["Alpha owner"]
    workspace = create(owner, "Frozen deadline samples")
    path = task_collection(owner, workspace)
    project = UUID(path.split("/")[-2])
    org = UUID(workspace["id"])
    captured = utcnow() - timedelta(days=10)
    original_deadline = captured + timedelta(days=2)
    tasks = [UUID(make_task(owner, path, f"Sample {index}")["id"]) for index in range(4)]
    with Session(admin) as db, db.begin():
        for task_id in tasks:
            db.add(
                PredictionSnapshot(
                    organization_id=org,
                    project_id=project,
                    task_id=task_id,
                    day=captured.date(),
                    captured_at=captured,
                    deadline_at=original_deadline,
                    features=Features.model_validate(REFERENCE).model_dump(),
                    rule_flag=False,
                    feature_version=FEATURE_VERSION,
                )
            )
        db.add(
            PredictionSnapshot(
                organization_id=org,
                project_id=project,
                task_id=tasks[0],
                day=(captured + timedelta(days=1)).date(),
                captured_at=captured + timedelta(days=1),
                deadline_at=original_deadline + timedelta(days=1),
                features=REFERENCE | {"completion": 40},
                rule_flag=False,
                feature_version=FEATURE_VERSION,
            )
        )
        for task_id, timestamp, status, deleted in (
            (tasks[0], original_deadline + timedelta(seconds=1), "done", False),
            (tasks[1], original_deadline - timedelta(hours=1), "done", False),
            (tasks[2], original_deadline - timedelta(hours=1), None, True),
            (tasks[3], original_deadline - timedelta(hours=2), "done", False),
            (tasks[3], original_deadline - timedelta(hours=1), "todo", False),
        ):
            db.add(
                PredictionOutcome(
                    organization_id=org,
                    project_id=project,
                    task_id=task_id,
                    observed_at=timestamp,
                    status=status,
                    deleted=deleted,
                )
            )
    with Session(admin) as db:
        assert not training.dataset(db, org, original_deadline + timedelta(hours=12))
        rows = {row.task_id: row for row in training.dataset(db, org, utcnow())}
    assert {id: row.missed for id, row in rows.items()} == {tasks[0]: 1, tasks[1]: 0, tasks[3]: 1}
    assert rows[tasks[0]].deadline_at == original_deadline
    assert rows[tasks[0]].features.completion == REFERENCE["completion"]

    with Session(admin) as db, db.begin():
        db.execute(text("CREATE ROLE operate_prediction_trainer NOLOGIN NOBYPASSRLS NOSUPERUSER"))
        db.execute(text("GRANT USAGE ON SCHEMA public TO operate_prediction_trainer"))
        db.execute(
            text(
                "GRANT SELECT ON prediction_snapshots, prediction_outcomes "
                "TO operate_prediction_trainer"
            )
        )
        db.execute(text("SET LOCAL ROLE operate_prediction_trainer"))
        db.execute(
            text("SELECT set_config('operate.organization_id', :id, true)"), {"id": str(org)}
        )
        assert {row.task_id for row in training.dataset(db, org, utcnow())} == set(rows)
        db.execute(
            text("SELECT set_config('operate.organization_id', :id, true)"), {"id": str(uuid4())}
        )
        assert training.dataset(db, org, utcnow()) == []
        db.execute(text("RESET ROLE"))
        db.execute(text("DROP OWNED BY operate_prediction_trainer"))
        db.execute(text("DROP ROLE operate_prediction_trainer"))
