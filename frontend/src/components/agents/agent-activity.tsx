"use client";

import { Activity, ArrowUpRight, Plus } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { SourcePreview } from "@/components/assistant/workspace-assistant";
import { Feedback } from "@/components/auth/fields";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import { agentError, agents, statuses, workflows, type Run, type Workflow } from "@/lib/agents";
import { approvalPath, approvalStatuses, executionError } from "@/lib/approvals";
import type { Citation } from "@/lib/assistant";
import { meetings } from "@/lib/meetings";
import { plannerPath } from "@/lib/planning";
import { projectPath, projects } from "@/lib/projects";
import { workspacePath } from "@/lib/workspace-navigation";

const control = "min-h-10 w-full rounded-lg border bg-background px-3 py-1 text-sm";
const active = new Set(["queued", "running", "waiting_source", "waiting_approval"]);
const proposalNames = {
  publish_plan: "Publish the project plan",
  mitigate_risk: "Create a mitigation task",
  meeting_task: "Create a meeting follow-up task",
};
const toolNames: Record<string, string> = {
  project_progress: "Project and task progress",
  dependency_and_workload_risks: "Dependencies and workload risks",
  project_report: "Project report",
  planning_validation: "Project planning and validation",
  structured_project_data: "Exact project data",
  workspace_retrieval: "Authorized workspace retrieval",
  meeting_intelligence: "Meeting analysis",
};
const failures: Record<string, string> = {
  agent_token_budget: "The workflow reached its model budget.",
  agent_retry_exhausted: "The workflow exhausted its retries.",
  agent_source_timeout: "The meeting analysis did not finish in time.",
  agent_meeting_unavailable: "The meeting analysis is unavailable.",
  agent_worker_failed: "The workflow could not finish after retrying.",
  workspace_permission_denied: "The required permissions changed or are unavailable.",
  workspace_resource_not_found: "The workflow no longer has access to the required resource.",
};

function useTick() {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") setTick((value) => value + 1);
    }, 3500);
    return () => window.clearInterval(timer);
  }, []);
  return tick;
}

