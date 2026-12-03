import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from uuid import UUID

from anyio import CancelScope
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.domain import chat, identity, organizations
from app.persistence.chat import MessageEvent

router = APIRouter()
SYNC_SECONDS = 8
QUEUE_SIZE = 128


class ChatHub:
    def __init__(self, url: str):
        self.redis = Redis.from_url(url, socket_connect_timeout=0.35, socket_timeout=0.8)
        self.queues: dict[UUID, set[asyncio.Queue[UUID]]] = defaultdict(set)
        self.listeners: dict[UUID, asyncio.Task] = {}

    @staticmethod
    def topic(workspace: UUID):
        return f"operate:chat:{workspace}"

    def notify(self, workspace: UUID, event: UUID):
        for queue in self.queues.get(workspace, ()):
            if not queue.full():
                queue.put_nowait(event)

    async def publish(self, workspace: UUID, event: UUID):
        self.notify(workspace, event)
        try:
            await asyncio.wait_for(self.redis.publish(self.topic(workspace), str(event)), 1)
        except (RedisError, OSError, TimeoutError):
            # Clients also synchronize against PostgreSQL on a fixed interval.
            pass

    async def listen(self, workspace: UUID):
        while True:
            try:
                async with self.redis.pubsub() as subscription:
                    await subscription.subscribe(self.topic(workspace))
                    async for message in subscription.listen():
                        if message["type"] != "message":
                            continue
                        try:
                            event = UUID(message["data"].decode("ascii"))
                        except (ValueError, AttributeError):
                            continue
                        self.notify(workspace, event)
            except (RedisError, OSError):
                await asyncio.sleep(2)

    @asynccontextmanager
    async def subscribe(self, workspace: UUID):
        queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self.queues[workspace].add(queue)
        if workspace not in self.listeners:
            self.listeners[workspace] = asyncio.create_task(self.listen(workspace))
        try:
            yield queue
        finally:
            queues = self.queues[workspace]
            queues.remove(queue)
            if not queues:
                del self.queues[workspace]
                listener = self.listeners.pop(workspace)
                listener.cancel()
                with CancelScope(shield=True):
                    await asyncio.gather(listener, return_exceptions=True)

    async def close(self):
        for listener in self.listeners.values():
            listener.cancel()
        await asyncio.gather(*self.listeners.values(), return_exceptions=True)
        await self.redis.aclose()


def access(socket: WebSocket, workspace: UUID, token: str | None, event_id: UUID | None = None):
    with Session(socket.app.state.database_engine) as db:
        actor = identity.current_user(db, token)
        organizations.identify(db, actor)
        scope = organizations.authorize(db, actor, workspace)
        if event_id is None:
            return {"type": "sync"}
        event = db.scalar(
            select(MessageEvent).where(
                MessageEvent.organization_id == workspace, MessageEvent.id == event_id
            )
        )
        if event is None:
            return None
        try:
            chat.authorize(db, scope, event.channel_id)
        except identity.IdentityError as exc:
            if exc.status in (403, 404):
                return None
            raise
        return {
            "type": "event",
            "event_id": str(event.id),
            "channel_id": str(event.channel_id),
            "message_id": str(event.message_id) if event.message_id else None,
            "kind": event.kind,
        }


@router.websocket("/ws/v1/workspaces/{workspace_id}/chat")
async def collaboration_socket(socket: WebSocket, workspace_id: UUID):
    browser = socket.app.state.browser_auth
    if socket.headers.get("Origin") not in browser.origins:
        await socket.close(4403)
        return
    token = browser.cookie(socket, browser.access)
    try:
        initial = await run_in_threadpool(access, socket, workspace_id, token)
        async with socket.app.state.chat_hub.subscribe(workspace_id) as queue:
            await socket.accept()
            await socket.send_json(initial)
            await stream(socket, workspace_id, token, queue)
    except identity.IdentityError as exc:
        await socket.close(4401 if exc.status == 401 else 4403)
    except SQLAlchemyError:
        await socket.close(1011)
    except (WebSocketDisconnect, OSError):
        pass


async def stream(socket, workspace, token, queue):
    clock = asyncio.get_running_loop()
    next_sync = clock.time() + SYNC_SECONDS
    recent = deque(maxlen=QUEUE_SIZE)
    receive = asyncio.create_task(socket.receive())
    incoming = asyncio.create_task(queue.get())
    try:
        while True:
            await asyncio.wait(
                (receive, incoming),
                timeout=max(0, next_sync - clock.time()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if receive.done():
                if receive.result()["type"] != "websocket.disconnect":
                    await socket.close(4400)
                return
            if clock.time() >= next_sync:
                frame = await run_in_threadpool(access, socket, workspace, token)
                await socket.send_json(frame)
                next_sync = clock.time() + SYNC_SECONDS
            if incoming.done():
                event = incoming.result()
                incoming = asyncio.create_task(queue.get())
                if event not in recent:
                    recent.append(event)
                    frame = await run_in_threadpool(access, socket, workspace, token, event)
                    if frame:
                        await socket.send_json(frame)
    finally:
        receive.cancel()
        incoming.cancel()
        with CancelScope(shield=True):
            await asyncio.gather(receive, incoming, return_exceptions=True)
