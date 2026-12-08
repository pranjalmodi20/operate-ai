import os
import subprocess
import sys
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text, update
from sqlalchemy.orm import Session
from test_approvals import detail
from test_approvals import review_setup as review_setup
from test_workspaces import BASE, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database

from app.ai import agents as graph
from app.domain.agents import Services
from app.main import create_app
from app.persistence.agents import AgentJob
from app.persistence.database import create_database_engine
from app.persistence.identity import utcnow
from app.workers import agents as worker


def launch(client, base, **data):
    response = write(client, f"{base}/runs", data)
    assert response.status_code == 202, response.json()
    return response.json()


def route_path(base, run):
    return f"{base}/runs/{run['id']}"


def wake(admin, run):
    with admin.begin() as conn:
        conn.execute(
            update(AgentJob).where(AgentJob.id == UUID(run["id"])).values(available_at=utcnow())
        )


@pytest.fixture
def restricted_control(review_setup):
    admin = review_setup[-2]
    with admin.begin() as conn:
        conn.execute(text("CREATE ROLE operate_agent_control LOGIN NOSUPERUSER NOBYPASSRLS"))
        conn.execute(
            text("GRANT USAGE ON SCHEMA public, agent_checkpoints TO operate_agent_control")
        )
        conn.execute(text("GRANT SELECT, UPDATE ON agent_jobs TO operate_agent_control"))
        conn.execute(
            text(
                "GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA agent_checkpoints "
                "TO operate_agent_control"
            )
        )
    engine = create_database_engine(
        admin.url.set(username="operate_agent_control").render_as_string(hide_password=False)
    )
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text("DROP OWNED BY operate_agent_control"))
            conn.execute(text("DROP ROLE operate_agent_control"))


def test_deterministic_supervisor_routing():
    project = UUID(int=1)
    assert (
        graph.route(graph.Request(project_id=project, question="What blockers should we address?"))
        == "risk"
    )
    assert (
        graph.route(graph.Request(project_id=project, question="Write a weekly update"))
        == "reporting"
    )
    assert (
        graph.route(graph.Request(project_id=project, question="Check project progress"))
        == "monitoring"
    )
    assert graph.route(graph.Request(question="Where is the deployment guide?")) == "knowledge"
    assert graph.route(graph.Request(plan_brief={"brief": "Plan a release"})) == "planning"
    assert graph.route(graph.Request(meeting_id=UUID(int=2))) == "meeting"
    with pytest.raises(ValueError):
        graph.Request(workflow="risk", question="Inspect work")


def test_tools_use_current_workspace_and_project_permissions(review_setup):
    owner, manager, member, outsider, org, foreign, project, path, _, admin, business = review_setup
    base = f"{BASE}/{org['id']}/agents"
    wrong = f"{BASE}/{foreign['id']}/agents"
    assert (
        write(
            outsider, wrong + "/runs", {"workflow": "monitoring", "project_id": project["id"]}
        ).status_code
        == 404
    )
    started = launch(member, base, workflow="monitoring", project_id=project["id"])
    url = route_path(base, started)
    assert owner.get(url).status_code == 404
    assert manager.get(url).status_code == 404
    assert outsider.get(url).status_code == 404
    assert worker.process_one(business, admin, owner.app.state.settings)
    state = member.get(url).json()
    assert state["status"] == "completed", state
    assert state["tools"][0]["tool"] == "project_progress"
    assert state["result"]["task_count"] == 0
    assert state["evidence"] == [{"kind": "project", "id": project["id"]}]
    secondary = launch(
        member, base, question="How many tasks are complete?", project_id=project["id"]
    )
    assert worker.process_one(business, admin, owner.app.state.settings)
    answer = member.get(route_path(base, secondary)).json()
    assert answer["result"]["answer"]["kind"] == "facts"
    seat = next(
        row["id"]
        for row in owner.get(f"{BASE}/{org['id']}/members").json()["items"]
        if row["name"] == "New member"
    )
    assert write(owner, f"{path}/members/{seat}", method="DELETE").status_code == 204
    assert member.get(url).status_code == 404
    assert member.get(base + "/runs").json()["items"] == []


