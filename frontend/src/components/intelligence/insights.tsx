"use client";

import { Activity, CalendarDays, CircleAlert, Flag, Route } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useCallback, useState } from "react";

import { Feedback, Field } from "@/components/auth/fields";
import { ProjectMonitoring } from "@/components/monitoring/project-monitoring";
import { DependencyCanvas } from "@/components/intelligence/dependency-canvas";
import { TaskPredictions } from "@/components/intelligence/task-predictions";
import { selectClass } from "@/components/projects/project-form";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import {
  type Impact,
  type Report,
  type Risk,
  intelligenceApi,
  intelligenceError,
  workingTime,
} from "@/lib/intelligence";
import { formatProjectDate, projectPath, projects } from "@/lib/projects";
import { taskLink } from "@/lib/tasks";

const healthLabels = {
  critical: "Critical",
  at_risk: "At risk",
  on_track: "On track",
  no_data: "No data",
};

function ProjectSelector({
  workspace,
  selected,
  choose,
  query,
  page,
  setPage,
}: {
  workspace: string;
  selected: string;
  choose: (id: string) => void;
  query: string;
  page: number;
  setPage: (page: number) => void;
}) {
  const load = useCallback(
    () =>
      projects.list(workspace, {
        q: query,
        page,
        status: "",
        priority: "",
        sort: "name_asc",
        archive: "all",
      }),
    [workspace, query, page],
  );
  const resource = useLoad(load);
  if (resource.error)
    return (
      <div className="flex items-center gap-2">
        <Feedback error message={resource.error} />
        <Button onClick={resource.reload}>Retry projects</Button>
      </div>
    );
  if (!resource.data)
    return (
      <div role="status" aria-label="Loading projects">
        <Skeleton className="h-10 max-w-lg" />
      </div>
    );
  const value = resource.data;
  return (
    <div className="flex flex-wrap items-end gap-2">
      <label className="grid min-w-0 grow gap-1 text-sm font-medium sm:min-w-60">
        Project
        <select
          className={selectClass}
          value={selected}
          onChange={(event) => choose(event.target.value)}
        >
          <option value="">Choose a project</option>
          {selected && !value.items.some((item) => item.id === selected) && (
            <option value={selected}>Selected project</option>
          )}
          {value.items.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
              {item.archived_at ? " (archived)" : ""}
            </option>
          ))}
        </select>
      </label>
      <Button size="small" disabled={page === 1} onClick={() => setPage(page - 1)}>
        Previous
      </Button>
      <Button
        size="small"
        disabled={page * value.page_size >= value.total}
        onClick={() => setPage(page + 1)}
      >
        Next
      </Button>
    </div>
  );
}

function TaskLinks({
  workspace,
  project,
  tasks,
  titles,
}: {
  workspace: string;
  project: string;
  tasks: string[];
  titles: Map<string, string>;
}) {
  return (
    <ul className="flex flex-wrap gap-2">
      {tasks.map((id) => (
        <li key={id}>
          <Link
            className="block rounded-lg bg-secondary px-2 py-1 text-xs wrap-anywhere text-primary hover:underline"
            href={taskLink(workspace, project, id)}
          >
            {titles.get(id) ?? "Task"}
          </Link>
        </li>
      ))}
    </ul>
  );
}

