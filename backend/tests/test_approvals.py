from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import text, update
from sqlalchemy.orm import Session
from test_projects import create_project, join
from test_tasks import make_task
from test_workspaces import BASE, ORIGIN, create, membership, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database

from app.domain import action_policy, approvals, organizations, projects
from app.persistence.approvals import ApprovalRequest
from app.persistence.identity import utcnow


@pytest.fixture
def review_setup(actors):
    clients, accounts, _, admin, engine = actors
    owner = clients["Alpha owner"]
    manager = clients["Cross-workspace member"]
    member = clients["New member"]
    outsider = clients["Beta owner"]
    org = create(owner, "Review workspace")
    foreign = create(outsider, "Independent review workspace")
    manager_id = join(owner, org, accounts["Cross-workspace member"], manager, "manager")
    member_id = join(owner, org, accounts["New member"], member)
    project = create_project(owner, f"{BASE}/{org['id']}/projects")
    project_url = f"{BASE}/{org['id']}/projects/{project['id']}"
    for membership_id in (manager_id, member_id):
        response = write(
            owner, f"{project_url}/members/{membership_id}", {"role": "editor"}, "PATCH"
        )
        assert response.status_code == 200, response.json()
    return (
        owner,
        manager,
        member,
        outsider,
        org,
        foreign,
        project,
        project_url,
        accounts,
        admin,
        engine,
    )


def submission(project, action_type="task_create", target_id=None, payload=None, **options):
    return {
        "action_type": action_type,
        "target_id": target_id or project["id"],
        "payload": {"title": "Review the editorial draft"} if payload is None else payload,
        "reasoning": "Give the team time to review before release.",
        "evidence": [{"kind": "project", "id": project["id"]}],
        **options,
    }


def submit(client, org, project_url, data):
    response = write(client, project_url + "/approvals", data)
    assert response.status_code == 201, response.json()
    result = response.json()
    assert result["execution_status"] == "not_started"
    path = f"{BASE}/{org['id']}/approvals/{result['id']}"
    assert response.headers["location"] == path
    return path


def detail(client, url):
    response = client.get(url)
    assert response.status_code == 200, response.json()
    return response.json()


def decide(client, url, action="approve", **data):
    digest = detail(client, url)["revision"]["digest"]
    return write(client, f"{url}/{action}", {"digest": digest, **data})


def test_review_permissions_tenant_scope_and_policy_validation(review_setup):
    owner, manager, member, outsider, org, foreign, project, path, accounts, _, engine = (
        review_setup
    )
    request = submit(owner, org, path, submission(project))
    latest = detail(manager, request)
    digest = latest["revision"]["digest"]
    assert latest["can_review"]
    assert not detail(owner, request)["can_review"]
    assert decide(owner, request).status_code == 403
    assert decide(member, request).status_code == 403
    assert manager.post(request + "/approve", json={"digest": digest}).status_code == 403
    assert outsider.get(request).status_code == 404
    wrong_url = f"{BASE}/{foreign['id']}/approvals/{latest['id']}"
    assert outsider.get(wrong_url + "/execution").status_code == 404
    assert write(outsider, wrong_url + "/approve", {"digest": digest}).status_code == 404
    assert outsider.get(f"{BASE}/{foreign['id']}/approvals").json()["items"] == []
    assert (
        write(manager, path + "/approvals", submission(project, "sql", payload={})).status_code
        == 422
    )
    invalid = {"title": "Invalid", "execute_sql": "SELECT 1"}
    assert (
        write(manager, path + "/approvals", submission(project, payload=invalid)).status_code == 422
    )
    foreign_project = create_project(outsider, f"{BASE}/{foreign['id']}/projects")
    assert (
        write(
            manager,
            path + "/approvals",
            submission(project, evidence=[{"kind": "project", "id": foreign_project["id"]}]),
        ).status_code
        == 404
    )
    with Session(engine) as db:
        assert db.scalar(text("SELECT count(*) FROM approval_requests")) == 0
        organizations.identify(db, accounts["Cross-workspace member"])
        organizations.set_scope(db, UUID(org["id"]))
        projects.set_scope(db, UUID(project["id"]), "editor")
        assert db.scalar(text("SELECT count(*) FROM approval_requests")) == 1
        assert db.execute(text("UPDATE approval_revisions SET reasoning='changed'")).rowcount == 0
        assert db.execute(text("DELETE FROM approval_audit_logs")).rowcount == 0
    assert owner.get(path + "/tasks").json()["items"] == []


