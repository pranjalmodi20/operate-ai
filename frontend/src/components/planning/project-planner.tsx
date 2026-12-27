"use client";

import { ArrowLeft, ArrowRight, Sparkles } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useCallback, useState } from "react";

import { Feedback, Field } from "@/components/auth/fields";
import { cleanPlan, DependencyPreview, Notes, PlanEditor } from "@/components/planning/plan-editor";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import {
  approvalApi,
  approvalPath,
  approvalStatuses,
  executionError,
  executionStatuses,
} from "@/lib/approvals";
import {
  type Brief,
  type Plan,
  type Run,
  plannerPath,
  planningApi,
  planningError,
  planningFailure,
} from "@/lib/planning";
import { formatProjectDate, projectPath } from "@/lib/projects";
import { workspacePath } from "@/lib/workspace-navigation";

const steps = ["Brief", "Requirements", "Generate", "Plan", "Dependencies", "Approval", "Result"];
const blank: Brief = {
  brief: "",
  start_date: null,
  deadline: null,
  team_size: null,
  member_ids: [],
  business_requirements: "",
  constraints: "",
  priorities: "",
  clarifications: "",
};

function RosterPage({
  workspace,
  query,
  chosen,
  pick,
  limit,
  cursor,
}: {
  workspace: string;
  query: string;
  chosen: string[];
  pick: (id: string) => void;
  limit: number;
  cursor?: string;
}) {
  const load = useCallback(
    () => planningApi.team(workspace, query, cursor),
    [workspace, query, cursor],
  );
  const rows = useLoad(load);
  const [more, setMore] = useState(false);
  if (rows.error)
    return (
      <div>
        <Feedback error message={rows.error} />
        <Button onClick={rows.reload}>Retry team</Button>
      </div>
    );
  if (!rows.data)
    return (
      <p className="text-sm text-muted-foreground" role="status">
        Loading team profiles…
      </p>
    );
  if (!rows.data.items.length && !rows.data.next_cursor)
    return <p className="text-sm text-muted-foreground">No members match this search.</p>;
  return (
    <>
      {rows.data.items.map((member) => (
        <label key={member.membership_id} className="flex gap-2 rounded-lg border p-3 text-sm">
          <input
            type="checkbox"
            className="mt-1 accent-primary"
            checked={chosen.includes(member.membership_id)}
            disabled={chosen.length >= limit && !chosen.includes(member.membership_id)}
            onChange={() => pick(member.membership_id)}
          />
          <span className="min-w-0">
            <strong>{member.name}</strong>
            <span className="block wrap-anywhere text-muted-foreground">
              {member.weekly_hours === null
                ? "Availability unspecified"
                : `${member.weekly_hours} h/week`}{" "}
              · {member.skills.join(", ") || "Skills unspecified"}
            </span>
          </span>
        </label>
      ))}
      {rows.data.next_cursor &&
        (more ? (
          <RosterPage
            workspace={workspace}
            query={query}
            chosen={chosen}
            pick={pick}
            cursor={rows.data.next_cursor}
            limit={limit}
          />
        ) : (
          <Button className="w-fit" onClick={() => setMore(true)}>
            Show more members
          </Button>
        ))}
    </>
  );
}

function TeamPicker({
  workspace,
  data,
  change,
}: {
  workspace: string;
  data: Brief;
  change: (data: Brief) => void;
}) {
  const [search, setSearch] = useState("");
  function pick(id: string) {
    change({
      ...data,
      member_ids: data.member_ids.includes(id)
        ? data.member_ids.filter((value) => value !== id)
        : [...data.member_ids, id],
    });
  }
  return (
    <fieldset className="grid gap-2 rounded-xl border p-4">
      <legend className="px-1 text-sm font-semibold">Team profiles</legend>
      <p className="text-sm text-muted-foreground">
        Select workspace members to use their skills and weekly availability. Tasks may remain
        unassigned.
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <Field
          label="Search team"
          type="search"
          maxLength={120}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        <Badge>
          {data.member_ids.length}
          {data.team_size ? ` / ${data.team_size}` : ""} selected
        </Badge>
        {data.member_ids.length > 0 && (
          <Button size="small" onClick={() => change({ ...data, member_ids: [] })}>
            Clear selection
          </Button>
        )}
      </div>
      <div className="grid max-h-72 gap-2 overflow-y-auto p-1">
        <RosterPage
          key={search}
          workspace={workspace}
          query={search.trim()}
          chosen={data.member_ids}
          pick={pick}
          limit={data.team_size ?? 20}
        />
      </div>
    </fieldset>
  );
}

