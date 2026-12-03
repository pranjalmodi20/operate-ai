# Real-time team collaboration

Open a workspace and select **Messages**. Use **Channel** to create a workspace or project conversation. An optional private channel requires an invitation from its creator. Use **New DM** to open the single conversation assigned to you and another member of that workspace. Direct messages and private channels stay out of other members’ conversation lists and notification menus.

Use the mention button to choose someone with access to the conversation. Mentions, direct messages, and replies to your own message appear in the notification bell. Select a notification to open the message or thread. **Mark read** advances your conversation watermark through the newest message loaded in the conversation or in a thread you opened. This clears notifications through that sequence and updates unread counts. Direct-message senders can see when their messages fall within the peer’s read watermark.

## Permissions

| Conversation | Who can open and participate | Who can create and manage |
| --- | --- | --- |
| Open workspace | Active workspace members | Workspace owners and managers can create. |
| Private workspace | Creator and invited active workspace members | The creator manages invitations while they retain Owner or Manager access. |
| Open project | Workspace owners and authorized project owners, editors and viewers | Project owners and editors can create. |
| Private project | Creator and invited workspace members who also have project access | The creator manages invitations while they retain project Owner or Editor access. |
| Direct message | The two participants while they have workspace access | Either participant can open the pair. Sending requires both to be active workspace members. |

Authors can edit or delete their own messages. A deleted message retains a placeholder and existing replies. Replies have one level. Archived project conversations allow history and receipts. Workspace or project access changes apply on new requests and on subsequent WebSocket delivery. A workspace owner needs a private channel invitation like any other participant.

## Data and delivery

PostgreSQL stores messages and conversation state. Apply `alembic upgrade head` to install revision `0010_chat`. Run `docker compose up -d --wait postgres redis` for local cross-process delivery. Each API instance uses the same `REDIS_URL`. Route both `/api/v1` and `/ws/v1` to FastAPI in a same-origin production deployment and enable WebSocket upgrades on the reverse proxy.

The transaction records message event IDs and related resource IDs. The API publishes committed event pointers to a workspace Redis topic and fans them out locally. Each socket rechecks session and resource visibility after receiving a pointer. The browser fetches current content through the REST API. Redis Pub/Sub delivery is transient. The client refreshes after reconnect and every eight seconds, including when PostgreSQL remains available during a broker outage. The PostgreSQL event stream remains available for a future authorized consumer.

Message text is plain text with explicit mention tokens. It is untrusted workspace content. The collaboration service does not run it through an LLM or use it for project or task changes. Future analysis must resolve sources under the reader’s current scope, treat message content as data, and use the existing approval workflow for proposed mutations. [Human-in-the-loop policy](HITL_POLICY.md)

## Verification

Run `pytest tests/test_chat.py` from `backend/` with `TEST_DATABASE_URL` pointing to a migrated, disposable PostgreSQL database. Set `TEST_CHAT_REDIS_URL` to a disposable Redis server to verify distribution between independent application hubs. Run `npm run test:e2e -- tests/chat.spec.ts` from `frontend/` with the test backend, frontend, and invitation mailbox configured as described in the README. [Local development and browser test setup](../README.md)
