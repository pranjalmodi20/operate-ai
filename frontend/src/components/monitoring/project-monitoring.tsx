"use client";

import Link from "next/link";
import { useCallback, useState } from "react";

import { Feedback, Field } from "@/components/auth/fields";
import {
  Evidence,
  label,
  LoadState,
  NoItems,
  Pages,
  SeverityBadge,
  stamp,
} from "@/components/monitoring/shared";
import { selectClass } from "@/components/projects/project-form";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { approvalPath } from "@/lib/approvals";
import { monitoring, type Audience, type PreferenceView, type Severity } from "@/lib/monitoring";
import { formatProjectDate } from "@/lib/projects";
import { workspacePath } from "@/lib/workspace-navigation";

type ProjectProps = { workspace: string; project: string };

function PreferencesDialog({
  workspace,
  project,
  value,
  onSave,
}: ProjectProps & {
  value: PreferenceView;
  onSave: (value: PreferenceView) => void;
}) {
  const [open, setOpen] = useState(false);
  const action = useAction();
  const preferences = value.preferences;
  const options = [
    ["enabled", "Enable project monitoring"],
    ["events", "Analyze project changes"],
    ["daily", "Generate a daily brief"],
    ["weekly", "Generate a weekly report"],
    ["ai_summaries", "Use the configured AI provider to prioritize report findings"],
    ["auto_propose", "Submit blocked-task follow-ups for independent approval"],
  ] as const;
  const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>Monitoring settings</Button>
      </DialogTrigger>
      <DialogContent className="grid gap-3 p-5 sm:p-7">
        <DialogTitle className="text-lg font-semibold">Project monitoring settings</DialogTitle>
        <DialogDescription className="text-sm text-muted-foreground">
          Reports follow the workspace time zone ({value.timezone}). Follow-up tasks require an
          independent reviewer.
        </DialogDescription>
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            void action.perform(async () => {
              const saved = await monitoring.save(workspace, project, {
                enabled: form.has("enabled"),
                events: form.has("events"),
                daily: form.has("daily"),
                weekly: form.has("weekly"),
                ai_summaries: form.has("ai_summaries"),
                auto_propose: form.has("auto_propose"),
                hour: Number(form.get("hour")),
                weekday: Number(form.get("weekday")),
                audience: form.get("audience") as Audience,
                minimum_severity: form.get("minimum_severity") as Severity,
                cooldown_hours: Number(form.get("cooldown_hours")),
              });
              onSave(saved);
              setOpen(false);
            });
          }}
        >
          <fieldset className="grid gap-2 text-sm">
            <legend className="mb-2 font-semibold">Analysis and reports</legend>
            {options.map(([name, title]) => (
              <label key={name} className="flex items-start gap-2">
                <input
                  type="checkbox"
                  className="mt-0.5 size-4 accent-primary"
                  name={name}
                  defaultChecked={preferences[name]}
                />
                {title}
              </label>
            ))}
          </fieldset>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field
              name="hour"
              label="Report hour (0–23)"
              type="number"
              min={0}
              max={23}
              required
              defaultValue={preferences.hour}
            />
            <label className="grid gap-1 text-sm font-medium">
              Weekly report day
              <select className={selectClass} name="weekday" defaultValue={preferences.weekday}>
                {days.map((day, index) => (
                  <option key={day} value={index}>
                    {day}
                  </option>
                ))}
              </select>
            </label>
            <label className="grid gap-1 text-sm font-medium">
              In-app notifications
              <select className={selectClass} name="audience" defaultValue={preferences.audience}>
                <option value="none">Off</option>
                <option value="project_managers">Project managers</option>
                <option value="project_members">Project members</option>
              </select>
            </label>
            <label className="grid gap-1 text-sm font-medium">
              Minimum alert severity
              <select
                className={selectClass}
                name="minimum_severity"
                defaultValue={preferences.minimum_severity}
              >
                <option value="info">Updates and risks</option>
                <option value="warning">Warnings and high risks</option>
                <option value="high">High risks</option>
              </select>
            </label>
            <Field
              name="cooldown_hours"
              label="Alert cooldown (hours)"
              type="number"
              min={1}
              max={168}
              required
              defaultValue={preferences.cooldown_hours}
            />
          </div>
          {action.error && <Feedback error message={action.error} />}
          <Button
            type="submit"
            variant="primary"
            className="justify-self-start"
            disabled={action.busy}
          >
            {action.busy ? "Saving…" : "Save preferences"}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function RiskFeed({ workspace, project, insight }: ProjectProps & { insight?: string }) {
  const [page, setPage] = useState(1);
  const [severity, setSeverity] = useState<Severity | "">("");
  const [linked, setLinked] = useState(insight);
  const request = useLoad(
    useCallback(
      () => monitoring.feed(workspace, project, page, severity, linked),
      [workspace, project, page, severity, linked],
    ),
  );
  return (
    <section
      id="monitoring-feed"
      className="grid scroll-mt-20 gap-3"
      aria-labelledby="monitoring-feed-title"
    >
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h3 id="monitoring-feed-title" className="text-lg font-semibold">
          Risk alerts and updates
        </h3>
        {linked ? (
          <Button
            onClick={() => {
              setLinked(undefined);
              request.reload();
            }}
          >
            View all alerts
          </Button>
        ) : (
          <label className="grid gap-1 text-sm">
            Severity
            <select
              className={selectClass}
              value={severity}
              onChange={(event) => {
                setPage(1);
                setSeverity(event.target.value as Severity | "");
                request.reload();
              }}
            >
              <option value="">All severities</option>
              <option value="high">High</option>
              <option value="warning">Warning</option>
              <option value="info">Update</option>
            </select>
          </label>
        )}
      </div>
      <Button className="w-fit" size="small" onClick={request.refresh}>
        Refresh alerts
      </Button>
      <LoadState request={request} title="risk alerts" />
      {request.data?.items.length === 0 && (
        <NoItems
          title="No alerts to show"
          description="Alerts appear after the monitor finds a qualifying project risk or change."
        />
      )}
      {request.data?.items.map((item) => (
        <Card key={item.id} className="grid gap-3 p-4">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h4 className="font-semibold">{item.title}</h4>
              <p className="text-xs text-muted-foreground">
                <time dateTime={item.created_at}>{stamp(item.created_at)}</time>
                {item.resolved_at && (
                  <span> · {item.severity === "info" ? "Past update" : "Resolved"}</span>
                )}
              </p>
            </div>
            <SeverityBadge severity={item.severity} />
          </div>
          <p className="text-sm text-muted-foreground">{item.explanation}</p>
          <Evidence item={item} workspace={workspace} project={project} />
          {item.approval_id && (
            <Link
              className="w-fit text-sm font-medium text-primary hover:underline"
              href={approvalPath(workspace, item.approval_id)}
            >
              View approval request
            </Link>
          )}
        </Card>
      ))}
      <Pages
        page={page}
        more={!!request.data?.has_more}
        setPage={(value) => {
          setPage(value);
          request.reload();
        }}
      />
    </section>
  );
}

