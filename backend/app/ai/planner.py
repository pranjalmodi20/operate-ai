import json
from dataclasses import dataclass
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context
from pydantic import ValidationError

from app.ai import planning_schema as schemas
from app.ai import providers
from app.core.config import Settings


class State(TypedDict, total=False):
    brief: schemas.Brief
    roster: list[schemas.TeamMember]
    reply: providers.Reply
    attempts: list[providers.Attempt]
    result: dict


@dataclass(frozen=True)
class Context:
    provider: providers.Provider
    settings: Settings


def request_draft(state: State, runtime: Runtime[Context]) -> dict:
    context = json.dumps(
        {
            **state["brief"].model_dump(mode="json", exclude={"member_ids"}),
            "team": [item.for_provider() for item in state["roster"]],
        },
        ensure_ascii=False,
    )
    attempts: list[providers.Attempt] = []
    try:
        response = providers.complete(
            runtime.context.provider, context, runtime.context.settings, attempts
        )
    except providers.ProviderError as error:
        return {"attempts": attempts, "result": {"status": "failed", "error_code": error.code}}
    return {"attempts": attempts, "reply": response}


def validate_draft(state: State) -> dict:
    try:
        answer = schemas.Generation.model_validate_json(state["reply"].text)
        if answer.plan is None or answer.plan.missing_information:
            return {
                "result": {
                    "status": "clarification",
                    "questions": answer.questions
                    if answer.plan is None
                    else answer.plan.missing_information,
                }
            }
        schemas.validate_plan(answer.plan, state["brief"], state["roster"])
        return {"result": {"status": "draft", "plan": answer.plan.model_dump(mode="json")}}
    except (ValidationError, schemas.InvalidPlan, RecursionError, TypeError):
        attempts = state["attempts"]
        invalid = providers.Attempt("planner_invalid_output", attempts[-1].usage)
        return {
            "attempts": [*attempts[:-1], invalid],
            "result": {"status": "failed", "error_code": "planner_invalid_output"},
        }


def next_step(state: State):
    return "validate_draft" if "reply" in state else END


WORKFLOW = (
    StateGraph(State, context_schema=Context)
    .add_node("request_draft", request_draft)
    .add_node("validate_draft", validate_draft)
    .add_edge(START, "request_draft")
    .add_conditional_edges("request_draft", next_step, ["validate_draft", END])
    .add_edge("validate_draft", END)
    .compile()
)


def generate(
    brief: schemas.Brief,
    roster: list[schemas.TeamMember],
    settings: Settings,
    provider: providers.Provider | None,
) -> tuple[dict, list[providers.Attempt]]:
    try:
        provider = provider or providers.configured_provider(settings)
    except providers.ProviderError as error:
        return {"status": "failed", "error_code": error.code}, []
    with tracing_context(enabled=False):
        result = WORKFLOW.invoke(
            {"brief": brief, "roster": roster}, context=Context(provider, settings)
        )
    return result["result"], result["attempts"]