function Usage({ run }: { run: Run }) {
  if (!run.provider && !run.usage.attempts) return null;
  return (
    <p className="text-xs text-muted-foreground">
      {[run.provider, run.model, run.prompt_version].filter(Boolean).join(" · ")}
      {" · "}
      {run.usage.attempts} {run.usage.attempts === 1 ? "attempt" : "attempts"}
      {run.usage.input_tokens !== null &&
        ` · ${run.usage.input_tokens} input / ${run.usage.output_tokens} output tokens`}
      {run.usage.estimated_usd !== null &&
        ` · estimated ${run.usage.complete ? "" : "known usage "}$${Number(run.usage.estimated_usd).toPrecision(3)} USD`}
    </p>
  );
}

function Review({
  workspace,
  id,
  result,
  onResult,
}: {
  workspace: string;
  id: string;
  result: boolean;
  onResult: () => void;
}) {
  const load = useCallback(() => approvalApi.detail(workspace, id), [workspace, id]);
  const status = useLoad(load);
  const approval = status.data;
  const [copyStatus, setCopyStatus] = useState("");
  const projectId = approval?.execution.result?.project_id;
  const terminal =
    approval &&
    (["executed", "failed"].includes(approval.execution.status) ||
      ["rejected", "expired", "cancelled"].includes(approval.status));
  return (
    <Card className="grid justify-items-start gap-3 p-5">
      <h2 className="font-semibold">{result ? "Execution result" : "Human approval"}</h2>
      {status.error ? (
        <Feedback error message={status.error} />
      ) : !approval ? (
        <Skeleton aria-label="Loading approval status" className="h-10 w-full" />
      ) : (
        <>
          <div className="flex flex-wrap gap-2">
            <Badge>{approvalStatuses[approval.status]}</Badge>
            <Badge>{executionStatuses[approval.execution.status]}</Badge>
          </div>
          {!terminal && (
            <p className="text-sm text-muted-foreground">
              An independent workspace Owner or Manager can review this draft in Approval Center.
            </p>
          )}
          {approval.execution.error_code && (
            <Feedback error message={executionError(approval.execution.error_code)} />
          )}
          {typeof projectId === "string" && result && (
            <>
              <p className="text-sm text-muted-foreground">
                The approved project and its work items were saved.
              </p>
              <Link
                className={buttonVariants({ variant: "primary" })}
                href={projectPath(workspace, projectId)}
              >
                Open project
              </Link>
            </>
          )}
          {!result && terminal && (
            <Button variant="primary" onClick={onResult}>
              View execution result
            </Button>
          )}
        </>
      )}
      <div className="flex flex-wrap gap-2">
        <Link
          className={buttonVariants({ variant: "secondary" })}
          href={approvalPath(workspace, id)}
        >
          Open approval request
        </Link>
        {approval && !terminal && (
          <Button
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(
                  new URL(approvalPath(workspace, id), window.location.origin).href,
                );
                setCopyStatus("Review link copied.");
              } catch {
                setCopyStatus("Open the approval request and copy its address.");
              }
            }}
          >
            Copy review link
          </Button>
        )}
        <Button onClick={status.refresh}>Refresh status</Button>
      </div>
      {copyStatus && (
        <p role="status" className="text-sm text-muted-foreground">
          {copyStatus}
        </p>
      )}
    </Card>
  );
}

