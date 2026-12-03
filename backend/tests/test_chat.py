from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect
from test_projects import create_project, join
from test_workspaces import BASE, ORIGIN, create, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database

from app.api import chat_socket
from app.domain import organizations
from app.persistence.chat import MessageEvent


def setup_chat(actors):
    clients, accounts, _, admin, runtime = actors
    owner = clients["Alpha owner"]
    member = clients["New member"]
    outsider = clients["Beta owner"]
    workspace = create(owner, "Collaboration")
    member_id = join(owner, workspace, accounts["New member"], member)
    base = f"{BASE}/{workspace['id']}/chat"
    return owner, member, outsider, workspace, base, member_id, accounts, admin, runtime


def channel(client, base, **values):
    response = write(client, f"{base}/channels", {"name": "Delivery"} | values)
    assert response.status_code == 201, response.json()
    return response.json()["id"]


def send(client, path, body="Project update", **payload):
    response = write(client, path, {"body": body, "client_id": str(uuid4())} | payload)
    assert response.status_code == 201, response.json()
    return response.json()


def test_private_project_and_tenant_boundaries(actors):
    owner, member, outsider, workspace, base, member_id, accounts, _, runtime = setup_chat(actors)
    other = create(outsider, "Separate tenant")
    other_base = f"{BASE}/{other['id']}/chat"
    open_id = channel(owner, base)
    private = channel(owner, base, private=True)
    project = create_project(owner, f"{BASE}/{workspace['id']}/projects")
    project_id = channel(owner, base, project_id=project["id"])
    private_messages = f"{base}/channels/{private}/messages"
    secret = send(owner, private_messages)
    assert outsider.get(f"{base}/channels").status_code == 404
    assert outsider.get(f"{other_base}/channels/{private}").status_code == 404
    assert write(outsider, f"{base}/direct", {"membership_id": member_id}).status_code == 404
    assert (
        write(owner, f"{base}/direct", {"membership_id": other["membership_id"]}).status_code == 404
    )
    assert write(member, f"{base}/channels", {"name": "No access"}).status_code == 403
    assert member.get(private_messages).status_code == 404
    assert member.get(f"{base}/channels/{project_id}/people").status_code == 404
    assert member.get(f"{base}/channels/{open_id}/messages/{secret['id']}").status_code == 404

    with Session(runtime) as db:
        organizations.identify(db, accounts["New member"])
        organizations.set_scope(db, UUID(workspace["id"]))
        assert db.scalars(text("SELECT id FROM chat_channels")).all() == [UUID(open_id)]
        assert db.scalar(text("SELECT count(*) FROM chat_messages")) == 0
        assert db.scalar(text("SELECT count(*) FROM chat_events")) == 1

    seat = f"{base}/channels/{private}/members/{member_id}"
    assert write(owner, seat, method="PATCH").status_code == 204
    assert member.get(private_messages).json()["items"][0]["id"] == secret["id"]
    assert write(owner, seat, method="DELETE").status_code == 204
    assert member.get(private_messages).status_code == 404
    project_seat = f"{BASE}/{workspace['id']}/projects/{project['id']}/members/{member_id}"
    assert write(owner, project_seat, {"role": "viewer"}, "PATCH").status_code == 200
    send(member, f"{base}/channels/{project_id}/messages")
    assert write(owner, project_seat, method="DELETE").status_code == 204
    assert member.get(f"{base}/channels/{project_id}/messages").status_code == 404


def test_messages_threads_edits_reactions_receipts_and_durable_events(actors):
    owner, member, _, workspace, base, member_id, accounts, admin, _ = setup_chat(actors)
    observer = actors[0]["Cross-workspace member"]
    join(owner, workspace, accounts["Cross-workspace member"], observer)
    created = write(owner, f"{base}/direct", {"membership_id": member_id})
    assert created.status_code == 200, created.json()
    direct = created.json()["id"]
    again = write(member, f"{base}/direct", {"membership_id": workspace["membership_id"]})
    assert again.json()["id"] == direct
    path = f"{base}/channels/{direct}"
    messages = f"{path}/messages"
    assert observer.get(messages).status_code == 404
    assert observer.get(f"{base}/channels").json()["items"] == []
    nonce = str(uuid4())
    recipient_id = accounts["New member"].id
    body = f"Review <@{recipient_id}> <script>alert(1)</script>"
    first = send(owner, messages, body, client_id=nonce)
    assert send(owner, messages, body, client_id=nonce)["id"] == first["id"]
    assert first["mention_users"] == [{"id": str(recipient_id), "name": "New member"}]
    assert (
        write(owner, messages, {"body": f"<@{uuid4()}>", "client_id": str(uuid4())}).status_code
        == 422
    )
    reply = send(member, messages, "Working on it", thread_root_id=first["id"])
    second = send(owner, messages, "Second update")
    latest = member.get(messages, params={"limit": 1}).json()
    assert latest["items"] == [second]
    earlier = member.get(messages, params={"before": latest["next_before"]}).json()
    assert earlier["items"][0]["reply_count"] == 1
    assert member.get(messages, params={"root": first["id"]}).json()["items"] == [reply]
    item = f"{messages}/{first['id']}"
    assert write(member, item, {"body": "denied", "version": 1}, "PATCH").status_code == 403
    reacted = write(member, f"{item}/reaction", {"kind": "thanks", "enabled": True}, "PATCH")
    assert reacted.json()["reactions"] == [{"kind": "thanks", "count": 1, "mine": True}]
    assert (
        write(member, f"{item}/reaction", {"kind": "thanks", "enabled": True}, "PATCH").status_code
        == 200
    )
    assert member.get(f"{base}/channels").json()["items"][0]["unread"] == 2
    assert [n["kind"] for n in member.get(f"{base}/notifications").json()] == ["direct", "mention"]
    assert (
        write(member, f"{path}/read", {"sequence": second["sequence"]}, "PATCH").status_code == 200
    )
    assert member.get(f"{base}/channels").json()["items"][0]["unread"] == 0
    assert owner.get(item).json()["seen_by_peer"]
    assert all(n["read_at"] for n in member.get(f"{base}/notifications").json())
    edited = write(owner, item, {"body": "Updated", "version": first["version"]}, "PATCH")
    assert edited.json()["edited_at"]
    assert (
        write(owner, item, {"body": "stale", "version": first["version"]}, "PATCH").status_code
        == 409
    )
    deleted = write(owner, f"{item}?version={edited.json()['version']}", method="DELETE")
    assert deleted.json()["body"] == ""
    assert deleted.json()["deleted_at"]
    assert member.get(messages, params={"root": first["id"]}).json()["items"] == [reply]
    with Session(admin) as db:
        records = db.scalars(
            select(MessageEvent).where(MessageEvent.channel_id == UUID(direct))
        ).all()
        assert sorted(record.kind for record in records) == sorted(
            [
                "channel.created",
                "message.created",
                "message.created",
                "message.created",
                "message.reaction",
                "channel.read",
                "message.edited",
                "message.deleted",
            ]
        )
        assert len({record.id for record in records}) == len(records)


