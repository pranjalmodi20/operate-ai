"use client";

import { ArrowLeft, ArrowRight, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useCallback, useState } from "react";

import { Feedback, Field } from "@/components/auth/fields";
import { selectClass } from "@/components/projects/project-form";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Table } from "@/components/ui/table";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import {
  approvalApi,
  type ApprovalDetail,
  type ApprovalStatus,
  type ApprovalSummary,
  approvalError,
  approvalStatuses,
  approvalTitle,
  executionError,
  executionStatuses,
  type Payload,
  type ResourceReference,
} from "@/lib/approvals";
import { priorities, projectPath } from "@/lib/projects";
import { taskLink, taskStatuses } from "@/lib/tasks";

type Operation = "approve" | "modify" | "reject" | "request-changes" | "cancel";
const labels: Record<Operation, string> = {
  approve: "Approve",
  modify: "Modify",
  reject: "Reject",
  "request-changes": "Request changes",
  cancel: "Cancel request",
};
const outcomes: Record<Operation, string> = {
  approve: "Approval recorded.",
  modify: "New revision saved and awaiting review.",
  reject: "Request rejected.",
  "request-changes": "Changes requested.",
  cancel: "Request cancelled.",
};
const timestamp = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });

function Time({ value }: { value: string }) {
  return <time dateTime={value}>{timestamp.format(new Date(value))}</time>;
}

function State({ row }: { row: ApprovalSummary }) {
  return (
    <Badge
      variant={
        row.status === "approved"
          ? "success"
          : row.status === "rejected"
            ? "destructive"
            : "secondary"
      }
    >
      {approvalStatuses[row.status]}
    </Badge>
  );
}

function formatField(key: string) {
  return key.replaceAll("_", " ");
}

