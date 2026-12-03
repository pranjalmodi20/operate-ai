from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session
from test_projects import create_project, join
from test_workspaces import BASE, ORIGIN, create, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database

from app.domain import organizations, projects


def task_collection(owner, workspace, **fields):
    base = f"{BASE}/{workspace['id']}/projects"
    project = create_project(owner, base, **fields)
    return f"{base}/{project['id']}/tasks"


def make_task(client, collection, title="Document handoff", **fields):
    response = write(client, collection, {"title": title, **fields})
    assert response.status_code == 201, response.json()
    return response.json()


def test_task_crud_status_history_and_progress(actors):
    clients, accounts, _, _, engine = actors
    owner, editor = clients["Alpha owner"], clients["New member"]
    workspace = create(owner, "Task lifecycle")
    editor_id = join(owner, workspace, accounts["New member"], editor)
    collection = task_collection(owner, workspace)
    project = collection.removesuffix("/tasks")
    assert (
        write(owner, f"{project}/members/{editor_id}", {"role": "editor"}, "PATCH").status_code
        == 200
    )
    bad = {"title": "Invalid", "start_date": "2026-12-20", "due_date": "2026-12-19"}
    assert write(editor, collection, bad).status_code == 422
    assert (
        write(editor, collection, {"title": "Invalid", "completion_percentage": 100}).status_code
        == 422
    )
    assert editor.post(collection, json={"title": "No CSRF"}).status_code == 403

    other_task = make_task(owner, collection, title="Other work", completion_percentage=20)
    original = make_task(
        editor,
        collection,
        status="todo",
        priority="urgent",
        estimated_minutes=120,
        start_date="2026-12-01",
        due_date="2026-12-20",
        assignee_ids=[editor_id],
    )
    task = f"{collection}/{original['id']}"
    workspace_tasks = f"{BASE}/{workspace['id']}/tasks"
    assert (
        editor.get(workspace_tasks, params={"mine": True}).json()["items"][0]["id"]
        == original["id"]
    )
    assert owner.get(workspace_tasks, params={"mine": True}).json()["items"] == []
    assert (
        owner.get(
            workspace_tasks,
            params={
                "status": "todo",
                "priority": "urgent",
                "due_from": "2026-12-01",
                "due_to": "2026-12-31",
            },
        ).json()["items"][0]["title"]
        == original["title"]
    )
    assert owner.get(workspace_tasks, params={"due_from": date(2027, 1, 1)}).json()["items"] == []
    assert owner.get(collection, params={"page_size": 1}).json()["has_more"] is True
    assert owner.get(task).json()["assignee_ids"] == [editor_id]

    patch = {
        "title": "New task title",
        "status": "in_progress",
        "completion_percentage": 60,
        "version": 1,
        "assignee_ids": [workspace["membership_id"]],
    }
    edited = write(editor, task, patch, "PATCH")
    assert edited.status_code == 200, edited.json()
    assert edited.json()["version"] == 2
    assert write(editor, task, patch, "PATCH").status_code == 409
    assert owner.get(project).json()["task_progress"] == {
        "total": 2,
        "completed": 0,
        "percentage": 40,
    }
    assert (
        write(editor, f"{task}/status", {"status": "in_review", "version": 2}, "PATCH").json()[
            "completion_percentage"
        ]
        == 60
    )
    assert (
        write(editor, f"{task}/status", {"status": "done", "version": 3}, "PATCH").json()[
            "completion_percentage"
        ]
        == 100
    )
    assert owner.get(project).json()["task_progress"] == {
        "total": 2,
        "completed": 1,
        "percentage": 60,
    }
    assert (
        write(owner, f"{task}/status", {"status": "backlog", "version": 4}, "PATCH").json()[
            "completion_percentage"
        ]
        == 0
    )
    history = owner.get(task).json()["activity"]
    assert any(
        row["action"] == "assignee.removed" and row["subject_membership_id"] == editor_id
        for row in history
    )
    assert any(
        row["action"] == "assignee.added"
        and row["subject_membership_id"] == workspace["membership_id"]
        for row in history
    )
    assert [
        (row["previous_value"], row["next_value"])
        for row in history
        if row["action"] == "status.changed"
    ] == [
        ("done", "backlog"),
        ("in_review", "done"),
        ("in_progress", "in_review"),
        ("todo", "in_progress"),
    ]
    assert write(editor, f"{task}?version=4", method="DELETE").status_code == 409
    assert write(editor, f"{task}?version=5", method="DELETE").status_code == 204
    assert owner.get(task).status_code == 404
    assert owner.get(project).json()["task_progress"] == {
        "total": 1,
        "completed": 0,
        "percentage": 20,
    }
    with Session(engine) as db:
        assert db.scalar(text("SELECT count(*) FROM tasks")) == 0
        organizations.identify(db, accounts["New member"])
        organizations.set_scope(db, UUID(workspace["id"]))
        assert (
            db.scalar(text("SELECT count(*) FROM task_activity WHERE action='task.deleted'")) == 1
        )
        assert db.execute(text("DELETE FROM task_activity")).rowcount == 0
        assert (
            db.scalar(text("SELECT count(*) FROM tasks WHERE id=:id"), {"id": other_task["id"]})
            == 1
        )


