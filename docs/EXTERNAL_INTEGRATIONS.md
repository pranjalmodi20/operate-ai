# External workspace integrations

Open **Workspace settings → Manage integrations**. GitHub maps repositories to projects. Google Drive, Google Calendar and Slack provide private read-only browsing with the connecting user's provider access. A connector displays **Unconfigured** until its credentials, callback URL and credential encryption key are set.

## Google Drive, Google Calendar and Slack setup

1. Apply `alembic upgrade head`. Configure the server-side `INTEGRATION_ENCRYPTION_KEY` used by the existing integration store. Create a Google OAuth web client, enable the Drive and Calendar APIs for it, and set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Register the exact callback URLs from `GOOGLE_DRIVE_CALLBACK_URL` and `GOOGLE_CALENDAR_CALLBACK_URL`. These must end in `/api/v1/integrations/google_drive/callback` and `/api/v1/integrations/google_calendar/callback`. Configure the consent screen and any required test users or verification. Drive requests `drive.readonly`, Calendar requests `calendar.readonly`, and both use the Google identity scope to display the connected account. [Google web server OAuth](https://developers.google.com/identity/protocols/oauth2/web-server) · [Drive scope requirements](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)
2. Create a Slack app with user scopes `channels:read`, `channels:history`, `groups:read`, `groups:history`, `im:read`, `im:history`, `mpim:read`, and `mpim:history`. Enable token rotation and register the exact `SLACK_CALLBACK_URL` ending in `/api/v1/integrations/slack/callback`. Set `SLACK_CLIENT_ID` and `SLACK_CLIENT_SECRET` on the API. Configure the app's workspace installation and distribution for the intended users. [Slack OAuth](https://docs.slack.dev/authentication/installing-with-oauth/) · [Slack token rotation](https://docs.slack.dev/authentication/using-token-rotation/)
3. Connect each account while signed in to Operate AI. The callback must return to the API origin and use the same browser session. In production use HTTPS and the same origin as the UI. Exclude callback query strings from proxy and access logs.
4. Use **Browse files**, **Browse calendars** or **Browse conversations**. Drive lists visible files and previews the beginning of Docs and supported text files. Calendar lists available calendars and shows upcoming events. Slack lists authorized conversations and shows message pages. The API fetches previews on demand with the user's token. The connector stores credentials and account metadata and leaves preview content at the provider. Disconnect deletes the local connection. Users can also revoke the app grant in the provider's own settings. [Slack conversation list](https://docs.slack.dev/reference/methods/conversations.list/) · [Slack conversation history](https://docs.slack.dev/reference/methods/conversations.history/)

OAuth attempts expire in ten minutes and bind to the initiating account, workspace and connector. Access and refresh tokens are encrypted server-side. The rest of the workspace cannot browse another user's connection, including another user with the Owner role. Automated tests cover connection, expiry, refresh, mocked provider access removal and disconnect. Live verification requires configured provider apps and consenting test accounts.

Revision `0018_external_accounts` widens the account ID column from bigint to string. Existing GitHub IDs keep their numeric spelling. To downgrade, disconnect all Google and Slack connections first. The downgrade stops when these connections remain.

## GitHub App setup

1. Create a GitHub App with **Metadata: read** and **Pull requests: read** as its only repository permissions. Enable expiring user authorization tokens. Configure a callback pointing to `/api/v1/integrations/github/callback` on the real API origin. Use HTTPS in production with the UI and API served from the same origin. For local authorization, use the same loopback hostname for the UI, API and configured callback.
2. Install the App on the selected repositories and obtain its OAuth client ID and client secret. Configure `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and `GITHUB_CALLBACK_URL` in the backend secret configuration. The connector uses GitHub App user tokens, whose access is limited by both the installation and the connecting user. The server rejects installations with permissions beyond this connector’s two read grants. [GitHub App user authorization](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app) · [GitHub App permissions](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/choosing-permissions-for-a-github-app)
3. Generate a separate 32-byte AES key encoded as Base64, for example with `openssl rand -base64 32`. Supply it as `INTEGRATION_ENCRYPTION_KEY` to API and Celery processes through the secret store. Store a backup securely outside PostgreSQL. Changing the key makes old credentials unreadable and requires reconnecting.
4. For event-triggered synchronization, configure the App webhook as JSON on `/api/v1/integrations/github/webhook`. Supply the same randomly generated secret to GitHub and as `GITHUB_WEBHOOK_SECRET` on the API. Subscribe to pull requests and repository events. Installation and repository-selection events also trigger a recheck. Enable signature verification with the original request body at the application. Exclude the OAuth callback query string from reverse-proxy and access logs. [GitHub webhook signature validation](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries)
5. Apply `alembic upgrade head` and restart API, Celery worker and Beat. Use the existing Redis broker. In production, set `INTEGRATION_DATABASE_URL` for the restricted queue login and keep `DATABASE_URL` for the application’s normal authorized business transactions.

Sign into Operate AI before connecting. The app binds the OAuth attempt to the initiating account and workspace for ten minutes. The callback consumes the state once, uses PKCE and requires the same signed-in account. OAuth requests `offline_access` for expiring user tokens and background synchronization. Repository permissions come from the GitHub App installation. The server encrypts access and refresh credentials with AES-256-GCM and binds ciphertext to its connection identity.

## Access and synchronization

- Each connection belongs to one Operate AI user and workspace. A user with project owner or editor access can map an authorized GitHub repository to that project. Other members, including workspace owners, cannot read a different user’s private mapping. They can connect their own account and map repositories they can access.
- The settings page displays the confirmed connection, repository-read grants and each visible mapping’s latest sync. Pull-request previews and Knowledge Agent results recheck the current GitHub installation and repository before showing metadata. GitHub outages, permission removal and rate limits suppress the preview. Agent checkpoints store the local source reference and a generic tool result. External text stays outside prompts and the shared RAG index.
- The connector synchronizes up to the 100 most recently updated pull requests per mapping. It applies conditional ETag requests, upserts by GitHub ID and removes items absent from the current window. A repository rename uses the current GitHub name. Loss of repository access purges the cached window when detected. A disconnected connection deletes local credentials, mappings and cached items. Revoke the authorization or App installation in GitHub when you also want to remove the upstream grant.
- The worker checks for due mappings every 15 seconds and schedules successful mappings for a 15-minute refresh. Verified webhook deliveries wake relevant mappings and are deduplicated for seven days. Retries use bounded backoff and honor GitHub rate-limit headers. Repository discovery is bounded to 500 displayed repositories. For larger installations, scope the App to the repositories the workspace needs.
- The connector currently supports reads. The provider REST transport exposes GET requests for repository data and POST for OAuth token operations. Future business writes require explicit provider permissions, a typed action registration and independent approval for the exact external target and payload. The approved executor must recheck current GitHub permissions and record an execution receipt. [Human-in-the-loop policy](HITL_POLICY.md)

## Production database grants

Run grants after migration with a database administrator. Substitute the API role used by `DATABASE_URL` for `operate_api`.

```sql
GRANT SELECT, INSERT, UPDATE, DELETE ON integration_connections,
  integration_sources, integration_items TO operate_api;
GRANT SELECT, INSERT, DELETE ON integration_oauth_attempts TO operate_api;
GRANT EXECUTE ON FUNCTION public.queue_github_delivery(uuid, bigint, bigint) TO operate_api;

CREATE ROLE operate_integration_worker LOGIN NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO operate_integration_worker;
GRANT EXECUTE ON FUNCTION public.integration_due_sources() TO operate_integration_worker;
GRANT EXECUTE ON FUNCTION public.defer_integration_source(uuid) TO operate_integration_worker;
```

The queue login can list due coordinates and defer an inaccessible mapping. It has no access to credential ciphertext or pull-request data. The business transaction reauthorizes the mapping owner and project. Disconnect and mapping operations are protected by the existing session and CSRF infrastructure.

## Verification with a real provider

After configuration, install the App on a test repository, connect from Integrations, map it to a project, open a pull request and confirm a GitHub webhook delivery and updated sync timestamp. Check the same mapping from a second workspace user, then remove repository access and verify that the owner’s preview and saved agent view both become unavailable. Automated tests use a mocked provider. Current implementation status and recorded checks are in the [progress log](PROGRESS.md).