def test_independent_approval_and_concurrent_replay(review_setup):
    owner, manager, member, _, org, _, project, path, *_ = review_setup
    request = submit(member, org, path, submission(project))
    proposed = detail(manager, request)
    csrf = manager.get("/api/v1/auth/csrf", headers={"Origin": ORIGIN}).json()["csrf_token"]

    def approve():
        return manager.post(
            request + "/approve",
            json={"digest": proposed["revision"]["digest"]},
            headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: approve(), range(2)))
    assert all(result.status_code == 200 for result in results), [
        result.json() for result in results
    ]
    first, second = (result.json() for result in results)
    assert first["status"] == "approved"
    assert first["execution"]["status"] == "executed" and first["execution"] == second["execution"]
    assert len(first["decisions"]) == 1
    task_id = first["execution"]["result"]["task_id"]
    assert [item["id"] for item in owner.get(path + "/tasks").json()["items"]] == [task_id]
    assert [event["event"] for event in first["audit"]] == [
        "execution.executed",
        "execution.started",
        "request.approved",
        "request.submitted",
    ]
    assert manager.get(request + "/execution").json() == first["execution"]


def test_changes_requested_revision_and_terminal_rejection(review_setup):
    owner, manager, member, _, org, _, project, path, *_ = review_setup
    request = submit(member, org, path, submission(project))
    initial_digest = detail(manager, request)["revision"]["digest"]
    changed = decide(manager, request, "request-changes", reason="Clarify who reviews the draft.")
    assert changed.json()["status"] == "changes_requested"
    assert decide(manager, request).status_code == 409
    revised = write(
        member,
        request + "/revision",
        {
            "digest": initial_digest,
            "payload": {"title": "Design team review the draft"},
        },
        "PATCH",
    )
    assert revised.status_code == 200, revised.json()
    revision = revised.json()
    assert revision["status"] == "pending" and revision["current_revision"] == 2
    assert revision["revision"]["digest"] != initial_digest
    assert detail(owner, request + "/revisions/1")["digest"] == initial_digest
    assert write(manager, request + "/approve", {"digest": initial_digest}).status_code == 409
    rejected = decide(manager, request, "reject", reason="The draft has already been reviewed.")
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["execution"]["status"] == "not_started"
    assert decide(manager, request).status_code == 409
    assert owner.get(path + "/tasks").json()["items"] == []

    cancelled = submit(member, org, path, submission(project))
    cancellation = decide(member, cancelled, "cancel")
    assert cancellation.json()["status"] == "cancelled"
    assert decide(manager, cancelled).status_code == 409