def test_task_dependencies_and_project_authorization(actors):
    clients, accounts, _, _, engine = actors
    owner, foreign, viewer = clients["Alpha owner"], clients["Beta owner"], clients["New member"]
    workspace = create(owner, "Task access")
    beta = create(foreign, "Foreign task access")
    viewer_id = join(owner, workspace, accounts["New member"], viewer)
    collection = task_collection(owner, workspace)
    hidden = task_collection(owner, workspace, name="Same workspace separate project")
    foreign_collection = task_collection(foreign, beta)
    project = collection.removesuffix("/tasks")
    assert (
        write(owner, f"{project}/members/{viewer_id}", {"role": "viewer"}, "PATCH").status_code
        == 200
    )
    hidden_id = make_task(owner, hidden)["id"]
    foreign_id = make_task(foreign, foreign_collection)["id"]
    assert viewer.get(f"{hidden}/{hidden_id}").status_code == 404
    assert viewer.get(f"{foreign_collection}/{foreign_id}").status_code == 404
    assert owner.get(f"{collection}/{hidden_id}").status_code == 404
    assert write(viewer, collection, {"title": "Viewer task"}).status_code == 403
    for dependency in (hidden_id, foreign_id, str(uuid4())):
        failure = write(owner, collection, {"title": "Invalid", "dependency_ids": [dependency]})
        assert failure.json()["error"]["code"] == "task_invalid_dependency"
    assert (
        write(
            owner, collection, {"title": "Invalid", "assignee_ids": [beta["membership_id"]]}
        ).json()["error"]["code"]
        == "task_invalid_assignee"
    )

    a = make_task(owner, collection, "A prerequisite")
    b = make_task(owner, collection, "B middle", dependency_ids=[a["id"]])
    c = make_task(owner, collection, "C dependent", dependency_ids=[b["id"]])
    a_url = f"{collection}/{a['id']}"
    b_url = f"{collection}/{b['id']}"
    assert viewer.get(a_url).status_code == 200
    assert (
        write(viewer, f"{a_url}/status", {"status": "done", "version": 1}, "PATCH").status_code
        == 403
    )
    assert (
        write(
            owner, a_url, {"title": "A", "version": 1, "dependency_ids": [a["id"]]}, "PATCH"
        ).json()["error"]["code"]
        == "task_dependency_self"
    )
    assert (
        write(
            owner, a_url, {"title": "A", "version": 1, "dependency_ids": [c["id"]]}, "PATCH"
        ).json()["error"]["code"]
        == "task_dependency_cycle"
    )
    assert owner.get(a_url).json()["title"] == a["title"]
    assert len(viewer.get(f"{BASE}/{workspace['id']}/tasks").json()["items"]) == 3
    assert write(owner, f"{a_url}?version=1", method="DELETE").status_code == 204
    b_read = owner.get(b_url).json()
    assert b_read["version"] == 2 and b_read["dependencies"] == []
    assert (
        write(owner, f"{project}/archive", {"archived": True, "version": 1}, "PATCH").status_code
        == 200
    )
    assert viewer.get(b_url).status_code == 200
    assert viewer.get(f"{BASE}/{workspace['id']}/tasks").json()["items"] == []
    assert (
        write(owner, f"{b_url}/status", {"status": "done", "version": 2}, "PATCH").status_code
        == 409
    )
    with Session(engine) as db:
        organizations.identify(db, accounts["New member"])
        organizations.set_scope(db, UUID(workspace["id"]))
        projects.set_scope(db, UUID(hidden.split("/")[-2]), "owner")
        assert db.scalar(text("SELECT count(*) FROM tasks WHERE id=:id"), {"id": hidden_id}) == 0
        assert db.execute(text("UPDATE tasks SET title='Unauthorized'")).rowcount == 0


