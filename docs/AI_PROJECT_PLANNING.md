# AI project planning

From a workspace, choose **Projects → Plan with AI**. Enter the brief, start date, deadline, team size, and business requirements. Add priorities and constraints and select workspace members whose profile skills and availability should inform the plan. The wizard asks for missing essential information before calling the provider. It also displays clarification questions returned by the provider. After a valid draft, edit the plan, preview dependencies, and submit it for independent review. Recent planning runs and the draft URL let the requester return to the approval and execution result.

A workspace Owner or Manager other than the requester reviews the exact revision in Approval Center. Approval creates the complete project, roster, milestones, tasks, subtasks, and dependencies in one transaction. The reviewer becomes the project owner. The requester and selected members are added as Editors when they do not already own the new project. A failed or stale approval leaves an execution receipt and rolls back the project changes.

## Provider configuration

Install backend dependencies and apply Alembic revision `0008_planning`. Configure the deployed backend environment or the ignored `backend/.env`.

| Variable | Purpose |
| --- | --- |
| `AI_PROVIDER` | `openai` or `gemini`. Leave unset to disable model calls. |
| `AI_MODEL` | The exact provider model ID. Choose a model that supports structured output. |
| `OPENAI_API_KEY`, `GEMINI_API_KEY` | Configure the key for the selected provider on the backend. |
| `AI_TIMEOUT_SECONDS`, `AI_MAX_ATTEMPTS`, `AI_MAX_OUTPUT_TOKENS` | Per-attempt transport timeout, maximum attempts, and maximum generated tokens. Defaults are 12 seconds, 2 attempts, and 8,000 tokens. |
| `AI_RUNS_PER_HOUR`, `AI_WORKSPACE_RUNS_PER_HOUR` | Rate limits for both requesting account and workspace. Defaults are 8 and 24 runs. |
| `AI_INPUT_USD_PER_MILLION`, `AI_OUTPUT_USD_PER_MILLION` | Optional decimal rates for estimated usage cost. Configure both using the selected model’s pricing. |

The LangGraph workflow requests provider-supported JSON Schema output and checks the response with Pydantic and deterministic scheduling rules. It has no project mutation capabilities. LangSmith tracing is disabled for planning. The provider receives the brief and selected skills, weekly hours, and short member aliases. The app keeps user IDs, names, and emails out of the structured team input. Raw provider errors are excluded from logs and browser responses.

The planner bounds retries and input and output sizes. It retries transient transport or provider errors when the retry delay fits its time budget. Local clarification and draft edits make no paid calls. Runs record provider, model, prompt version, per-attempt outcomes, and reported input and output token counts. Estimated cost uses the configured rates and the token counts the provider returned. Failed attempts with unreported usage may incur provider charges. Estimates may therefore cover only known usage. The provider invoice remains authoritative.

Schedules use Monday through Friday, a maximum of eight hours per person per day, and the selected profiles’ weekly hours. Estimates are distributed evenly across a task’s working days. Selected members with unknown availability cannot receive suggested assignments. The team-size limit also bounds unassigned scheduled work. Existing assignments across other projects are outside this calculation.

[OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs) · [Gemini structured outputs](https://ai.google.dev/gemini-api/docs/structured-output) · [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)

## Tests

From `backend/`, run the suite against a migrated disposable PostgreSQL database.

```sh
pytest -q tests/test_planning.py
```

Mocked tests cover both HTTP adapters, clarification, failure and retries, invalid dependencies and workloads, review, and transactional publication. The real-provider smoke test is opt-in and may incur provider charges. Use a configured key and synthetic data.

```sh
RUN_REAL_PLANNER=1 pytest -q tests/test_planning.py -k real_provider_optional
```

The Playwright fixture can exercise publication without a model account. Start the backend fixture from `backend/` with `TEST_DATABASE_URL` set to a migrated disposable database. Configure the test API to use the isolated SMTP port, and allow the test frontend origin. Build or start the frontend with its test API base.

```sh
PYTHONPATH=tests uvicorn planner_browser_app:create_app --factory --host 127.0.0.1 --port 8000
```

From `frontend/`, run the planner scenarios. Use a separate test API instance for the rest of the browser suite when running both groups with independent accounts, so the production registration rate limit remains in force.

```sh
PLAYWRIGHT_MOCK_PLANNER=1 PLAYWRIGHT_MAILPIT_URL=http://127.0.0.1:8025 npm run test:e2e -- planner.spec.ts
```
