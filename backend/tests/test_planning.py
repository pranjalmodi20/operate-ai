import json
import os
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal

import pytest
from test_approvals import decide, detail
from test_projects import join
from test_workspaces import BASE, create, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database

from app.ai import planning_schema as schemas
from app.ai import providers
from app.core.config import Settings
from app.domain import action_policy


def plan_fixture():
    first = {
        "key": "prepare",
        "title": "Prepare launch checklist",
        "description": "Draft the checklist.",
        "priority": "normal",
        "start_date": "2026-12-07",
        "due_date": "2026-12-08",
        "estimated_hours": 4,
        "required_skills": ["Writing"],
        "assignee_ref": "m1",
        "dependency_keys": [],
        "subtasks": ["Collect release notes"],
        "acceptance_criteria": ["All release actions have an owner."],
    }
    second = {
        **first,
        "key": "review",
        "title": "Review launch checklist",
        "start_date": "2026-12-09",
        "due_date": "2026-12-10",
        "dependency_keys": ["prepare"],
        "subtasks": [],
    }
    return {
        "project_name": "Launch readiness",
        "objectives": ["Prepare a launch checklist"],
        "requirements": ["Document owners"],
        "assumptions": ["Reviews take place on weekdays"],
        "missing_information": [],
        "milestones": [
            {
                "name": "Checklist accepted",
                "description": "Sign off on the checklist",
                "due_date": "2026-12-11",
                "acceptance_criteria": ["Checklist approved"],
            }
        ],
        "tasks": [second, first],
        "risks": [{"risk": "Unavailable reviewer", "mitigation": "Select a backup"}],
        "acceptance_criteria": ["Checklist approved and shared internally"],
    }


def brief_fixture():
    return {
        "brief": "Prepare a delivery plan for the release checklist.",
        "start_date": "2026-12-07",
        "deadline": "2026-12-11",
        "team_size": 1,
        "business_requirements": "Each item has an owner and is reviewed.",
        "constraints": "No weekend work.",
        "priorities": "Review before release.",
    }


class MockProvider:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def generate(self, context, **options):
        self.calls.append((json.loads(context), options))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return providers.Reply(json.dumps(item), providers.Tokens(200, 300))


@pytest.fixture
def workspace_fixture(actors):
    clients, accounts, _, _, _ = actors
    owner, manager, member, foreign = (
        clients[name]
        for name in (
            "Alpha owner",
            "Cross-workspace member",
            "New member",
            "Beta owner",
        )
    )
    workspace = create(owner, "Planning lab")
    other = create(foreign, "Independent planning lab")
    join(owner, workspace, accounts["Cross-workspace member"], manager, "manager")
    membership_id = join(owner, workspace, accounts["New member"], member)
    base = f"{BASE}/{workspace['id']}"
    update = write(
        member,
        f"{base}/members/{membership_id}/profile",
        {"skills": ["Writing"], "weekly_hours": 10},
        "PATCH",
    )
    assert update.status_code == 200, update.json()
    settings = owner.app.state.settings
    owner.app.state.settings = settings.model_copy(
        update={
            "ai_provider": "openai",
            "ai_model": "test-planner",
            "ai_input_usd_per_million": Decimal("1"),
            "ai_output_usd_per_million": Decimal("2"),
        }
    )
    return owner, manager, member, foreign, base, membership_id, other


def install(client, *responses):
    provider = MockProvider(*responses)
    client.app.state.planning_provider = provider
    return provider


def generate(client, base, data):
    response = write(client, base + "/planning/runs", data)
    assert response.status_code == 201, response.json()
    return response.json()


def test_clarification_does_not_invent_data_or_invoke_provider(workspace_fixture):
    owner, _, member, _, base, membership_id, _ = workspace_fixture
    provider = install(owner, {"questions": ["Who signs off on the release?"], "plan": None})
    info = generate(member, base, {"brief": "Draft a release checklist."})
    assert info["status"] == "clarification" and info["plan"] is None
    assert info["usage"]["attempts"] == 0 and provider.calls == []
    assert "What is the hard project deadline?" in info["questions"]
    answer = generate(member, base, brief_fixture() | {"member_ids": [membership_id]})
    assert answer["status"] == "clarification"
    assert answer["questions"] == ["Who signs off on the release?"]
    provider_context = provider.calls[0][0]
    assert provider_context["team"] == [{"ref": "m1", "skills": ["Writing"], "weekly_hours": 10}]
    assert membership_id not in json.dumps(provider_context)
    assert Decimal(answer["usage"]["estimated_usd"]) == Decimal("0.0008")