function HealthHistory({ workspace, project }: ProjectProps) {
  const [page, setPage] = useState(1);
  const request = useLoad(
    useCallback(() => monitoring.history(workspace, project, page), [workspace, project, page]),
  );
  return (
    <section className="grid gap-3" aria-labelledby="monitoring-history-title">
      <h3 id="monitoring-history-title" className="text-lg font-semibold">
        Project health history
      </h3>
      <LoadState request={request} title="health history" />
      {request.data?.items.length === 0 && (
        <NoItems
          title="No monitoring snapshots"
          description="Turn on monitoring to collect verified health and progress snapshots."
        />
      )}
      {!!request.data?.items.length && (
        <Card className="overflow-auto">
          <table className="w-full min-w-[32rem] text-left text-sm">
            <thead className="border-b bg-muted/40">
              <tr>
                {["Captured", "Health", "Progress", "Blocked", "Forecast finish"].map((value) => (
                  <th key={value} scope="col" className="px-4 py-3">
                    {value}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {request.data.items.map(({ id, captured_at, metrics }) => (
                <tr key={id} className="border-b last:border-0">
                  <td className="px-4 py-3">
                    <time dateTime={captured_at}>{stamp(captured_at)}</time>
                  </td>
                  <td className="px-4 py-3 capitalize">{label(metrics.health)}</td>
                  <td className="px-4 py-3">{metrics.progress}%</td>
                  <td className="px-4 py-3">{metrics.blocked_tasks.length}</td>
                  <td className="px-4 py-3">
                    {metrics.estimated_completion_date
                      ? formatProjectDate(metrics.estimated_completion_date)
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      <Pages
        page={page}
        more={!!request.data?.has_more}
        setPage={(value) => {
          setPage(value);
          request.reload();
        }}
      />
    </section>
  );
}

function Operations({ workspace, project }: ProjectProps) {
  const [page, setPage] = useState(1);
  const request = useLoad(
    useCallback(() => monitoring.operations(workspace, project, page), [workspace, project, page]),
  );
  return (
    <section className="grid gap-3" aria-labelledby="monitoring-operations-title">
      <h3 id="monitoring-operations-title" className="text-lg font-semibold">
        Monitoring jobs and AI costs
      </h3>
      <LoadState request={request} title="monitoring jobs and costs" />
      {request.data && (
        <Card className="grid gap-4 p-4 text-sm">
          <p className="text-muted-foreground">
            {["queued", "running", "done", "failed"]
              .map((status) => `${request.data?.job_counts[status] ?? 0} ${status}`)
              .join(" · ")}
          </p>
          <div className="grid gap-2">
            <h4 className="font-semibold">Job errors</h4>
            {request.data.errors.items.length === 0 && (
              <p className="text-muted-foreground">No job errors on this page.</p>
            )}
            {request.data.errors.items.map((row) => (
              <p key={row.id} className="wrap-anywhere">
                <span className="capitalize">
                  {row.kind} · {row.status}
                </span>{" "}
                · {label(row.error)} · {row.attempts} attempts · {stamp(row.updated_at)}
              </p>
            ))}
          </div>
          <div className="grid gap-2">
            <h4 className="font-semibold">Provider usage</h4>
            {request.data.usage.items.length === 0 && (
              <p className="text-muted-foreground">No provider attempts on this page.</p>
            )}
            {request.data.usage.items.map((row) => (
              <p key={row.job_id + row.attempt} className="wrap-anywhere">
                {row.provider} {row.model} · {label(row.status)} · {row.input_tokens ?? "—"} in /{" "}
                {row.output_tokens ?? "—"} out ·{" "}
                {row.estimated_usd !== null
                  ? `$${row.estimated_usd} estimated`
                  : "Cost unavailable"}{" "}
                · {stamp(row.created_at)}
              </p>
            ))}
          </div>
        </Card>
      )}
      <Pages
        page={page}
        more={!!(request.data?.errors.has_more || request.data?.usage.has_more)}
        setPage={(value) => {
          setPage(value);
          request.reload();
        }}
      />
    </section>
  );
}

export function ProjectMonitoring({
  workspace,
  project,
  insight,
}: ProjectProps & { insight?: string }) {
  const settings = useLoad(
    useCallback(() => monitoring.preferences(workspace, project), [workspace, project]),
  );
  const [section, setSection] = useState("feed");
  const [saved, setSaved] = useState(false);
  return (
    <section aria-labelledby="monitoring-title" className="grid gap-4">
      <Card className="grid gap-3 p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 id="monitoring-title" className="text-xl font-semibold">
              Proactive monitoring
            </h2>
            <p className="text-sm text-muted-foreground">
              {settings.data &&
                (settings.data.preferences.enabled ? "Monitoring enabled" : "Monitoring is off")}
              {settings.data?.next_daily &&
                ` · Next daily brief ${stamp(settings.data.next_daily)}`}
              {settings.data?.next_weekly &&
                ` · Next weekly report ${stamp(settings.data.next_weekly)}`}
            </p>
          </div>
          {settings.data?.can_edit && (
            <PreferencesDialog
              workspace={workspace}
              project={project}
              value={settings.data}
              onSave={(value) => {
                settings.setData(value);
                setSaved(true);
              }}
            />
          )}
        </div>
        <LoadState request={settings} title="monitoring preferences" />
        {saved && (
          <p role="status" className="text-sm text-positive">
            Monitoring preferences saved.
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          {[
            ["feed", "Insights feed"],
            ["history", "Health history"],
            ...(settings.data?.can_view_operations ? [["operations", "Jobs and usage"]] : []),
          ].map(([key, title]) => (
            <Button
              key={key}
              aria-pressed={section === key}
              variant={section === key ? "primary" : "secondary"}
              onClick={() => setSection(key)}
            >
              {title}
            </Button>
          ))}
          <Link
            href={workspacePath(workspace, "reports")}
            className="self-center px-2 text-sm text-primary hover:underline"
          >
            Browse reports
          </Link>
        </div>
      </Card>
      {section === "feed" && <RiskFeed workspace={workspace} project={project} insight={insight} />}
      {section === "history" && <HealthHistory workspace={workspace} project={project} />}
      {section === "operations" && <Operations workspace={workspace} project={project} />}
    </section>
  );
}