function ImpactResult({
  value,
  workspace,
  project,
  titles,
}: {
  value: Impact;
  workspace: string;
  project: string;
  titles: Map<string, string>;
}) {
  const groups = [
    ["Direct prerequisites", value.prerequisites],
    ["Direct dependents", value.dependents],
    ["All upstream tasks", value.upstream],
    ["All downstream tasks", value.downstream],
  ] as const;
  return (
    <div className="grid gap-4">
      <p role="status" className="text-sm font-medium">
        Project finish shift {workingTime(value.project_delay_minutes)}
        {value.delayed_completion && ` · ${formatProjectDate(value.delayed_completion)}`}
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        {groups.map(([label, ids]) => (
          <div key={label} className="grid content-start gap-2">
            <h3 className="text-sm font-semibold">{label}</h3>
            {ids.length ? (
              <TaskLinks workspace={workspace} project={project} tasks={ids} titles={titles} />
            ) : (
              <p className="text-xs text-muted-foreground">None</p>
            )}
          </div>
        ))}
      </div>
      <div>
        <h3 className="mb-2 text-sm font-semibold">Downstream schedule changes</h3>
        {value.affected.length ? (
          <ul className="grid gap-2">
            {value.affected.map((item) => (
              <li key={item.task_id} className="rounded-lg border p-2 text-sm">
                <Link
                  className="text-primary underline"
                  href={taskLink(workspace, project, item.task_id)}
                >
                  {titles.get(item.task_id) ?? "Task"}
                </Link>
                <span className="ml-2 text-muted-foreground">
                  {workingTime(item.delay_minutes)} later ·{" "}
                  {item.delayed_finish && formatProjectDate(item.delayed_finish)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">
            No downstream forecast shifts in this scenario.
          </p>
        )}
      </div>
    </div>
  );
}

function ImpactPanel({
  workspace,
  project,
  selected,
  onSelect,
  report,
  titles,
}: {
  workspace: string;
  project: string;
  selected: string;
  onSelect: (id: string) => void;
  report: Report;
  titles: Map<string, string>;
}) {
  const [delay, setDelay] = useState("1");
  const [impact, setImpact] = useState<Impact>();
  const action = useAction(intelligenceError);
  if (!report.tasks.length) return null;
  const task = report.tasks.find((item) => item.id === selected);
  const slack = task?.slack_minutes;
  const completed = task?.status === "done";
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void action.perform(async () => {
      setImpact(
        await intelligenceApi.impact(workspace, project, selected, completed ? 0 : Number(delay)),
      );
    });
  }
  return (
    <Card className="grid gap-4 p-4 sm:p-5">
      <h2 className="font-semibold">Task impact</h2>
      <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
        <label className="grid min-w-0 grow gap-2 text-sm font-medium">
          Task to analyze
          <select
            className={selectClass}
            required
            value={selected}
            onChange={(event) => onSelect(event.target.value)}
          >
            <option value="">Choose a task</option>
            {report.tasks.map((task) => (
              <option key={task.id} value={task.id}>
                {task.title}
              </option>
            ))}
          </select>
        </label>
        <Field
          label="Delay in workdays"
          type="number"
          min={0}
          max={365}
          required
          disabled={completed}
          value={completed ? "0" : delay}
          onChange={(event) => {
            setDelay(event.target.value);
            setImpact(undefined);
          }}
        />
        <Button type="submit" variant="primary" disabled={!task || action.busy}>
          {action.busy ? "Calculating…" : "Analyze impact"}
        </Button>
      </form>
      {completed && (
        <p className="text-sm text-muted-foreground">
          This task is complete. You can inspect dependencies without simulating a delay.
        </p>
      )}
      {typeof slack === "number" && (
        <p className="text-sm text-muted-foreground">Schedule slack {workingTime(slack)}</p>
      )}
      {action.error && <Feedback error message={action.error} />}
      {impact?.task_id === selected && (
        <ImpactResult value={impact} workspace={workspace} project={project} titles={titles} />
      )}
    </Card>
  );
}

function RiskItem({
  issue,
  workspace,
  project,
  titles,
  report,
}: {
  issue: Risk;
  workspace: string;
  project: string;
  titles: Map<string, string>;
  report: Report;
}) {
  return (
    <li className="grid gap-2 rounded-xl border p-3">
      <div className="flex flex-wrap items-start gap-2">
        <Badge variant={issue.severity === "high" ? "destructive" : "secondary"}>
          {issue.severity === "high" ? "High" : "Warning"}
        </Badge>
        <h3 className="text-sm font-semibold wrap-anywhere">{issue.summary}</h3>
      </div>
      <p className="text-sm text-muted-foreground">{issue.explanation}</p>
      {issue.task_ids.length > 0 && (
        <TaskLinks workspace={workspace} project={project} tasks={issue.task_ids} titles={titles} />
      )}
      {issue.milestone_ids.length > 0 && (
        <ul className="text-sm">
          {issue.milestone_ids.map((id) => (
            <li key={id}>
              <Link
                className="text-primary underline"
                href={projectPath(workspace, project) + "?tab=milestones"}
              >
                {report.milestones.find((item) => item.id === id)?.name ?? "Milestone"}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {Object.keys(issue.metrics).some((key) => key !== "member_id") && (
        <dl className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          {Object.entries(issue.metrics)
            .filter(([key]) => key !== "member_id")
            .map(([key, value]) => (
              <div key={key} className="flex gap-1">
                <dt className="capitalize">
                  {key.endsWith("_minutes")
                    ? key.slice(0, -8).replaceAll("_", " ")
                    : key.replaceAll("_", " ")}
                </dt>
                <dd className="font-medium text-foreground">
                  {key.endsWith("_minutes") && typeof value === "number"
                    ? workingTime(value)
                    : String(value ?? "—")}
                </dd>
              </div>
            ))}
        </dl>
      )}
    </li>
  );
}

function HealthReport({
  workspace,
  project,
  report,
  refresh,
}: {
  workspace: string;
  project: string;
  report: Report;
  refresh: () => void;
}) {
  const [selectedTask, setSelectedTask] = useState("");
  const selected = report.tasks.some((task) => task.id === selectedTask) ? selectedTask : "";
  const titles = new Map(report.tasks.map((task) => [task.id, task.title]));
  const stats = [
    { label: "Project health", value: healthLabels[report.health], icon: Activity },
    {
      label: "Estimated completion",
      value: report.estimated_completion_date
        ? formatProjectDate(report.estimated_completion_date)
        : "No open work",
      icon: CalendarDays,
    },
    { label: "Blocked tasks", value: report.blocked_tasks.length, icon: CircleAlert },
    {
      label: "Milestones complete",
      value: `${report.milestones_completed} / ${report.milestones_total}`,
      icon: Flag,
    },
  ];
  return (
    <div className="grid min-w-0 gap-5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted-foreground">
        <span>
          {report.source === "snapshot" ? "Background snapshot" : "Live calculation"} ·{" "}
          {formatProjectDate(report.as_of)}
        </span>
        <Button size="small" onClick={refresh}>
          Refresh insights
        </Button>
      </div>
      {report.refresh_pending && (
        <p className="text-xs text-muted-foreground">
          A background refresh is queued. The values below use committed project data.
        </p>
      )}
      {report.worker_failed && (
        <p className="text-xs text-muted-foreground">
          A background refresh reached its retry limit. The values below were calculated live.
        </p>
      )}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {stats.map(({ label, value, icon: Icon }) => (
          <Card key={label} className="grid min-w-0 gap-1 p-3 sm:p-4">
            <Icon className="mb-1 size-4 text-primary" aria-hidden="true" />
            <p className="text-xs text-muted-foreground">{label}</p>
            <p className="font-semibold wrap-anywhere">{value}</p>
          </Card>
        ))}
      </div>
      <DependencyCanvas report={report} selected={selected} onSelect={setSelectedTask} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="grid content-start gap-3 p-4">
          <h2 className="flex items-center gap-2 font-semibold">
            <Route className="size-4 text-primary" aria-hidden="true" />
            Critical path
          </h2>
          {report.critical_path.length ? (
            <TaskLinks
              workspace={workspace}
              project={project}
              tasks={report.critical_path}
              titles={titles}
            />
          ) : (
            <p className="text-sm text-muted-foreground">No remaining path.</p>
          )}
        </Card>
        <Card className="grid content-start gap-3 p-4">
          <h2 className="font-semibold">Blocked work</h2>
          {report.blocked_tasks.length ? (
            <TaskLinks
              workspace={workspace}
              project={project}
              tasks={report.blocked_tasks}
              titles={titles}
            />
          ) : (
            <p className="text-sm text-muted-foreground">
              No unfinished prerequisites blocking open tasks.
            </p>
          )}
        </Card>
      </div>
      <ImpactPanel
        key={selected}
        workspace={workspace}
        project={project}
        report={report}
        titles={titles}
        selected={selected}
        onSelect={setSelectedTask}
      />
      <Card className="grid gap-3 p-4 sm:p-5">
        <h2 className="font-semibold">Schedule risks and evidence</h2>
        {report.risks.length ? (
          <ul className="grid gap-2">
            {report.risks.map((item, i) => (
              <RiskItem
                key={i}
                issue={item}
                workspace={workspace}
                project={project}
                titles={titles}
                report={report}
              />
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">
            No schedule risk signals for this project.
          </p>
        )}
      </Card>
      <Card className="p-4">
        <details>
          <summary className="cursor-pointer text-sm font-semibold">
            Scheduling assumptions and task order
          </summary>
          <p className="my-3 text-sm text-muted-foreground">
            Forecasts use Monday–Friday, eight-hour workdays, the workspace time zone, and remaining
            task effort. Missing estimates use one workday. Workload signals compare this project’s
            forecast against profile hours. The forecast allows parallel tasks and does not
            reschedule them to match resource limits.
          </p>
          <TaskLinks
            workspace={workspace}
            project={project}
            tasks={report.topological_order}
            titles={titles}
          />
        </details>
      </Card>
    </div>
  );
}

function ProjectReport({ workspace, project }: { workspace: string; project: string }) {
  const load = useCallback(
    async () => intelligenceApi.report(workspace, project),
    [workspace, project],
  );
  const resource = useLoad(load, intelligenceError);
  if (resource.error)
    return (
      <Card className="grid justify-items-start gap-3 p-5">
        <Feedback error message={resource.error} />
        <Button onClick={resource.reload}>Retry insights</Button>
      </Card>
    );
  if (!resource.data)
    return (
      <div role="status" aria-label="Loading project insights">
        <Skeleton className="h-48" />
      </div>
    );
  return (
    <HealthReport
      workspace={workspace}
      project={project}
      report={resource.data}
      refresh={resource.refresh}
    />
  );
}

export function Insights({
  initialProject,
  initialInsight,
}: {
  initialProject?: string;
  initialInsight?: string;
}) {
  const { workspace } = useWorkspace();
  const [selected, select] = useState(initialProject ?? "");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  return (
    <div className="grid min-w-0 gap-5">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">AI Insights</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          See what is blocking delivery and how schedule changes propagate.
        </p>
      </div>
      <Card className="grid gap-3 p-4">
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            setQuery(String(new FormData(event.currentTarget).get("q")).trim());
            setPage(1);
          }}
        >
          <Field label="Find projects" name="q" type="search" maxLength={120} />
          <Button type="submit">Search</Button>
        </form>
        <ProjectSelector
          key={query + page}
          workspace={workspace.id}
          selected={selected}
          choose={select}
          query={query}
          page={page}
          setPage={setPage}
        />
      </Card>
      {selected ? (
        <div className="grid min-w-0 gap-5" key={selected}>
          <ProjectMonitoring
            workspace={workspace.id}
            project={selected}
            insight={initialProject === selected ? initialInsight : undefined}
          />
          <TaskPredictions workspace={workspace.id} project={selected} />
          <ProjectReport workspace={workspace.id} project={selected} />
        </div>
      ) : (
        <Card>
          <EmptyState
            icon={<Activity />}
            title="Choose a project"
            description="Select a project to see its health and dependencies."
          />
        </Card>
      )}
    </div>
  );
}