def test_workload_and_dependencies_validate_before_review(workspace_fixture):
    owner, _, member, foreign, base, membership_id, other = workspace_fixture
    data = brief_fixture() | {"member_ids": [membership_id]}
    bad = plan_fixture()
    bad["tasks"][1]["dependency_keys"] = ["review"]
    provider = install(
        owner, {"questions": [], "plan": bad}, {"questions": [], "plan": plan_fixture()}
    )
    assert (
        write(
            member,
            base + "/planning/runs",
            data
            | {
                "member_ids": [other["membership_id"]],
            },
        ).status_code
        == 422
    )
    assert provider.calls == []
    failed = generate(member, base, data)
    assert failed["error_code"] == "planner_invalid_output" and failed["plan"] is None
    assert failed["usage"]["output_tokens"] == 300
    good = generate(member, base, data)
    path = base + "/planning/runs/" + good["id"]
    assert owner.get(path).status_code == 404
    assert foreign.get(path).status_code == 404

    for updates in (
        {"estimated_hours": 16},
        {"assignee_ref": "m2"},
        {"required_skills": ["Security"]},
        {"dependency_keys": ["missing"]},
        {"due_date": "2027-01-04"},
    ):
        edited = plan_fixture()
        edited["tasks"][0].update(updates)
        response = write(member, path, {"version": 1, "plan": edited}, "PATCH")
        assert response.status_code == 422, response.json()
    assert detail(member, path)["version"] == 1
    assert owner.get(base + "/projects").json()["items"] == []


def test_edits_and_independent_approval_create_everything_atomically(workspace_fixture):
    owner, manager, member, foreign, base, membership_id, other = workspace_fixture
    install(owner, {"questions": [], "plan": plan_fixture()})
    assert any(
        row["membership_id"] == membership_id and row["weekly_hours"] == 10
        for row in member.get(base + "/planning/team").json()["items"]
    )
    draft = generate(member, base, brief_fixture() | {"member_ids": [membership_id]})
    assert draft["status"] == "draft"
    path = base + "/planning/runs/" + draft["id"]
    changed = deepcopy(draft["plan"])
    changed["project_name"] = "Reviewed launch plan"
    edited = write(member, path, {"version": 1, "plan": changed}, "PATCH")
    assert edited.status_code == 200, edited.json()
    submission = write(member, path + "/submit", {"version": 2})
    assert submission.status_code == 200, submission.json()
    assert write(member, path + "/submit", {"version": 2}).json() == submission.json()
    approval = base + "/approvals/" + submission.json()["approval_id"]
    visible = detail(manager, approval)
    assert visible["project_id"] is None
    assert visible["revision"]["payload"]["plan"]["project_name"] == changed["project_name"]
    assert visible["revision"]["original_state"]["team_size"] == 1
    assert len(manager.get(base + "/approvals").json()["items"]) == 1
    assert foreign.get(f"{BASE}/{other['id']}/approvals/{visible['id']}").status_code == 404
    assert owner.get(base + "/projects").json()["items"] == []
    assert decide(member, approval).status_code == 403
    outcome = decide(manager, approval)
    assert outcome.status_code == 200, outcome.json()
    result = outcome.json()["execution"]
    assert result["status"] == "executed", result
    assert decide(manager, approval).json()["execution"] == result
    project = base + "/projects/" + result["result"]["project_id"]
    saved = detail(member, project)
    assert saved["name"] == changed["project_name"]
    assert saved["milestones"][0]["name"] == "Checklist accepted"
    rows = member.get(project + "/tasks").json()["items"]
    assert len(rows) == 2
    first, second = [detail(member, project + "/tasks/" + row["id"]) for row in rows]
    assert first["assignee_ids"] == [membership_id]
    assert (
        first["estimated_minutes"] == 240
        and first["subtasks"][0]["title"] == "Collect release notes"
    )
    assert second["dependencies"] == [{"id": first["id"], "title": first["title"]}]
    assert len(owner.get(base + "/projects").json()["items"]) == 1


def test_roster_changes_after_submission_invalidate_approval(workspace_fixture):
    owner, manager, member, _, base, membership_id, _ = workspace_fixture
    install(owner, {"questions": [], "plan": plan_fixture()})
    draft = generate(member, base, brief_fixture() | {"member_ids": [membership_id]})
    path = base + "/planning/runs/" + draft["id"]
    assert member.get(base + "/planning/runs").json()[0]["id"] == draft["id"]
    assert manager.get(base + "/planning/runs").json() == []
    review = write(member, path + "/submit", {"version": 1})
    assert review.status_code == 200
    assert (
        write(
            member,
            f"{base}/members/{membership_id}/profile",
            {"skills": ["Writing"], "weekly_hours": 1},
            "PATCH",
        ).status_code
        == 200
    )
    outcome = decide(manager, base + "/approvals/" + review.json()["approval_id"]).json()
    assert outcome["execution"]["error_code"] == "approval_stale"
    assert owner.get(base + "/projects").json()["items"] == []