def test_task_subresources_are_scoped_and_attachments_are_private(actors):
    clients, accounts, _, _, _ = actors
    owner, viewer = clients["Alpha owner"], clients["New member"]
    workspace = create(owner, "Task details")
    viewer_id = join(owner, workspace, accounts["New member"], viewer)
    collection = task_collection(owner, workspace)
    project = collection.removesuffix("/tasks")
    assert (
        write(owner, f"{project}/members/{viewer_id}", {"role": "viewer"}, "PATCH").status_code
        == 200
    )
    first = make_task(owner, collection)
    second = make_task(owner, collection)
    a, b = f"{collection}/{first['id']}", f"{collection}/{second['id']}"
    created = write(owner, f"{a}/subtasks", {"title": "Draft copy"})
    assert created.status_code == 201, created.json()
    subtask = created.json()
    update = {"title": "Finalize copy", "completed": True}
    assert write(owner, f"{b}/subtasks/{subtask['id']}", update, "PATCH").status_code == 404
    assert (
        write(owner, f"{a}/subtasks/{subtask['id']}", update, "PATCH").json()["completed"] is True
    )
    assert write(viewer, f"{a}/comments", {"body": "Unauthorized"}).status_code == 403
    assert write(owner, f"{a}/comments", {"body": "Please review the copy."}).status_code == 201
    data = b"<html>attachment data</html>"
    csrf = owner.get("/api/v1/auth/csrf", headers={"Origin": ORIGIN}).json()["csrf_token"]
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"}
    assert (
        owner.post(f"{a}/attachments?filename=empty.txt", content=b"", headers=headers).status_code
        == 422
    )
    assert (
        owner.post(
            f"{a}/attachments?filename=big.bin",
            content=b"x" * (5 * 1024 * 1024 + 1),
            headers=headers,
        ).status_code
        == 413
    )
    assert (
        owner.post(f"{a}/attachments?filename=../unsafe", content=data, headers=headers).status_code
        == 422
    )
    uploaded = owner.post(f"{a}/attachments?filename=notes.html", content=data, headers=headers)
    assert uploaded.status_code == 201, uploaded.json()
    attachment = uploaded.json()
    assert "content" not in attachment
    assert viewer.get(b + "/attachments/" + attachment["id"]).status_code == 404
    download = viewer.get(a + "/attachments/" + attachment["id"])
    assert download.content == data
    assert download.headers["content-type"] == "application/octet-stream"
    assert download.headers["content-disposition"] == "attachment; filename*=UTF-8''notes.html"
    assert download.headers["cache-control"] == "no-store"
    details = viewer.get(a).json()
    assert details["comments"][0]["body"] == "Please review the copy."
    assert details["subtasks"][0]["completed"]
    assert details["attachments"] == [attachment]
    assert write(owner, a + "/attachments/" + attachment["id"], method="DELETE").status_code == 204
    assert write(owner, a + "/subtasks/" + subtask["id"], method="DELETE").status_code == 204
