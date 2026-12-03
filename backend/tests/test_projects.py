from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session
from test_workspaces import BASE, accept, create, invite, membership, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database

from app.domain import organizations, projects

PROJECT = {
    "name": "Design Alpha",
    "description": "Review 100% of the brief",
    "start_date": "2026-12-01",
    "deadline": "2026-12-31",
    "priority": "high",
    "status": "active",
}
MILESTONE = {"name": "Design review", "due_date": "2026-12-20"}


def create_project(client, base, **fields):
    response = write(client, base, PROJECT | fields)
    assert response.status_code == 201, response.json()
    project = response.json()
    assert response.headers["location"] == f"{base}/{project['id']}"
    return project


def join(owner, workspace, account, client, role="member"):
    invitation = invite(owner, workspace, account.email, role)
    assert invitation.status_code == 201, invitation.json()
    assert accept(client, invitation.json()).status_code == 200
    return membership(client, workspace)


def test_project_visibility_permissions_and_scoped_queries(actors):
    clients, accounts, _, _, engine = actors
    owner, other, manager, viewer = (
        clients[name]
        for name in ("Alpha owner", "Beta owner", "Cross-workspace member", "New member")
    )
    alpha = create(owner, "Project permissions")
    beta = create(other, "An unrelated workspace")
    manager_id = join(owner, alpha, accounts["Cross-workspace member"], manager, "manager")
    viewer_id = join(owner, alpha, accounts["New member"], viewer)
    join(other, beta, accounts["New member"], viewer)
    a = f"{BASE}/{alpha['id']}/projects"
    b = f"{BASE}/{beta['id']}/projects"
    project = create_project(manager, a)
    hidden = create_project(owner, a, name="Design Beta", priority="low")
    foreign = create_project(other, b, name="Design Foreign")
    path = f"{a}/{project['id']}"
    assert project["owner_membership_id"] == manager_id
    assert write(viewer, a, PROJECT).status_code == 403
    assert manager.get(f"{a}/{hidden['id']}").status_code == 404
    assert owner.get(f"{a}/{foreign['id']}").status_code == 404
    assert owner.get(f"{b}/{foreign['id']}").status_code == 404
    assert viewer.get(a, params={"q": "Design"}).json()["total"] == 0
    assert (
        write(
            manager, f"{path}/members/{beta['membership_id']}", {"role": "viewer"}, "PATCH"
        ).status_code
        == 404
    )
    assert (
        write(manager, f"{path}/members/{viewer_id}", {"role": "viewer"}, "PATCH").status_code
        == 200
    )
    assert viewer.get(path).json()["access"] == "viewer"
    assert write(viewer, f"{path}/milestones", MILESTONE).status_code == 403
    assert (
        write(viewer, f"{path}/members/{manager_id}", {"role": "editor"}, "PATCH").status_code
        == 403
    )
    assert viewer.get(f"{b}/{foreign['id']}").status_code == 404
    assert viewer.get(a, params={"q": "%"}).json()["items"] == [
        project
        | {
            "updated_at": viewer.get(path).json()["updated_at"],
        }
    ]
    assert viewer.get(a, params={"q": "_"}).json()["total"] == 0
    assert owner.get(a, params={"status": "active", "priority": "high"}).json()["total"] == 1
    page = owner.get(a, params={"sort": "name_asc", "page_size": 1, "page": 2}).json()
    assert page["total"] == 2 and page["items"][0]["id"] == hidden["id"]
    with Session(engine) as db:
        assert db.scalar(text("SELECT count(*) FROM projects")) == 0
        organizations.identify(db, accounts["New member"])
        organizations.set_scope(db, UUID(alpha["id"]))
        assert db.scalars(text("SELECT id FROM projects")).all() == [UUID(project["id"])]
        assert db.scalar(text("SELECT count(*) FROM project_activity_logs")) == 0
        projects.set_scope(db, UUID(hidden["id"]), "owner")
        assert db.scalar(text("SELECT count(*) FROM project_activity_logs")) == 0
        projects.set_scope(db, UUID(project["id"]), "viewer")
        assert db.scalar(text("SELECT count(*) FROM project_activity_logs")) == 2
        assert db.execute(text("DELETE FROM project_activity_logs")).rowcount == 0
    assert write(manager, f"{path}/members/{viewer_id}", method="DELETE").status_code == 204
    assert viewer.get(path).status_code == 404