def test_checkpoint_recovery_modified_approval_and_exactly_once_execution(
    review_setup, restricted_control, monkeypatch
):
    owner, manager, _, _, org, _, project, path, _, admin, business = review_setup
    base = f"{BASE}/{org['id']}/agents"
    settings = owner.app.state.settings
    original = write(owner, path + "/tasks", {"title": "Estimate release effort"})
    assert original.status_code == 201, original.json()
    run = launch(owner, base, workflow="risk", project_id=project["id"], request_approval=True)
    url = route_path(base, run)
    assert worker.process_one(business, restricted_control, settings)
    waiting = owner.get(url).json()
    assert waiting["status"] == "waiting_approval", waiting
    assert waiting["proposal"]["kind"] == "mitigate_risk"
    approval_url = f"{BASE}/{org['id']}/approvals/{waiting['approval_id']}"
    with admin.connect() as conn:
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM agent_checkpoints.checkpoints WHERE thread_id = :thread",
                ),
                {"thread": run["id"]},
            )
            > 0
        )
    initial = detail(manager, approval_url)
    assert (
        write(
            owner, approval_url + "/approve", {"digest": initial["revision"]["digest"]}
        ).status_code
        == 403
    )
    assert (
        write(
            manager,
            approval_url + "/request-changes",
            {
                "digest": initial["revision"]["digest"],
                "reason": "Use a more specific title.",
            },
        ).status_code
        == 200
    )
    wake(admin, run)
    assert worker.process_one(business, restricted_control, settings)
    assert owner.get(url).json()["status"] == "waiting_approval"

    amended = write(
        manager,
        approval_url + "/revision",
        {
            "digest": initial["revision"]["digest"],
            "payload": {
                "title": "Confirm release effort with lead",
                "description": "Review estimates",
            },
        },
        "PATCH",
    )
    assert amended.status_code == 200, amended.json()
    modified = amended.json()["revision"]
    approved = write(manager, approval_url + "/approve", {"digest": modified["digest"]})
    assert approved.status_code == 200, approved.json()
    assert approved.json()["execution"]["status"] == "not_started"
    assert len(owner.get(path + "/tasks").json()["items"]) == 1
    execute = Services.finalize

    def interrupt_after_receipt(service, approval_id):
        outcome = execute(service, approval_id)
        assert outcome["execution"]["status"] == "executed"
        raise RuntimeError("Synthetic interruption after receipt commit.")

    with monkeypatch.context() as transient:
        transient.setattr(Services, "finalize", interrupt_after_receipt)
        wake(admin, run)
        assert worker.process_one(business, restricted_control, settings)
    assert len(owner.get(path + "/tasks").json()["items"]) == 2

    # Open a fresh pool to resume with no process-local graph or checkpoint state.
    restarted = create_database_engine(restricted_control.url.render_as_string(hide_password=False))
    try:
        wake(admin, run)
        assert worker.process_one(business, restarted, settings)
    finally:
        restarted.dispose()
    finished = owner.get(url).json()
    assert finished["status"] == "completed", finished
    assert finished["execution"]["revision"] == 2
    assert finished["execution"]["status"] == "executed"
    assert (
        write(manager, approval_url + "/approve", {"digest": modified["digest"]}).status_code == 200
    )
    wake(admin, run)
    assert not worker.process_one(business, restricted_control, settings)
    rows = owner.get(path + "/tasks").json()["items"]
    assert sorted(item["title"] for item in rows) == [
        "Confirm release effort with lead",
        "Estimate release effort",
    ]


def test_rejected_proposal_resumes_without_task_creation(review_setup):
    owner, manager, _, _, org, _, project, path, _, admin, business = review_setup
    base = f"{BASE}/{org['id']}/agents"
    assert write(owner, path + "/tasks", {"title": "Unestimated work"}).status_code == 201
    run = launch(owner, base, workflow="risk", project_id=project["id"], request_approval=True)
    settings = owner.app.state.settings
    assert worker.process_one(business, admin, settings)
    state = owner.get(route_path(base, run)).json()
    approval_url = f"{BASE}/{org['id']}/approvals/{state['approval_id']}"
    proposal = detail(manager, approval_url)
    assert (
        write(
            manager,
            approval_url + "/reject",
            {
                "digest": proposal["revision"]["digest"],
                "reason": "The team will handle it in the existing task.",
            },
        ).status_code
        == 200
    )
    wake(admin, run)
    assert worker.process_one(business, admin, settings)
    final = owner.get(route_path(base, run)).json()
    assert final["status"] == "rejected", final
    assert final["execution"] is None
    assert len(owner.get(path + "/tasks").json()["items"]) == 1
    with Session(admin) as db:
        assert db.scalar(select(AgentJob.done).where(AgentJob.id == UUID(run["id"])))


def test_planning_creates_and_validates_a_revision(review_setup):
    import json

    from test_planning import brief_fixture, plan_fixture

    from app.ai.providers import Reply

    owner, manager, _, _, org, _, _, _, _, admin, business = review_setup
    base = f"{BASE}/{org['id']}/agents"
    settings = owner.app.state.settings
    plan = plan_fixture()
    for task in plan["tasks"]:
        task["assignee_ref"] = None

    class Planner:
        def generate(self, _context, **_options):
            return Reply(json.dumps({"questions": [], "plan": plan}), None)

    run = launch(owner, base, plan_brief=brief_fixture())
    assert worker.process_one(business, admin, settings, {"planning": Planner()})
    result = owner.get(route_path(base, run)).json()
    assert result["status"] == "completed", result
    assert result["usage_bound"] > 0
    artifact_id = result["result"]["planning_id"]
    artifact = owner.get(f"{BASE}/{org['id']}/planning/runs/{artifact_id}").json()
    assert artifact["status"] == "draft"

    changed = artifact["plan"] | {"project_name": "Revised launch readiness"}
    updated = launch(
        owner,
        base,
        revision={
            "run_id": artifact_id,
            "version": artifact["version"],
            "plan": changed,
        },
        request_approval=True,
    )
    assert worker.process_one(business, admin, settings)
    waiting = owner.get(route_path(base, updated)).json()
    assert waiting["status"] == "waiting_approval", waiting
    approval_url = f"{BASE}/{org['id']}/approvals/{waiting['approval_id']}"
    revision = detail(manager, approval_url)["revision"]
    assert revision["payload"]["plan"]["project_name"] == "Revised launch readiness"
    assert (
        write(
            manager,
            approval_url + "/reject",
            {
                "digest": revision["digest"],
                "reason": "Wait until the release scope is final.",
            },
        ).status_code
        == 200
    )
    wake(admin, updated)
    assert worker.process_one(business, admin, settings)
    assert owner.get(route_path(base, updated)).json()["status"] == "rejected"