export function AgentActivity() {
  const { workspace } = useWorkspace();
  const tick = useTick();
  const [launching, setLaunching] = useState(false);
  const [selected, setSelected] = useState<string>();
  const [page, setPage] = useState(1);
  const runs = useLoad(
    useCallback(() => {
      void tick;
      return agents.list(workspace.id, page);
    }, [workspace.id, page, tick]),
    agentError,
  );

  return (
    <section className="grid gap-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Agent Activity</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Follow your workflows, reviews, and execution results.
          </p>
        </div>
        <Dialog open={launching} onOpenChange={setLaunching}>
          <DialogTrigger asChild>
            <Button>
              <Plus aria-hidden="true" /> Start workflow
            </Button>
          </DialogTrigger>
          {launching && (
            <Launch
              workspace={workspace.id}
              onSaved={(run) => {
                setLaunching(false);
                setSelected(run.id);
                setPage(1);
                runs.refresh();
              }}
            />
          )}
        </Dialog>
      </header>
      {runs.error && (
        <div className="grid gap-2">
          <Feedback error message={runs.error} />
          <Button variant="secondary" className="w-fit" onClick={runs.reload}>
            Retry activity
          </Button>
        </div>
      )}
      {!runs.data && !runs.error && <Skeleton className="h-24" aria-label="Loading workflows" />}
      {runs.data && !runs.error && (
        <div className="overflow-hidden rounded-xl border bg-card">
          {!runs.data.items.length && (
            <div className="grid justify-items-center gap-2 p-8 text-center">
              <Activity className="text-primary" aria-hidden="true" />
              <h2 className="font-semibold">No workflows yet</h2>
              <p className="text-sm text-muted-foreground">
                Start a workflow to review its progress and evidence.
              </p>
            </div>
          )}
          <ul className="divide-y" aria-label="Agent workflows">
            {runs.data.items.map((run) => (
              <li key={run.id}>
                <button
                  type="button"
                  className="flex w-full flex-wrap items-center justify-between gap-2 px-4 py-3 text-left hover:bg-muted/60 focus-visible:outline-2 focus-visible:outline-primary"
                  onClick={() => setSelected(run.id)}
                >
                  <span>
                    <span className="block text-sm font-medium">{workflows[run.workflow]}</span>
                    <span className="text-xs text-muted-foreground">
                      {new Date(run.created_at).toLocaleString()}
                    </span>
                  </span>
                  <span className="rounded-full border px-2 py-0.5 text-xs text-muted-foreground">
                    {statuses[run.status]}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {(page > 1 || runs.data.has_more) && (
            <div className="flex gap-2 border-t p-3">
              {page > 1 && (
                <Button variant="secondary" size="small" onClick={() => setPage(page - 1)}>
                  Previous
                </Button>
              )}
              {runs.data.has_more && (
                <Button variant="secondary" size="small" onClick={() => setPage(page + 1)}>
                  Next
                </Button>
              )}
            </div>
          )}
        </div>
      )}
      <Dialog
        open={Boolean(selected)}
        onOpenChange={(open) => {
          if (!open) setSelected(undefined);
        }}
      >
        {selected && <RunPanel key={selected} workspace={workspace.id} id={selected} tick={tick} />}
      </Dialog>
    </section>
  );
}

function Launch({ workspace, onSaved }: { workspace: string; onSaved: (run: Run) => void }) {
  const [workflow, setWorkflow] = useState<Workflow>("auto");
  const [project, setProject] = useState("");
  const [projectSearch, setProjectSearch] = useState("");
  const [meeting, setMeeting] = useState("");
  const [meetingCursor, setMeetingCursor] = useState<string>();
  const [question, setQuestion] = useState("");
  const [brief, setBrief] = useState("");
  const [requirements, setRequirements] = useState("");
  const [start, setStart] = useState("");
  const [deadline, setDeadline] = useState("");
  const [team, setTeam] = useState("");
  const [approval, setApproval] = useState(false);
  const [actionId, setActionId] = useState("");
  const [taskTitle, setTaskTitle] = useState("");
  const [taskDescription, setTaskDescription] = useState("");
  const [share, setShare] = useState(false);
  const action = useAction(agentError);
  const projectList = useLoad(
    useCallback(
      () =>
        projects.list(workspace, {
          q: projectSearch,
          status: "",
          priority: "",
          archive: "active",
          sort: "name_asc",
          page: 1,
        }),
      [workspace, projectSearch],
    ),
    agentError,
  );
  const meetingList = useLoad(
    useCallback(
      () =>
        workflow === "meeting" ? meetings.list(workspace, meetingCursor) : Promise.resolve(null),
      [workspace, workflow, meetingCursor],
    ),
    agentError,
  );
  const meetingDetails = useLoad(
    useCallback(
      () => (meeting ? meetings.details(workspace, meeting) : Promise.resolve(null)),
      [workspace, meeting],
    ),
    agentError,
  );
  const plan = workflow === "planning";
  const isMeeting = workflow === "meeting";
  const hasQuestion = workflow === "knowledge" || workflow === "auto";
  const needsProject = ["risk", "reporting", "monitoring"].includes(workflow);

  function submit(event: FormEvent) {
    event.preventDefault();
    void action.perform(async () => {
      const data = {
        workflow,
        project_id: !plan && !isMeeting && project ? project : null,
        meeting_id: isMeeting && meeting ? meeting : null,
        question: hasQuestion ? question : "",
        request_approval: (plan || workflow === "risk") && approval,
        plan_brief: plan
          ? {
              brief,
              business_requirements: requirements,
              start_date: start || null,
              deadline: deadline || null,
              team_size: team ? Number(team) : null,
            }
          : null,
        meeting_action:
          isMeeting && actionId
            ? {
                action_id: actionId,
                title: taskTitle,
                description: taskDescription,
                share_with_project_reviewers: share,
              }
            : null,
      };
      onSaved(await agents.launch(workspace, data));
    });
  }

  return (
    <DialogContent className="p-5 sm:p-6">
      <DialogTitle className="pr-8 font-semibold">Start workflow</DialogTitle>
      <DialogDescription className="mt-1 text-sm text-muted-foreground">
        Choose an agent or let the supervisor route your question.
      </DialogDescription>
      <form className="mt-4 grid gap-3" onSubmit={submit}>
        <label className="grid gap-1 text-sm">
          Workflow
          <select
            className={control}
            value={workflow}
            onChange={(event) => {
              setWorkflow(event.target.value as Workflow);
              setApproval(false);
              setMeeting("");
              setActionId("");
              setShare(false);
            }}
          >
            {Object.entries(workflows).map(([key, name]) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        </label>
        {!isMeeting && !plan && (
          <>
            <label className="grid gap-1 text-sm">
              Find a project
              <Input
                maxLength={120}
                value={projectSearch}
                onChange={(event) => setProjectSearch(event.target.value)}
              />
            </label>
            <label className="grid gap-1 text-sm">
              Project context
              <select
                className={control}
                required={needsProject}
                value={project}
                onChange={(event) => setProject(event.target.value)}
              >
                <option value="">{needsProject ? "Choose a project" : "Workspace"}</option>
                {project && !projectList.data?.items.some((item) => item.id === project) && (
                  <option value={project}>Selected project</option>
                )}
                {projectList.data?.items.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            {projectList.error && <Feedback error message={projectList.error} />}
          </>
        )}
        {hasQuestion && (
          <label className="grid gap-1 text-sm">
            Question
            <textarea
              required
              maxLength={1200}
              value={question}
              className={control}
              onChange={(event) => setQuestion(event.target.value)}
            />
          </label>
        )}
        {plan && (
          <>
            <label className="grid gap-1 text-sm">
              Project brief
              <textarea
                required
                maxLength={4000}
                value={brief}
                className={control}
                onChange={(event) => setBrief(event.target.value)}
              />
            </label>
            <label className="grid gap-1 text-sm">
              Business requirements
              <textarea
                maxLength={4000}
                value={requirements}
                className={control}
                onChange={(event) => setRequirements(event.target.value)}
              />
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="grid gap-1 text-sm">
                Start date
                <Input
                  type="date"
                  value={start}
                  onChange={(event) => setStart(event.target.value)}
                />
              </label>
              <label className="grid gap-1 text-sm">
                Deadline
                <Input
                  type="date"
                  value={deadline}
                  onChange={(event) => setDeadline(event.target.value)}
                />
              </label>
            </div>
            <label className="grid gap-1 text-sm">
              Team size
              <Input
                type="number"
                min={1}
                max={20}
                value={team}
                onChange={(event) => setTeam(event.target.value)}
              />
            </label>
          </>
        )}
        {isMeeting && (
          <>
            <label className="grid gap-1 text-sm">
              Meeting
              <select
                className={control}
                required
                value={meeting}
                onChange={(event) => {
                  setMeeting(event.target.value);
                  setActionId("");
                  setShare(false);
                }}
              >
                <option value="">Choose a meeting</option>
                {meeting && !meetingList.data?.items.some((item) => item.id === meeting) && (
                  <option value={meeting}>Selected meeting</option>
                )}
                {meetingList.data?.items.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.title}
                  </option>
                ))}
              </select>
            </label>
            {meetingList.data?.next_cursor && (
              <Button
                type="button"
                size="small"
                variant="secondary"
                onClick={() => setMeetingCursor(meetingList.data?.next_cursor ?? undefined)}
              >
                More meetings
              </Button>
            )}
            {meetingList.error && <Feedback error message={meetingList.error} />}
            {meetingDetails.data?.id === meeting &&
              meetingDetails.data?.can_submit &&
              meetingDetails.data.actions.length > 0 && (
                <>
                  <label className="grid gap-1 text-sm">
                    Action item for approval
                    <select
                      className={control}
                      value={actionId}
                      onChange={(event) => {
                        const id = event.target.value;
                        const item = meetingDetails.data?.actions.find((entry) => entry.id === id);
                        setActionId(id);
                        setTaskTitle(item?.title ?? "");
                        setTaskDescription(item?.description ?? "");
                        setShare(false);
                      }}
                    >
                      <option value="">Review analysis only</option>
                      {meetingDetails.data.actions
                        .filter((item) => !item.approval_id)
                        .map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.title}
                          </option>
                        ))}
                    </select>
                  </label>
                  {actionId && (
                    <>
                      <label className="grid gap-1 text-sm">
                        Reviewed task title
                        <Input
                          required
                          maxLength={120}
                          value={taskTitle}
                          onChange={(event) => setTaskTitle(event.target.value)}
                        />
                      </label>
                      <label className="grid gap-1 text-sm">
                        Reviewed task description
                        <textarea
                          required
                          maxLength={300}
                          className={control}
                          value={taskDescription}
                          onChange={(event) => setTaskDescription(event.target.value)}
                        />
                      </label>
                      <label className="flex items-start gap-2 text-sm">
                        <input
                          className="mt-1"
                          type="checkbox"
                          required
                          checked={share}
                          onChange={(event) => setShare(event.target.checked)}
                        />{" "}
                        Share the reviewed title and description with project reviewers.
                      </label>
                    </>
                  )}
                </>
              )}
          </>
        )}
        {(plan || workflow === "risk") && (
          <label className="flex items-start gap-2 text-sm">
            <input
              className="mt-1"
              type="checkbox"
              checked={approval}
              onChange={(event) => setApproval(event.target.checked)}
            />{" "}
            {plan
              ? "Submit a completed draft for approval"
              : "Propose a mitigation task for approval"}
          </label>
        )}
        {action.error && <Feedback error message={action.error} />}
        <Button type="submit" disabled={action.busy}>
          {action.busy ? "Starting…" : "Start workflow"}
        </Button>
      </form>
    </DialogContent>
  );
}