function Changes({
  title,
  values,
  resources,
}: {
  title: string;
  values: Payload;
  resources: ResourceReference[];
}) {
  const recognized = new Map(resources.map((item) => [item.id, item.label]));
  return (
    <Card className="p-4">
      <h3 className="font-semibold">{title}</h3>
      {Object.keys(values).length ? (
        <dl className="mt-2 divide-y">
          {Object.entries(values).map(([key, value]) => (
            <div key={key} className="grid gap-1 py-2 text-sm">
              <dt className="text-xs font-medium text-muted-foreground capitalize">
                {formatField(key)}
              </dt>
              <dd className="wrap-anywhere">
                {value === null ? (
                  "—"
                ) : typeof value === "boolean" ? (
                  value ? (
                    "Yes"
                  ) : (
                    "No"
                  )
                ) : Array.isArray(value) && value.every((item) => typeof item === "string") ? (
                  value.map((item) => recognized.get(item) ?? item).join(", ") || "None"
                ) : typeof value === "object" ? (
                  <pre className="max-h-48 overflow-auto rounded-lg bg-secondary p-2 text-xs whitespace-pre-wrap">
                    {JSON.stringify(value, null, 2)}
                  </pre>
                ) : (
                  String(value)
                )}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="mt-2 text-sm text-muted-foreground">No additional fields.</p>
      )}
    </Card>
  );
}

function References({
  title,
  items,
  row,
}: {
  title: string;
  items: ResourceReference[];
  row: ApprovalDetail;
}) {
  const base = row.project_id ? projectPath(row.organization_id, row.project_id) : undefined;
  return (
    <section className="grid gap-2">
      <h3 className="font-semibold">{title}</h3>
      {items.length ? (
        <ul className="grid gap-2 rounded-xl border p-3 text-sm">
          {items.map((reference, index) => {
            const key = `${reference.kind}/${reference.id}/${index}`;
            const href =
              reference.kind === "task" && row.project_id
                ? taskLink(row.organization_id, row.project_id, reference.id)
                : reference.kind === "milestone" && base
                  ? base + "?tab=milestones"
                  : reference.kind === "project"
                    ? base
                    : undefined;
            return (
              <li key={key} className="flex flex-wrap items-center gap-2">
                {href ? (
                  <Link className="wrap-anywhere text-primary underline" href={href}>
                    {reference.label}
                  </Link>
                ) : (
                  <span className="wrap-anywhere">{reference.label}</span>
                )}
                <Badge>
                  {formatField(reference.kind)}
                  {reference.version ? ` · v${reference.version}` : ""}
                </Badge>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No references provided.</p>
      )}
    </section>
  );
}

const dates = new Set(["start_date", "due_date", "deadline"]);
const numbers = new Set(["estimated_minutes", "completion_percentage"]);

function ProposedField({ name, value }: { name: string; value: Payload[string] }) {
  const title = formatField(name);
  const label = title.charAt(0).toUpperCase() + title.slice(1);
  const field = `proposed:${name}`;
  const options =
    name === "priority"
      ? priorities
      : name === "status"
        ? taskStatuses
        : typeof value === "boolean"
          ? { true: "Yes", false: "No" }
          : undefined;
  if (options)
    return (
      <label className="grid gap-2 text-sm font-medium capitalize">
        {label}
        <select
          aria-label={label}
          name={field}
          className={selectClass}
          defaultValue={String(value)}
        >
          {Object.entries(options).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
    );
  if (value !== null && typeof value === "object")
    return (
      <label className="grid gap-2 text-sm font-medium">
        {title} (JSON)
        <textarea
          name={field}
          rows={4}
          required
          className="rounded-lg border bg-card p-2 font-mono text-sm"
          defaultValue={JSON.stringify(value, null, 2)}
        />
      </label>
    );
  if (name === "description")
    return (
      <label className="grid gap-2 text-sm font-medium capitalize">
        {title}
        <textarea
          name={field}
          rows={3}
          maxLength={5000}
          className="rounded-lg border bg-card p-2"
          defaultValue={String(value ?? "")}
        />
      </label>
    );
  return (
    <Field
      name={field}
      label={label}
      type={dates.has(name) ? "date" : numbers.has(name) ? "number" : "text"}
      defaultValue={String(value ?? "")}
      required={name === "title" || name === "deadline"}
    />
  );
}

function modifiedPayload(fields: FormData, current: Payload): Payload {
  return Object.fromEntries(
    Object.entries(current).map(([key, value]) => {
      const input = String(fields.get(`proposed:${key}`));
      if (value !== null && typeof value === "object") {
        const parsed: unknown = JSON.parse(input);
        if (
          parsed === null ||
          typeof parsed !== "object" ||
          Array.isArray(parsed) !== Array.isArray(value)
        )
          throw Error();
        return [key, parsed];
      }
      if (typeof value === "boolean") return [key, input === "true"];
      if (numbers.has(key)) return [key, input === "" ? null : Number(input)];
      return [key, dates.has(key) && !input ? null : input];
    }),
  ) as Payload;
}

function ReviewActions({
  row,
  onSaved,
  reload,
}: {
  row: ApprovalDetail;
  onSaved: (value: ApprovalDetail, message: string) => void;
  reload: () => void;
}) {
  const [operation, setOperation] = useState<Operation>();
  const [validation, setValidation] = useState("");
  const action = useAction(approvalError);
  const available: Operation[] = [];
  if (row.can_review) available.push("approve");
  if (row.can_modify) available.push("modify");
  if (row.can_review) available.push("reject", "request-changes");
  if (row.can_cancel) available.push("cancel");
  if (!available.length) return null;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!operation || action.busy) return;
    const form = new FormData(event.currentTarget);
    setValidation("");
    if (operation === "modify") {
      let proposal: Payload;
      try {
        proposal = modifiedPayload(form, row.revision.payload);
      } catch {
        setValidation("Check the JSON fields before saving the revision.");
        return;
      }
      const reasoning = String(form.get("reasoning")).trim();
      if (!reasoning) {
        setValidation("Enter reasoning for the revised proposal.");
        return;
      }
      void action.perform(async () => {
        onSaved(await approvalApi.revise(row, proposal, reasoning), outcomes.modify);
        setOperation(undefined);
      });
    } else {
      const reasonNeeded = operation === "reject" || operation === "request-changes";
      const reason = reasonNeeded ? String(form.get("reason")).trim() : undefined;
      if (reasonNeeded && !reason) {
        setValidation("Enter a reason for this decision.");
        return;
      }
      void action.perform(async () => {
        onSaved(await approvalApi.decide(row, operation, reason), outcomes[operation]);
        setOperation(undefined);
      });
    }
  }

  return (
    <section className="grid gap-3 rounded-xl border p-4" aria-label="Review actions">
      <div className="flex flex-wrap gap-2">
        {available.map((name) => (
          <Button
            key={name}
            size="small"
            variant={name === "approve" ? "primary" : name === "reject" ? "danger" : "secondary"}
            disabled={action.busy}
            aria-pressed={operation === name}
            onClick={() => {
              setValidation("");
              setOperation(name);
            }}
          >
            {labels[name]}
          </Button>
        ))}
      </div>
      {operation && (
        <form
          key={operation}
          className="grid gap-3 border-t pt-3"
          onSubmit={submit}
          aria-label={labels[operation]}
        >
          <h3 className="font-semibold">
            {labels[operation]} revision {row.current_revision}
          </h3>
          {operation === "approve" && (
            <p className="text-sm text-muted-foreground">
              The approved action will run after its resources and permissions are verified.
            </p>
          )}
          {operation === "cancel" && (
            <p className="text-sm text-muted-foreground">
              This request will be closed and cannot be executed.
            </p>
          )}
          {(operation === "reject" || operation === "request-changes") && (
            <label className="grid gap-1 text-sm font-medium">
              Reason
              <textarea
                className="rounded-lg border bg-card p-2"
                name="reason"
                rows={3}
                required
                maxLength={5000}
              />
            </label>
          )}
          {operation === "modify" && (
            <>
              <p className="text-sm text-muted-foreground">Save a new revision for review.</p>
              {Object.entries(row.revision.payload).map(([key, value]) => (
                <ProposedField key={key} name={key} value={value} />
              ))}
              <label className="grid gap-1 text-sm font-medium">
                Reasoning
                <textarea
                  className="rounded-lg border bg-card p-2"
                  name="reasoning"
                  rows={3}
                  maxLength={5000}
                  required
                  defaultValue={row.revision.reasoning}
                />
              </label>
            </>
          )}
          {(action.error || validation) && <Feedback error message={validation || action.error} />}
          <div className="flex flex-wrap gap-2">
            <Button
              variant={operation === "reject" ? "danger" : "primary"}
              type="submit"
              disabled={action.busy}
            >
              {action.busy
                ? "Saving…"
                : operation === "modify"
                  ? "Save revision"
                  : `Confirm ${labels[operation].toLowerCase()}`}
            </Button>
            <Button onClick={() => setOperation(undefined)} disabled={action.busy}>
              Back
            </Button>
            {action.error && (
              <Button onClick={reload} disabled={action.busy}>
                Reload request
              </Button>
            )}
          </div>
        </form>
      )}
    </section>
  );
}

function ApprovalPanel({
  organization,
  id,
  close,
  refresh,
}: {
  organization: string;
  id: string;
  close: () => void;
  refresh: () => void;
}) {
  const load = useCallback(() => approvalApi.detail(organization, id), [organization, id]);
  const resource = useLoad(load);
  const [message, setMessage] = useState("");
  const row = resource.data;
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <DialogContent drawer className="right-0 left-auto w-full max-w-3xl p-5 sm:p-7">
        <DialogTitle className="pr-9 text-2xl font-semibold">
          {row ? approvalTitle(row.action_type) : "Approval details"}
        </DialogTitle>
        <DialogDescription className="mt-1 mb-4 text-sm text-muted-foreground">
          {row?.project_name ?? "Review the proposal and its execution result."}
        </DialogDescription>
        {resource.error ? (
          <div className="grid justify-items-start gap-3">
            <Feedback error message={resource.error} />
            <Button onClick={resource.reload}>Retry request</Button>
          </div>
        ) : !row ? (
          <div role="status" aria-label="Loading approval">
            <Skeleton className="h-40" />
          </div>
        ) : (
          <div className="grid gap-5">
            <div className="flex flex-wrap items-center gap-2">
              <State row={row} />
              <Badge>Revision {row.current_revision}</Badge>
              <Badge>{row.agent_name}</Badge>
            </div>
            <p className="text-sm text-muted-foreground">
              Expires <Time value={row.expires_at} /> · Resource version{" "}
              {row.revision.resource_version}
            </p>
            {message && <Feedback message={message} />}
            <div className="grid gap-3 rounded-xl border bg-secondary/30 p-4">
              <div>
                <h3 className="font-semibold">Reasoning</h3>
                <p className="mt-1 text-sm wrap-anywhere whitespace-pre-wrap">
                  {row.revision.reasoning}
                </p>
              </div>
              <div>
                <h3 className="font-semibold">Potential consequences</h3>
                <p className="mt-1 text-sm">{row.consequence}</p>
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Changes
                title="Original state"
                values={row.revision.original_state}
                resources={row.revision.affected_resources}
              />
              <Changes
                title="Proposed state"
                values={
                  row.action_type.endsWith("_delete") ? { deleted: true } : row.revision.payload
                }
                resources={row.revision.affected_resources}
              />
            </div>
            <References
              title="Affected resources"
              items={row.revision.affected_resources}
              row={row}
            />
            <References title="Supporting evidence" items={row.revision.evidence} row={row} />
            <ReviewActions
              key={row.revision.digest + row.status}
              row={row}
              reload={resource.reload}
              onSaved={(value, text) => {
                resource.setData(value);
                setMessage(text);
                refresh();
              }}
            />
            <section className="grid gap-2 border-t pt-4" aria-label="Execution">
              <h3 className="font-semibold">Execution</h3>
              <Badge
                variant={
                  row.execution.status === "executed"
                    ? "success"
                    : row.execution.status === "failed"
                      ? "destructive"
                      : "secondary"
                }
              >
                {executionStatuses[row.execution.status]}
              </Badge>
              {row.execution.error_code && (
                <Feedback error message={executionError(row.execution.error_code)} />
              )}
              {row.execution.finished_at && (
                <p className="text-sm text-muted-foreground">
                  Finished <Time value={row.execution.finished_at} />
                </p>
              )}
              {typeof row.execution.result?.project_id === "string" && (
                <Link
                  className="w-fit text-sm font-medium text-primary underline"
                  href={projectPath(row.organization_id, row.execution.result.project_id)}
                >
                  Open project
                </Link>
              )}
              {row.execution.result && (
                <Changes title="Execution result" values={row.execution.result} resources={[]} />
              )}
            </section>
            <section className="grid gap-2 border-t pt-4" aria-label="Decision history">
              <h3 className="font-semibold">Decision history</h3>
              {row.decisions.length ? (
                <ol className="grid gap-2 text-sm">
                  {row.decisions.map((decision) => (
                    <li key={decision.revision} className="wrap-anywhere">
                      <strong>{decision.reviewer_name}</strong> · {approvalStatuses[decision.kind]}{" "}
                      revision {decision.revision} · <Time value={decision.created_at} />
                      {decision.reason && (
                        <p className="text-muted-foreground">{decision.reason}</p>
                      )}
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="text-sm text-muted-foreground">No decisions recorded.</p>
              )}
            </section>
            <details className="border-t pt-4">
              <summary className="cursor-pointer font-semibold">Audit history</summary>
              <ol className="mt-2 grid gap-2 text-sm">
                {row.audit.map((event) => (
                  <li key={event.id}>
                    {event.event.replaceAll(".", " ").replaceAll("_", " ")} · Revision{" "}
                    {event.revision} · <Time value={event.created_at} />
                  </li>
                ))}
              </ol>
            </details>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function Queue({
  selected,
  select,
  organization,
  status,
  page,
  setPage,
}: {
  organization: string;
  selected?: string;
  select: (value?: string) => void;
  status: ApprovalStatus | "";
  page: number;
  setPage: (page: number) => void;
}) {
  const load = useCallback(
    () => approvalApi.list(organization, status, page),
    [organization, status, page],
  );
  const resource = useLoad(load);
  return (
    <div className="grid gap-4">
      {resource.error ? (
        <Card className="grid justify-items-start gap-3 p-5">
          <Feedback error message={resource.error} />
          <Button onClick={resource.reload}>Retry approvals</Button>
        </Card>
      ) : !resource.data ? (
        <div role="status" aria-label="Loading approvals">
          <Skeleton className="h-40" />
        </div>
      ) : resource.data.items.length ? (
        <Card>
          <Table aria-label="Approval requests">
            <thead>
              <tr>
                <th scope="col">Request</th>
                <th scope="col">Status</th>
                <th scope="col">Execution</th>
                <th scope="col" className="hidden sm:table-cell">
                  Expires
                </th>
              </tr>
            </thead>
            <tbody>
              {resource.data.items.map((row) => (
                <tr key={row.id}>
                  <td>
                    <button
                      type="button"
                      className="text-left font-semibold wrap-anywhere hover:text-primary"
                      onClick={() => select(row.id)}
                    >
                      {approvalTitle(row.action_type)}
                    </button>
                    <p className="mt-1 text-xs wrap-anywhere text-muted-foreground">
                      {row.project_name} · {row.agent_name}
                    </p>
                  </td>
                  <td>
                    <State row={row} />
                  </td>
                  <td>
                    <Badge>{executionStatuses[row.execution_status]}</Badge>
                  </td>
                  <td className="hidden whitespace-nowrap sm:table-cell">
                    <Time value={row.expires_at} />
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      ) : (
        <Card>
          <EmptyState
            icon={<ShieldCheck />}
            title="No approval requests"
            description={
              status
                ? "Try a different status filter."
                : "Proposals for projects you can access will appear here."
            }
          />
        </Card>
      )}
      {resource.data && (page > 1 || resource.data.has_more) && (
        <nav className="flex gap-2" aria-label="Approval pages">
          <Button size="small" disabled={page === 1} onClick={() => setPage(page - 1)}>
            <ArrowLeft aria-hidden="true" />
            Previous
          </Button>
          <Button size="small" disabled={!resource.data.has_more} onClick={() => setPage(page + 1)}>
            Next
            <ArrowRight aria-hidden="true" />
          </Button>
        </nav>
      )}
      {selected && (
        <ApprovalPanel
          organization={organization}
          id={selected}
          close={() => select(undefined)}
          refresh={resource.refresh}
        />
      )}
    </div>
  );
}

export function ApprovalCenter({ initial }: { initial?: string }) {
  const [selected, select] = useState(initial);
  const { workspace } = useWorkspace();
  const [status, setStatus] = useState<ApprovalStatus | "">("");
  const [page, setPage] = useState(1);
  return (
    <div className="grid min-w-0 gap-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Approval Center</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Review proposed changes and track their execution.
          </p>
        </div>
        <label className="grid gap-1 text-xs font-semibold">
          Filter by status
          <select
            className={selectClass}
            value={status}
            onChange={(event) => {
              setStatus(event.target.value as ApprovalStatus | "");
              setPage(1);
            }}
          >
            <option value="">All statuses</option>
            {Object.entries(approvalStatuses).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <Queue
        key={`${status}/${page}`}
        organization={workspace.id}
        selected={selected}
        select={select}
        status={status}
        page={page}
        setPage={setPage}
      />
    </div>
  );
}