def test_meeting_agent_waits_for_existing_analysis(review_setup):
    import json

    from test_documents import upload
    from test_meetings import QUOTE, report

    from app.workers import meetings as meeting_worker

    owner, manager, _, _, org, _, project, _, _, admin, business = review_setup
    settings = owner.app.state.settings
    settings.meeting_ai_enabled = True
    owner.app.state.meeting_provider = object()
    root = f"{BASE}/{org['id']}"
    base = root + "/agents"
    meeting = write(
        owner,
        root + "/meetings",
        {
            "title": "Release checkpoint",
            "project_id": project["id"],
            "participant_ids": [],
        },
    ).json()
    assert write(manager, base + "/runs", {"meeting_id": meeting["id"]}).status_code == 404
    run = launch(owner, base, meeting_id=meeting["id"])
    assert worker.process_one(business, admin, settings)
    assert owner.get(route_path(base, run)).json()["status"] == "waiting_source"
    accepted = upload(
        owner,
        f"{root}/meetings/{meeting['id']}/source",
        "meeting.txt",
        QUOTE.encode(),
        processing_consent="true",
    )
    assert accepted.status_code == 202, accepted.json()
    assert meeting_worker.process_one(admin, settings, analyzer=lambda *_: json.dumps(report()))
    wake(admin, run)
    assert worker.process_one(business, admin, settings)
    finished = owner.get(route_path(base, run)).json()
    assert finished["status"] == "completed", finished
    assert finished["result"]["meeting_id"] == meeting["id"]
    assert finished["tools"][0]["tool"] == "meeting_intelligence"
    assert "1 action items" in finished["result"]["summary"]


def test_pending_approval_survives_api_and_worker_process_restart(review_setup, runtime_database):
    owner, manager, _, _, org, _, project, path, _, admin, business = review_setup
    _, _, role = runtime_database
    settings = owner.app.state.settings
    base = f"{BASE}/{org['id']}/agents"
    assert write(owner, path + "/tasks", {"title": "Check launch capacity"}).status_code == 201
    run = launch(owner, base, workflow="risk", project_id=project["id"], request_approval=True)
    assert worker.process_one(business, admin, settings)
    waiting = owner.get(route_path(base, run)).json()
    assert waiting["status"] == "waiting_approval"
    approval_url = f"{BASE}/{org['id']}/approvals/{waiting['approval_id']}"

    with TestClient(create_app(settings)) as restarted_manager:
        restarted_manager.cookies.update(manager.cookies)

        @event.listens_for(restarted_manager.app.state.database_engine, "connect")
        def scope_login(connection, _):
            connection.execute(f"SET ROLE {role}")
            connection.commit()

        approval = detail(restarted_manager, approval_url)
        assert approval["status"] == "pending"
        wake(admin, run)
        assert worker.process_one(business, admin, settings)
        assert len(owner.get(path + "/tasks").json()["items"]) == 1
        response = write(
            restarted_manager,
            approval_url + "/approve",
            {"digest": approval["revision"]["digest"]},
        )
        assert response.status_code == 200
        assert response.json()["execution"]["status"] == "not_started"

    wake(admin, run)
    program = """
import os

from sqlalchemy import event
from psycopg.sql import SQL, Identifier

from app.core.config import Settings
from app.persistence.database import create_database_engine
from app.workers.agents import process_one

settings = Settings(_env_file=None, app_env="test", database_url=os.environ["TEST_DATABASE_URL"])
url = settings.database_url.get_secret_value()
business = create_database_engine(url)
control = create_database_engine(url)

@event.listens_for(business, "connect")
def scope_login(connection, _):
    connection.execute(SQL("SET ROLE {}").format(Identifier(os.environ["FIXTURE_DATABASE_ROLE"])))
    connection.commit()

assert process_one(business, control, settings)
"""
    subprocess.run(
        [sys.executable, "-c", program],
        env={**os.environ, "FIXTURE_DATABASE_ROLE": role},
        check=True,
        timeout=20,
    )
    finished = owner.get(route_path(base, run)).json()
    assert finished["status"] == "completed", finished
    assert finished["execution"]["status"] == "executed"
    assert len(owner.get(path + "/tasks").json()["items"]) == 2
