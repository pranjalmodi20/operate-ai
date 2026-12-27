from test_chat import channel, send, setup_chat
from test_documents import upload
from test_projects import create_project
from test_tasks import make_task
from test_workspaces import BASE, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database


def test_workspace_search_applies_access_deletion_and_literal_matching(actors, tmp_path):
    owner, member, outsider, workspace, chat_path, member_id, _, _, _ = setup_chat(actors)
    owner.app.state.settings.document_local_path = str(tmp_path)
    base = f"{BASE}/{workspace['id']}"
    project = create_project(owner, f"{base}/projects", name="Quartz project")
    project_path = f"{base}/projects/{project['id']}"
    task = make_task(owner, f"{project_path}/tasks", title="Quartz task")
    private_channel = channel(owner, chat_path, private=True)
    public_channel = channel(owner, chat_path)
    public = send(owner, f"{chat_path}/channels/{public_channel}/messages", "Quartz 10% report")
    private = send(owner, f"{chat_path}/channels/{private_channel}/messages", "Quartz private")
    document = upload(owner, f"{base}/documents", "Quartz.txt", b"Quartz notes", restricted="true")
    assert document.status_code == 201, document.json()
    path = f"{base}/search"

    assert outsider.get(path, params={"q": "Quartz"}).status_code == 404
    results = member.get(path, params={"q": "Quartz"})
    assert results.status_code == 200, results.json()
    assert results.json() == {
        "projects": [],
        "tasks": [],
        "documents": [],
        "messages": [
            {
                "id": public["id"],
                "channel_id": public_channel,
                "thread_root_id": None,
                "name": "Delivery",
                "excerpt": "Quartz 10% report",
            }
        ],
    }
    assert member.get(path, params={"q": "10%"}).json()["messages"][0]["id"] == public["id"]
    assert member.get(path, params={"q": "%%"}).json()["messages"] == []
    assert member.get(path, params={"q": "  "}).status_code == 422
    assert (
        owner.get(path, params={"q": "Quartz"}).json()["documents"][0]["id"]
        == document.json()["id"]
    )
    assert {row["id"] for row in owner.get(path, params={"q": "Quartz"}).json()["messages"]} == {
        public["id"],
        private["id"],
    }

    seat = f"{project_path}/members/{member_id}"
    assert write(owner, seat, {"role": "viewer"}, "PATCH").status_code == 200
    visible = member.get(path, params={"q": "Quartz"}).json()
    assert visible["projects"][0]["id"] == project["id"]
    assert visible["tasks"][0]["id"] == task["id"]
    assert write(owner, seat, method="DELETE").status_code == 204
    assert member.get(path, params={"q": "Quartz"}).json()["tasks"] == []
    url = (
        f"{chat_path}/channels/{public_channel}/messages/{public['id']}?version={public['version']}"
    )
    assert write(owner, url, method="DELETE").status_code == 200
    assert member.get(path, params={"q": "Quartz"}).json()["messages"] == []