function RecentDrafts({ workspace }: { workspace: string }) {
  const load = useCallback(() => planningApi.recent(workspace), [workspace]);
  const resource = useLoad(load);
  if (!resource.data?.length) return null;
  return (
    <Card className="grid gap-3 p-5">
      <h2 className="font-semibold">Recent planning runs</h2>
      <ul className="grid gap-2">
        {resource.data.map((run) => (
          <li
            key={run.id}
            className="flex flex-wrap items-center justify-between gap-2 border-b py-2 text-sm last:border-b-0"
          >
            <Link
              href={plannerPath(workspace, run.id)}
              className="font-medium wrap-anywhere text-primary underline"
            >
              {run.project_name ?? "Planning run"} · {formatProjectDate(run.created_at)}
            </Link>
            <Badge>
              {run.approval_id
                ? "Submitted for review"
                : run.status === "clarification"
                  ? "Clarification needed"
                  : run.status}
            </Badge>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Wizard({ workspace, initial }: { workspace: string; initial?: Run }) {
  const { workspace: currentWorkspace } = useWorkspace();
  const [data, setData] = useState<Brief>(initial?.input ?? blank);
  const [run, setRun] = useState<Run | undefined>(initial);
  const [plan, setPlan] = useState<Plan | null>(initial?.plan ?? null);
  const [step, setStep] = useState(
    initial?.approval_id ? 5 : initial?.status === "draft" ? 3 : initial ? 2 : 0,
  );
  const [validation, setValidation] = useState("");
  const action = useAction(planningError);
  const linked = Boolean(run?.approval_id);

  function jump(next: number) {
    setValidation("");
    setStep(next);
  }

  function generate() {
    if (action.busy) return;
    if (data.team_size !== null && data.member_ids.length > data.team_size) {
      jump(1);
      setValidation("Select no more members than the team size.");
      return;
    }
    setRun(undefined);
    jump(2);
    void action.perform(async () => {
      const response = await planningApi.generate(workspace, data);
      setRun(response);
      setPlan(response.plan);
      window.history.replaceState(null, "", plannerPath(workspace, response.id));
      if (response.status === "draft") setStep(3);
    });
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!run || !plan) return;
    void action.perform(async () => {
      const current = await planningApi.save(workspace, run, cleanPlan(plan));
      setRun(current);
      setPlan(current.plan);
      jump(4);
    });
  }

  function submit() {
    if (!run) return;
    void action.perform(async () => {
      const result = await planningApi.submit(workspace, run);
      setRun({ ...run, approval_id: result.approval_id });
      jump(5);
    });
  }

  return (
    <div className="grid min-w-0 gap-5">
      <div>
        <Link
          href={projectPath(workspace)}
          className="inline-flex items-center gap-2 text-sm font-medium text-primary"
        >
          <ArrowLeft className="size-4" aria-hidden="true" /> Projects
        </Link>
        <h1 className="mt-2 flex items-center gap-2 text-3xl font-semibold tracking-tight">
          <Sparkles className="size-5 text-primary" aria-hidden="true" /> AI Project Planner
        </h1>
      </div>
      <ol aria-label="Planning steps" className="flex flex-wrap gap-2">
        {steps.map((label, index) => (
          <li
            key={label}
            aria-current={step === index ? "step" : undefined}
            className={`rounded-full border px-3 py-1 text-xs font-medium ${step === index ? "border-primary bg-accent text-primary" : "bg-card text-muted-foreground"}`}
          >
            {label}
          </li>
        ))}
      </ol>

      {step === 0 && (
        <Card className="grid gap-3 p-5">
          <h2 className="font-semibold">Project brief</h2>
          <Notes
            label="What should this project deliver?"
            rows={5}
            maxLength={4000}
            value={data.brief}
            onChange={(event) => setData({ ...data, brief: event.target.value })}
          />
          <div className="grid gap-3 sm:grid-cols-3">
            <Field
              label="Project start date"
              type="date"
              value={data.start_date ?? ""}
              onChange={(event) => setData({ ...data, start_date: event.target.value || null })}
            />
            <Field
              label="Project deadline"
              type="date"
              value={data.deadline ?? ""}
              onChange={(event) => setData({ ...data, deadline: event.target.value || null })}
            />
            <Field
              label="Team size"
              type="number"
              min={1}
              max={20}
              value={data.team_size ?? ""}
              onChange={(event) =>
                setData({
                  ...data,
                  team_size: event.target.value ? Number(event.target.value) : null,
                })
              }
            />
          </div>
          <Button className="w-fit" variant="primary" onClick={() => jump(1)}>
            Continue <ArrowRight aria-hidden="true" />
          </Button>
        </Card>
      )}

      {step === 0 && <RecentDrafts workspace={workspace} />}

      {step === 1 && (
        <Card className="grid gap-3 p-5">
          <h2 className="font-semibold">Additional requirements</h2>
          <Notes
            label="Business requirements"
            value={data.business_requirements}
            maxLength={4000}
            onChange={(event) => setData({ ...data, business_requirements: event.target.value })}
          />
          <Notes
            label="Constraints"
            value={data.constraints}
            maxLength={4000}
            onChange={(event) => setData({ ...data, constraints: event.target.value })}
          />
          <Notes
            label="Priorities"
            value={data.priorities}
            maxLength={4000}
            onChange={(event) => setData({ ...data, priorities: event.target.value })}
          />
          <TeamPicker workspace={workspace} data={data} change={setData} />
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => jump(0)}>Back to brief</Button>
            <Button variant="primary" onClick={generate}>
              Generate draft
            </Button>
          </div>
        </Card>
      )}

      {step === 2 && (
        <Card className="grid gap-3 p-5">
          <h2 className="font-semibold">
            {run?.status === "clarification" ? "Clarification needed" : "Generate draft"}
          </h2>
          {action.busy && (
            <div role="status" className="grid gap-2 text-sm text-muted-foreground">
              Generating and validating the plan…
              <Skeleton className="h-14" />
            </div>
          )}
          {run?.status === "running" && !action.busy && (
            <div className="grid justify-items-start gap-2">
              <p className="text-sm text-muted-foreground" role="status">
                Generation is running.
              </p>
              <Button
                onClick={() =>
                  void action.perform(async () => {
                    const latest = await planningApi.run(workspace, run.id);
                    setRun(latest);
                    setPlan(latest.plan);
                    if (latest.status === "draft") setStep(3);
                  })
                }
              >
                Refresh generation status
              </Button>
            </div>
          )}
          {run?.status === "clarification" && (
            <>
              <ul className="list-disc pl-5 text-sm">
                {run.questions.map((question) => (
                  <li key={question}>{question}</li>
                ))}
              </ul>
              <Notes
                label="Clarification answers"
                value={data.clarifications}
                maxLength={4000}
                onChange={(event) => setData({ ...data, clarifications: event.target.value })}
              />
            </>
          )}
          {run?.status === "failed" && <Feedback error message={planningFailure(run.error_code)} />}
          {run && <Usage run={run} />}
          {!action.busy && (
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => jump(0)}>Edit brief</Button>
              <Button onClick={() => jump(1)}>Edit requirements</Button>
              <Button variant="primary" onClick={generate}>
                Try generation again
              </Button>
            </div>
          )}
        </Card>
      )}

      {step === 3 && plan && run && (
        <form className="grid gap-5" onSubmit={save}>
          <Usage run={run} />
          <PlanEditor plan={plan} team={run.team} change={setPlan} />
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => jump(1)} disabled={action.busy}>
              Edit requirements
            </Button>
            <Button type="submit" variant="primary" disabled={action.busy}>
              Save and preview dependencies
            </Button>
          </div>
        </form>
      )}

      {step === 4 && plan && run && (
        <>
          <DependencyPreview plan={plan} />
          <Card className="flex flex-wrap items-center justify-between gap-3 p-4">
            <p className="text-sm text-muted-foreground">
              A different workspace Owner or Manager must approve this draft before a project is
              created.
            </p>
            <div className="flex flex-wrap gap-2">
              {currentWorkspace.role === "owner" && (
                <Link
                  className={buttonVariants({ variant: "secondary" })}
                  href={`${workspacePath(workspace, "team")}?invite=reviewer`}
                >
                  Invite a reviewer
                </Link>
              )}
              <Button onClick={() => jump(3)} disabled={action.busy}>
                Edit draft
              </Button>
              <Button variant="primary" onClick={submit} disabled={action.busy || linked}>
                {action.busy ? "Submitting…" : "Submit for approval"}
              </Button>
            </div>
          </Card>
        </>
      )}

      {step >= 5 && run?.approval_id && (
        <Review
          workspace={workspace}
          id={run.approval_id}
          result={step === 6}
          onResult={() => jump(6)}
        />
      )}
      {(action.error || validation) && <Feedback error message={validation || action.error} />}
    </div>
  );
}

function Resume({ workspace, runId }: { workspace: string; runId: string }) {
  const load = useCallback(() => planningApi.run(workspace, runId), [workspace, runId]);
  const resource = useLoad(load);
  if (resource.error)
    return (
      <Card className="grid justify-items-start gap-3 p-5">
        <Feedback error message={resource.error} />
        <Link className={buttonVariants()} href={plannerPath(workspace)}>
          Start a new draft
        </Link>
      </Card>
    );
  if (!resource.data)
    return (
      <div role="status" aria-label="Loading draft">
        <Skeleton className="h-44" />
      </div>
    );
  return <Wizard workspace={workspace} initial={resource.data} />;
}

export function ProjectPlanner({ runId }: { runId?: string }) {
  const { workspace } = useWorkspace();
  return runId ? (
    <Resume workspace={workspace.id} runId={runId} />
  ) : (
    <Wizard workspace={workspace.id} />
  );
}