def test_provider_failures_retry_at_most_once_and_report_usage(workspace_fixture, monkeypatch):
    owner, _, member, _, base, membership_id, _ = workspace_fixture
    monkeypatch.setattr(providers.time, "sleep", lambda _: None)
    provider = install(
        owner,
        providers.ProviderError("planner_rate_limited", retryable=True, retry_after=1),
        providers.ProviderError("planner_timeout", retryable=True),
    )
    row = generate(member, base, brief_fixture() | {"member_ids": [membership_id]})
    assert row["status"] == "failed" and row["error_code"] == "planner_timeout"
    assert row["usage"]["attempts"] == 2 and row["usage"]["input_tokens"] is None
    assert len(provider.calls) == 2
    provider = install(
        owner, providers.ProviderError("planner_rate_limited", retryable=True, retry_after=9)
    )
    row = generate(member, base, brief_fixture() | {"member_ids": [membership_id]})
    assert row["error_code"] == "planner_rate_limited" and len(provider.calls) == 1


def test_new_project_rolls_back_on_handler_failure(workspace_fixture, monkeypatch):
    owner, manager, member, _, base, membership_id, _ = workspace_fixture
    install(owner, {"questions": [], "plan": plan_fixture()})
    draft = generate(member, base, brief_fixture() | {"member_ids": [membership_id]})
    response = write(member, base + f"/planning/runs/{draft['id']}/submit", {"version": 1})
    assert response.status_code == 200, response.json()
    approval = base + "/approvals/" + response.json()["approval_id"]
    policy = action_policy.ACTIONS["workspace_plan_publish"]

    def fail_after_writes(*args):
        policy.handler(*args)
        raise RuntimeError("simulated failure")

    monkeypatch.setitem(
        action_policy.ACTIONS, "workspace_plan_publish", replace(policy, handler=fail_after_writes)
    )
    outcome = decide(manager, approval)
    assert outcome.json()["execution"]["status"] == "failed"
    assert owner.get(base + "/projects").json()["items"] == []


def test_provider_transports_send_structured_output_and_normalize_usage(monkeypatch):
    output = json.dumps({"questions": ["What is the deadline?"], "plan": None})
    results = iter(
        [
            {
                "status": "completed",
                "output": [
                    {"type": "message", "content": [{"type": "output_text", "text": output}]}
                ],
                "usage": {"input_tokens": 10, "output_tokens": 8},
            },
            {
                "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": output}]}}],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 8,
                    "thoughtsTokenCount": 2,
                },
            },
        ]
    )
    calls = []

    def transport(url, headers, payload, timeout):
        calls.append((url, headers, payload, timeout))
        return next(results)

    monkeypatch.setattr(providers, "post", transport)
    openai = providers.OpenAI("mock-model", "test-placeholder")
    gemini = providers.Gemini("mock-model", "test-placeholder")
    assert openai.generate("{}", timeout=6, max_tokens=1000).usage == providers.Tokens(10, 8)
    assert gemini.generate("{}", timeout=6, max_tokens=1000).usage == providers.Tokens(10, 10)
    config = calls[0][2]["text"]["format"]
    assert config["strict"] and config["schema"]["additionalProperties"] is False
    assert calls[0][2]["store"] is False
    assert calls[1][2]["generationConfig"]["responseJsonSchema"] == config["schema"]
    assert "key=" not in calls[1][0]


@pytest.mark.skipif(os.getenv("RUN_REAL_PLANNER") != "1", reason="cost-bearing provider smoke test")
def test_real_provider_optional():
    settings = Settings()
    provider = providers.configured_provider(settings)
    answer = provider.generate(
        json.dumps(
            {
                "brief": "Prepare a checklist for a small internal software release.",
                "start_date": "2030-01-07",
                "deadline": "2030-01-11",
                "team_size": 1,
                "business_requirements": "Checklist records sign-off.",
                "team": [],
            }
        ),
        timeout=settings.ai_timeout_seconds,
        max_tokens=settings.ai_max_output_tokens,
    )
    parsed = schemas.Generation.model_validate_json(answer.text)
    assert parsed.plan is not None or parsed.questions