def test_socket_rejects_origins_and_tenants_and_recovers_from_disconnect(actors, monkeypatch):
    monkeypatch.setattr(chat_socket, "SYNC_SECONDS", 0.5)
    owner, member, outsider, workspace, base, member_id, _, _, _ = setup_chat(actors)
    socket_path = f"/ws/v1/workspaces/{workspace['id']}/chat"
    channel_id = channel(owner, base)
    hidden = channel(owner, base, private=True)
    messages = f"{base}/channels/{channel_id}/messages"
    with pytest.raises(WebSocketDisconnect) as unauthenticated:
        with TestClient(member.app).websocket_connect(socket_path, headers={"Origin": ORIGIN}):
            pass
    assert unauthenticated.value.code == 4401
    with pytest.raises(WebSocketDisconnect) as error:
        with outsider.websocket_connect(socket_path, headers={"Origin": ORIGIN}):
            pass
    assert error.value.code == 4403
    with pytest.raises(WebSocketDisconnect) as error:
        with member.websocket_connect(socket_path, headers={"Origin": "http://evil.invalid"}):
            pass
    assert error.value.code == 4403

    with member.websocket_connect(socket_path, headers={"Origin": ORIGIN}) as socket:
        assert socket.receive_json() == {"type": "sync"}
        send(owner, f"{base}/channels/{hidden}/messages", "Hidden")
        sent = send(owner, messages, "Online")
        for _ in range(5):
            frame = socket.receive_json()
            if frame["type"] == "event":
                break
        assert frame["type"] == "event"
        assert frame["channel_id"] == channel_id
        assert frame["message_id"] == sent["id"]
        assert "body" not in frame
    missed = send(owner, messages, "While disconnected")
    with member.websocket_connect(socket_path, headers={"Origin": ORIGIN}) as socket:
        assert socket.receive_json() == {"type": "sync"}
        assert [row["id"] for row in member.get(messages).json()["items"]] == [
            sent["id"],
            missed["id"],
        ]
        socket.send_text("unsupported")
        assert socket.receive()["code"] == 4400

    with member.websocket_connect(socket_path, headers={"Origin": ORIGIN}) as socket:
        assert socket.receive_json() == {"type": "sync"}
        removal = write(owner, f"{BASE}/{workspace['id']}/members/{member_id}", method="DELETE")
        assert removal.status_code == 204
        for _ in range(4):
            frame = socket.receive()
            if frame["type"] == "websocket.close":
                break
        assert frame["code"] == 4403


def test_redis_delivers_pointers_between_independent_hubs():
    import asyncio
    import os

    from redis.asyncio import Redis

    url = os.getenv("TEST_CHAT_REDIS_URL")
    if not url:
        pytest.skip("Set TEST_CHAT_REDIS_URL to a disposable Redis instance.")

    async def verify():
        sender, receiver = chat_socket.ChatHub(url), chat_socket.ChatHub(url)
        workspace, other, event = uuid4(), uuid4(), uuid4()
        async with Redis.from_url(url) as connection:
            try:
                async with receiver.subscribe(workspace) as queue:
                    async with asyncio.timeout(3):
                        while not (await connection.pubsub_numsub(receiver.topic(workspace)))[0][1]:
                            await asyncio.sleep(0.02)
                        await sender.publish(other, uuid4())
                        await sender.publish(workspace, event)
                        assert await queue.get() == event
                        assert queue.empty()
            finally:
                await sender.close()
                await receiver.close()

    asyncio.run(verify())