function RunPanel({ workspace, id, tick }: { workspace: string; id: string; tick: number }) {
  const [citation, setCitation] = useState<Citation>();
  const request = useLoad(
    useCallback(() => {
      void tick;
      return agents.detail(workspace, id);
    }, [workspace, id, tick]),
    agentError,
  );
  const run = request.error ? undefined : request.data;
  return (
    <DialogContent className="max-w-3xl space-y-4 p-5 sm:p-6">
      <div>
        <DialogTitle className="pr-8 text-lg font-semibold">
          {run ? workflows[run.workflow] : "Workflow details"}
        </DialogTitle>
        <DialogDescription className="text-sm text-muted-foreground">
          Workflow status and decision summary
        </DialogDescription>
      </div>
      {request.error && (
        <div className="grid gap-2">
          <Feedback error message={request.error} />
          <Button className="w-fit" variant="secondary" onClick={request.reload}>
            Retry details
          </Button>
        </div>
      )}
      {!run && !request.error && <Skeleton className="h-24" aria-label="Loading workflow" />}
      {run && (
        <>
          <p className="rounded-lg bg-muted/60 px-3 py-2 text-sm font-medium" role="status">
            {statuses[run.status]}
          </p>
          {run.error_code && (
            <Feedback
              error
              message={
                failures[run.error_code] ??
                (run.execution ? executionError(run.error_code) : "The workflow could not finish.")
              }
            />
          )}
          {active.has(run.status) && !run.result.summary && (
            <p className="text-sm text-muted-foreground">
              This panel updates as the worker progresses.
            </p>
          )}
          {run.result.summary && <p className="text-sm wrap-anywhere">{run.result.summary}</p>}
          {run.result.project_name && (
            <dl className="grid gap-2 rounded-lg border p-3 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-muted-foreground">Project</dt>
                <dd>{run.result.project_name}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Completion</dt>
                <dd>{run.result.completion_percentage}%</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Deadline</dt>
                <dd>{run.result.deadline}</dd>
              </div>
              {run.result.milestones_total !== undefined && (
                <div>
                  <dt className="text-muted-foreground">Milestones</dt>
                  <dd>
                    {run.result.milestones_complete} of {run.result.milestones_total} complete
                  </dd>
                </div>
              )}
              {run.result.workload_alerts !== undefined && (
                <div>
                  <dt className="text-muted-foreground">Workload alerts</dt>
                  <dd>{run.result.workload_alerts}</dd>
                </div>
              )}
              {run.result.forecast && (
                <div>
                  <dt className="text-muted-foreground">Forecast</dt>
                  <dd>{run.result.forecast}</dd>
                </div>
              )}
            </dl>
          )}
          {run.result.risks && run.result.risks.length > 0 && (
            <section>
              <h3 className="font-semibold">Risks and blockers</h3>
              <ul className="mt-2 grid gap-2">
                {run.result.risks.map((risk, index) => (
                  <li key={index} className="rounded-lg border p-2 text-sm">
                    <strong>{risk.summary}</strong>
                    <p className="mt-1 text-muted-foreground">{risk.explanation}</p>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {run.result.questions && run.result.questions.length > 0 && (
            <section>
              <h3 className="font-semibold">Clarification needed</h3>
              <ul className="ml-5 list-disc text-sm">
                {run.result.questions.map((question) => (
                  <li key={question}>{question}</li>
                ))}
              </ul>
            </section>
          )}
          {run.result.github && (
            <section className="grid gap-2 text-sm" aria-label="GitHub pull request analysis">
              {"unavailable" in run.result.github ? (
                <p>GitHub evidence is unavailable. Check the current connection and access.</p>
              ) : (
                <>
                  <h3 className="wrap-anywhere font-semibold">{run.result.github.repository}</h3>
                  <p>
                    {run.result.github.open} open · {run.result.github.drafts} drafts ·{" "}
                    {run.result.github.closed} closed in the latest 100 updated pull requests.
                  </p>
                </>
              )}
            </section>
          )}
          {run.result.meeting && (
            <section className="grid gap-2 text-sm">
              <h3 className="font-semibold">{run.result.meeting.title}</h3>
              <p className="wrap-anywhere whitespace-pre-wrap">{run.result.meeting.summary}</p>
              <h4 className="font-medium">Decisions</h4>
              {run.result.meeting.decisions.length === 0 && (
                <p className="text-muted-foreground">No decisions identified.</p>
              )}
              <ul className="grid gap-1">
                {run.result.meeting.decisions.map((decision, index) => (
                  <li key={index} className="wrap-anywhere">
                    <span className="mr-2 rounded bg-muted px-1.5 text-xs">
                      {decision.classification === "explicit" ? "Explicit" : "Inferred"}
                    </span>
                    {decision.text}
                  </li>
                ))}
              </ul>
              <h4 className="font-medium">Proposed actions</h4>
              {run.result.meeting.actions.length === 0 && (
                <p className="text-muted-foreground">No actions identified.</p>
              )}
              <ul className="grid gap-1">
                {run.result.meeting.actions.map((action, index) => (
                  <li key={index} className="wrap-anywhere">
                    <strong>{action.title}</strong>
                    <p className="text-muted-foreground">{action.description}</p>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {run.result.answer && (
            <section className="grid gap-2">
              <h3 className="font-semibold">Answer</h3>
              {run.result.answer.parts.map((part, index) => (
                <div key={index} className="rounded-lg border p-2 text-sm">
                  <p className="wrap-anywhere whitespace-pre-wrap">{part.text}</p>
                  {part.citation && (
                    <Button
                      size="small"
                      variant="secondary"
                      className="mt-1 h-auto max-w-full whitespace-normal"
                      onClick={() => setCitation(part.citation!)}
                    >
                      {part.citation.label} · {part.citation.locator}
                    </Button>
                  )}
                </div>
              ))}
            </section>
          )}
          {run.tools.length > 0 && (
            <section>
              <h3 className="font-semibold">Tool actions</h3>
              <ul className="mt-1 grid gap-1 text-sm">
                {run.tools.map((tool, index) => (
                  <li key={index}>
                    <strong>{toolNames[tool.tool] ?? tool.tool}</strong>
                    <p className="text-muted-foreground">{tool.summary}</p>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {run.evidence.length > 0 && (
            <section>
              <h3 className="font-semibold">Evidence</h3>
              <ul className="mt-1 grid gap-1 text-sm">
                {run.evidence.map((item) => (
                  <li key={`${item.kind}:${item.id}`} className="break-all">
                    {item.kind === "project" ? (
                      <Link
                        className="text-primary underline"
                        href={projectPath(workspace, item.id)}
                      >
                        Project data
                      </Link>
                    ) : item.kind === "planning" ? (
                      <Link
                        className="text-primary underline"
                        href={plannerPath(workspace, item.id)}
                      >
                        Open planning draft
                      </Link>
                    ) : item.kind === "meeting" ? (
                      <Link
                        className="text-primary underline"
                        href={`${workspacePath(workspace, "meetings")}?meeting=${item.id}`}
                      >
                        Open meeting
                      </Link>
                    ) : (
                      <>
                        <span className="capitalize">{item.kind}</span> · {item.id}
                      </>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {run.approval_id && (
            <section className="grid gap-1 rounded-lg border p-3 text-sm">
              <h3 className="font-semibold">Approval</h3>
              {run.proposal && <p>{proposalNames[run.proposal.kind]}</p>}
              {run.approval_status && (
                <p>
                  {approvalStatuses[run.approval_status as keyof typeof approvalStatuses] ??
                    run.approval_status}
                </p>
              )}
              <Link
                href={approvalPath(workspace, run.approval_id)}
                className="inline-flex w-fit items-center gap-1 text-primary underline"
              >
                Open approval request <ArrowUpRight className="size-3" aria-hidden="true" />
              </Link>
            </section>
          )}
          {run.execution && (
            <section className="rounded-lg border p-3 text-sm">
              <h3 className="font-semibold">Execution result</h3>
              <p className="mt-1 capitalize">
                {run.execution.status}
                {run.execution.revision ? ` · Revision ${run.execution.revision}` : ""}
              </p>
              {run.execution.result?.task_id && (
                <p className="break-all">Task created · {run.execution.result.task_id}</p>
              )}
              {typeof run.execution.result?.project_id === "string" && (
                <Link
                  className="text-primary underline"
                  href={projectPath(workspace, run.execution.result.project_id)}
                >
                  Open created project
                </Link>
              )}
            </section>
          )}
          {run.usage_bound > 0 && (
            <p className="text-xs text-muted-foreground">
              Reserved model budget · {run.usage_bound.toLocaleString()} tokens
            </p>
          )}
        </>
      )}
      <Dialog
        open={Boolean(citation)}
        onOpenChange={(open) => {
          if (!open) setCitation(undefined);
        }}
      >
        {citation && <SourcePreview key={citation.id} workspace={workspace} citation={citation} />}
      </Dialog>
    </DialogContent>
  );
}
