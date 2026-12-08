"""Deterministic supervisor and private, bounded agent workflows."""

import re
from typing import Annotated, Literal, Protocol, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import Field, StrictBool, StringConstraints, model_validator

from app.ai.planning_schema import Brief, Line, Name, Plan, Schema

Agent = Literal["planning", "monitoring", "risk", "knowledge", "meeting", "reporting"]
AGENTS = ("planning", "monitoring", "risk", "knowledge", "meeting", "reporting")
GRAPH_VERSION = 1
MAX_STEPS = 9


class DraftRevision(Schema):
    run_id: UUID
    version: Annotated[int, Field(strict=True, ge=1)]
    plan: Plan


class MeetingProposal(Schema):
    action_id: UUID
    title: Name
    description: Line
    share_with_project_reviewers: StrictBool


class Request(Schema):
    workflow: Agent | Literal["auto"] = "auto"
    project_id: UUID | None = None
    meeting_id: UUID | None = None
    github_source: UUID | None = None
    question: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1200)] = ""
    plan_brief: Brief | None = None
    revision: DraftRevision | None = None
    meeting_action: MeetingProposal | None = None
    request_approval: StrictBool = False

    @model_validator(mode="after")
    def check_parameters(self):
        agent = route(self)
        if agent == "planning" and bool(self.plan_brief) == bool(self.revision):
            raise ValueError("Provide one plan brief or draft revision.")
        if agent != "planning" and (self.plan_brief or self.revision):
            raise ValueError("Plan inputs belong to the Planning Agent.")
        if agent == "meeting" and not self.meeting_id:
            raise ValueError("Select a meeting.")
        if agent != "meeting" and (self.meeting_id or self.meeting_action):
            raise ValueError("Meeting inputs belong to the Meeting Agent.")
        if self.meeting_action and not self.meeting_action.share_with_project_reviewers:
            raise ValueError("Confirm sharing the reviewed task text.")
        if self.request_approval and agent not in ("planning", "risk"):
            raise ValueError("This workflow does not accept the approval flag.")
        if agent in ("monitoring", "risk", "reporting") and not self.project_id:
            raise ValueError("Select a project.")
        if self.github_source and (agent != "knowledge" or not self.project_id):
            raise ValueError("GitHub analysis requires the Knowledge Agent and a mapped project.")
        if agent == "knowledge" and not self.github_source and len(self.question) < 2:
            raise ValueError("Enter a workspace question.")
        if "\x00" in self.question:
            raise ValueError("Enter a valid workspace question.")
        return self


def route(request: Request) -> Agent:
    if request.workflow != "auto":
        return request.workflow
    if request.github_source:
        return "knowledge"
    if request.plan_brief or request.revision:
        return "planning"
    if request.meeting_id:
        return "meeting"
    if request.project_id:
        if re.search(r"\b(risks?|blockers?|blocked|mitigat\w*)\b", request.question, re.I):
            return "risk"
        if re.search(r"\b(report|weekly update|status report)\b", request.question, re.I):
            return "reporting"
        if re.search(r"\b(monitor|health|progress)\b", request.question, re.I):
            return "monitoring"
    return "knowledge"


class Evidence(TypedDict):
    kind: str
    id: str


class ToolResult(TypedDict):
    tool: str
    summary: str


class Proposal(TypedDict):
    kind: Literal["publish_plan", "mitigate_risk", "meeting_task"]
    target: str


class Execution(TypedDict):
    status: Literal["not_started", "executing", "executed", "failed"]
    revision: int | None
    result: dict | None
    error_code: str | None


class State(TypedDict, total=False):
    graph_version: int
    workflow_id: str
    organization_id: str
    user_id: str
    project_id: str | None
    workflow: Agent
    tools: list[ToolResult]
    evidence: list[Evidence]
    result: dict
    proposal: Proposal
    approval_id: str
    approval_status: str
    execution: Execution
    status: Literal[
        "running",
        "waiting_approval",
        "resuming",
        "completed",
        "failed",
        "expired",
        "rejected",
        "cancelled",
    ]


class Tools(Protocol):
    def supervisor(self) -> Agent: ...
    def specialize(self, agent: Agent) -> dict: ...
    def propose(self, proposal: Proposal) -> str: ...
    def finalize(self, approval_id: str) -> dict: ...


def supervise(_state: State, runtime: Runtime[Tools]):
    return {"workflow": runtime.context.supervisor(), "status": "running"}


def specialized(name):
    def run(_state: State, runtime: Runtime[Tools]):
        return runtime.context.specialize(name)

    return run


def submit(state: State, runtime: Runtime[Tools]):
    return {
        "approval_id": runtime.context.propose(state["proposal"]),
        "status": "waiting_approval",
    }


def await_decision(state: State):
    # Clients cannot resume graphs. The worker ignores the interrupt result entirely.
    interrupt({"approval_id": state["approval_id"]})
    return {"status": "resuming"}


def finalize(state: State, runtime: Runtime[Tools]):
    return runtime.context.finalize(state["approval_id"])


def after_specialist(state: State):
    return "submit" if state.get("proposal") else END


def compile_graph(checkpointer):
    graph = (
        StateGraph(State, context_schema=Tools)
        .add_node("supervisor", supervise)
        .add_node("submit", submit)
        .add_node("await_decision", await_decision)
        .add_node("finalize", finalize)
        .add_edge(START, "supervisor")
        .add_conditional_edges("supervisor", lambda state: state["workflow"], list(AGENTS))
        .add_edge("submit", "await_decision")
        .add_edge("await_decision", "finalize")
        .add_edge("finalize", END)
    )
    for name in AGENTS:
        graph.add_node(name, specialized(name))
        graph.add_conditional_edges(name, after_specialist, ["submit", END])
    return graph.compile(checkpointer=checkpointer)