def test_project_lifecycle_logs_and_milestone_constraints(actors):
    clients, accounts, _, _, _ = actors
    owner, editor = clients["Alpha owner"], clients["New member"]
    alpha = create(owner, "Project lifecycle")
    editor_id = join(owner, alpha, accounts["New member"], editor)
    a = f"{BASE}/{alpha['id']}/projects"
    assert write(owner, a, PROJECT | {"deadline": "2026-11-30"}).status_code == 422
    assert write(owner, a, PROJECT | {"deadline": 1798675200}).status_code == 422
    assert owner.post(a, json=PROJECT).status_code == 403
    project = create_project(owner, a)
    other = create_project(owner, a, name="Separate")
    path = f"{a}/{project['id']}"
    p_member = f"{path}/members/{editor_id}"
    assert write(owner, p_member, {"role": "viewer"}, "PATCH").status_code == 200
    assert write(owner, p_member, {"role": "editor"}, "PATCH").status_code == 200
    assert write(editor, path, PROJECT | {"version": 1}, "PATCH").status_code == 403
    milestones = f"{path}/milestones"
    assert write(editor, milestones, MILESTONE | {"due_date": "2027-01-01"}).status_code == 422
    created = write(editor, milestones, MILESTONE)
    assert created.status_code == 201, created.json()
    item = created.json()
    item_url = f"{milestones}/{item['id']}"
    edit = MILESTONE | {"status": "completed", "version": item["version"]}
    assert (
        write(owner, f"{a}/{other['id']}/milestones/{item['id']}", edit, "PATCH").status_code == 404
    )
    assert write(editor, item_url, edit, "PATCH").json()["status"] == "completed"
    assert write(editor, item_url, edit, "PATCH").status_code == 409
    assert (
        write(owner, path, PROJECT | {"version": 1, "deadline": "2026-12-19"}, "PATCH").json()[
            "error"
        ]["code"]
        == "milestones_outside_project_dates"
    )
    edited = write(owner, path, PROJECT | {"version": 1, "name": "Delivery"}, "PATCH")
    assert edited.json()["version"] == 2
    archive = f"{path}/archive"
    assert write(editor, archive, {"version": 2, "archived": True}, "PATCH").status_code == 403
    assert write(owner, archive, {"version": 1, "archived": True}, "PATCH").status_code == 409
    archived = write(owner, archive, {"version": 2, "archived": True}, "PATCH")
    assert archived.json()["archived_at"]
    assert owner.get(a).json()["total"] == 1
    assert owner.get(a, params={"archive": "archived"}).json()["total"] == 1
    assert write(editor, milestones, MILESTONE).status_code == 409
    assert write(owner, archive, {"version": 3, "archived": False}, "PATCH").status_code == 200
    assert write(editor, f"{item_url}?version=2", method="DELETE").status_code == 204

    details = owner.get(path).json()
    events = {event["action"]: event for event in details["activity"]}
    assert set(events) == {
        "project.created",
        "project.updated",
        "member.added",
        "member.role_updated",
        "milestone.created",
        "milestone.updated",
        "milestone.removed",
        "project.archived",
        "project.restored",
    }
    assert events["milestone.updated"]["actor_name"] == "New member"
    assert events["milestone.updated"]["target_name"] == MILESTONE["name"]
    assert details["milestones"] == []


def test_project_ownership_transfer_and_workspace_revocation(actors):
    clients, accounts, _, _, _ = actors
    owner, manager, member = (
        clients[name] for name in ("Alpha owner", "Cross-workspace member", "New member")
    )
    alpha = create(owner, "Ownership continuity")
    manager_id = join(owner, alpha, accounts["Cross-workspace member"], manager, "manager")
    member_id = join(owner, alpha, accounts["New member"], member)
    a = f"{BASE}/{alpha['id']}"
    base = f"{a}/projects"
    project = create_project(manager, base)
    path = f"{base}/{project['id']}"
    delete_manager = f"{a}/members/{manager_id}"
    assert write(owner, delete_manager, method="DELETE").status_code == 409
    transfer = PROJECT | {"version": 1, "owner_membership_id": member_id}
    assert write(manager, path, transfer, "PATCH").status_code == 422
    assert (
        write(manager, f"{path}/members/{member_id}", {"role": "viewer"}, "PATCH").status_code
        == 200
    )
    assert write(manager, path, transfer, "PATCH").json()["owner_membership_id"] == member_id
    assert manager.get(path).json()["access"] == "editor"
    assert member.get(path).json()["access"] == "owner"
    assert write(owner, delete_manager, method="DELETE").status_code == 204
    assert manager.get(path).status_code == 404
    details = member.get(path).json()
    assert [entry["membership_id"] for entry in details["members"]] == [member_id]
    assert details["activity"][0]["action"] == "project.owner_changed"