def test_reviewer_modifies_and_stale_proposal_fails(review_setup):
    owner, manager, member, _, org, _, project, path, *_ = review_setup
    task = make_task(owner, path + "/tasks", priority="normal")
    request = submit(
        member, org, path, submission(project, "task_priority", task["id"], {"priority": "high"})
    )
    shown = detail(manager, request)
    assert shown["revision"]["original_state"]["priority"] == "normal"
    changed = write(
        manager,
        request + "/revision",
        {
            "digest": shown["revision"]["digest"],
            "payload": {"priority": "urgent"},
        },
        "PATCH",
    )
    assert changed.status_code == 200, changed.json()
    assert changed.json()["revision"]["payload"] == {"priority": "urgent"}
    task_url = f"{path}/tasks/{task['id']}"
    assert detail(owner, task_url)["priority"] == "normal"
    assert decide(manager, request).json()["execution"]["status"] == "executed"
    assert detail(owner, task_url)["priority"] == "urgent"

    stale = submit(
        member, org, path, submission(project, "task_priority", task["id"], {"priority": "low"})
    )
    version = detail(owner, task_url)["version"]
    assert (
        write(
            owner, task_url + "/status", {"status": "todo", "version": version}, "PATCH"
        ).status_code
        == 200
    )
    failed = decide(manager, stale).json()
    assert failed["status"] == "approved"
    assert failed["execution"]["error_code"] == "approval_stale"
    assert failed["execution"]["status"] == "failed"
    assert detail(owner, task_url)["priority"] == "urgent"


def test_expired_and_revoked_requests_are_blocked(review_setup):
    owner, manager, member, _, org, _, project, path, _, admin, _ = review_setup
    request = submit(member, org, path, submission(project))
    with Session(admin) as db, db.begin():
        db.execute(
            update(ApprovalRequest)
            .where(ApprovalRequest.id == UUID(request.split("/")[-1]))
            .values(expires_at=utcnow() - timedelta(minutes=1))
        )
    assert detail(manager, request)["status"] == "expired"
    response = decide(manager, request)
    assert response.status_code == 409 and response.json()["error"]["code"] == "approval_expired"
    assert detail(owner, request)["execution"]["status"] == "not_started"
    assert (
        owner.get(f"{BASE}/{org['id']}/approvals?status=expired").json()["items"][0]["status"]
        == "expired"
    )

    revoked = submit(member, org, path, submission(project))
    manager_url = f"{BASE}/{org['id']}/members/{membership(manager, org)}"
    assert write(owner, manager_url, {"role": "member"}, "PATCH").status_code == 200
    assert decide(manager, revoked).status_code == 403
    assert write(owner, manager_url, {"role": "manager"}, "PATCH").status_code == 200
    member_id = membership(member, org)
    assert write(owner, f"{path}/members/{member_id}", method="DELETE").status_code == 204
    outcome = decide(manager, revoked).json()
    assert outcome["execution"]["error_code"] == "approval_permissions_changed"
    assert member.get(revoked).status_code == 404
    assert owner.get(path + "/tasks").json()["items"] == []


def test_execution_failure_rolls_back_entire_plan(review_setup, monkeypatch):
    owner, manager, member, _, org, _, project, path, *_ = review_setup
    request = submit(
        member,
        org,
        path,
        submission(
            project,
            "project_plan_publish",
            payload={
                "tasks": [{"title": "Draft launch notes"}, {"title": "Prepare checklist"}],
                "milestones": [{"name": "Demo", "due_date": "2026-12-20"}],
            },
        ),
    )
    policy = action_policy.ACTIONS["project_plan_publish"]

    def fail_after_writes(*args):
        policy.handler(*args)
        raise RuntimeError("simulated executor failure")

    monkeypatch.setitem(
        action_policy.ACTIONS, "project_plan_publish", replace(policy, handler=fail_after_writes)
    )
    outcome = decide(manager, request)
    assert outcome.status_code == 200, outcome.json()
    result = outcome.json()
    assert result["execution"]["status"] == "failed"
    assert result["execution"]["error_code"] == "approval_execution_failed"
    assert result["execution"]["result"] is None
    assert detail(owner, path)["milestones"] == []
    assert owner.get(path + "/tasks").json()["items"] == []
    assert decide(manager, request).json()["execution"] == result["execution"]
    assert member.get(path).json()["version"] == project["version"]


def test_registered_handlers_use_scoped_domain_actions(review_setup):
    owner, manager, member, _, org, _, project, path, *_ = review_setup
    collection = path + "/tasks"
    existing = make_task(owner, collection, title="Prerequisite")
    task = make_task(owner, collection, title="Release", start_date="2026-12-04")
    task_url = f"{collection}/{task['id']}"

    def run(requester, reviewer, action, target, payload):
        request = submit(requester, org, path, submission(project, action, target, payload))
        outcome = decide(reviewer, request)
        assert outcome.status_code == 200, outcome.json()
        assert outcome.json()["execution"]["status"] == "executed", outcome.json()["execution"]
        return outcome.json()["execution"]["result"]

    assert (
        run(
            member,
            manager,
            "task_reassign",
            task["id"],
            {
                "assignee_ids": [org["membership_id"]],
            },
        )["task_id"]
        == task["id"]
    )
    assert detail(owner, task_url)["assignee_ids"] == [org["membership_id"]]
    run(member, manager, "task_deadline", task["id"], {"due_date": "2026-12-24"})
    assert detail(owner, task_url)["due_date"] == "2026-12-24"
    run(member, manager, "task_dependencies", task["id"], {"dependency_ids": [existing["id"]]})
    assert detail(owner, task_url)["dependencies"][0]["id"] == existing["id"]

    batch = run(
        member,
        manager,
        "project_plan_publish",
        project["id"],
        {
            "tasks": [{"title": "Draft launch checklist"}],
            "milestones": [{"name": "Launch", "due_date": "2026-12-20"}],
        },
    )
    assert len(batch["task_ids"]) == len(batch["milestone_ids"]) == 1
    run(member, manager, "milestone_delete", batch["milestone_ids"][0], {})
    assert detail(owner, path)["milestones"] == []
    run(member, manager, "task_delete", task["id"], {})
    assert owner.get(task_url).status_code == 404

    managerial_project = create_project(manager, f"{BASE}/{org['id']}/projects", name="Delivery")
    manager_path = f"{BASE}/{org['id']}/projects/{managerial_project['id']}"
    for action, fields in (
        ("project_reschedule", {"start_date": "2026-12-04", "deadline": "2027-01-02"}),
        ("project_priority", {"priority": "low"}),
        ("project_archive", {"archived": True}),
    ):
        proposal = submission(managerial_project, action, payload=fields)
        request = submit(manager, org, manager_path, proposal)
        assert decide(owner, request).json()["execution"]["status"] == "executed"
    assert detail(owner, manager_path)["deadline"] == "2027-01-02"
    assert detail(owner, manager_path)["priority"] == "low"
    assert detail(owner, manager_path)["archived_at"] is not None


def test_read_only_actions_have_no_mutation_handler():
    for action in (
        "read_only_analysis",
        "risk_detection",
        "internal_report",
        "routine_notification",
    ):
        assert not action_policy.approval_required(action)
        assert action not in action_policy.ACTIONS
    assert action_policy.approval_required("task_priority")


def test_scoped_agent_fixture_submits_but_cannot_decide(review_setup):
    owner, manager, member, _, org, _, project, path, accounts, _, engine = review_setup
    requester = accounts["New member"]
    with Session(engine) as db, db.begin():
        organizations.identify(db, requester)
        workspace = organizations.authorize(db, requester, UUID(org["id"]), write=True)
        scope = projects.authorize(db, workspace, UUID(project["id"]))
        request = approvals.submit(
            db,
            scope,
            requester,
            agent_name="Editorial planning fixture",
            action_type="task_create",
            target_id=scope.project.id,
            payload={"title": "Review generated release notes"},
            reasoning="Create a scoped review task for the launch.",
            evidence=[],
            expires_in_minutes=60,
        )
        url = f"{BASE}/{org['id']}/approvals/{request.id}"
    assert detail(owner, url)["agent_name"] == "Editorial planning fixture"
    assert owner.get(path + "/tasks").json()["items"] == []
    assert decide(member, url).status_code == 403
    assert decide(manager, url).json()["execution"]["status"] == "executed"
