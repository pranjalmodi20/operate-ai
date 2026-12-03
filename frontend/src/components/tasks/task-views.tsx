"use client";

import { ArrowLeft, ArrowRight, CalendarDays, Columns3, List, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useRef, useState } from "react";

import { Feedback } from "@/components/auth/fields";
import { selectClass } from "@/components/projects/project-form";
import { TaskForm } from "@/components/tasks/task-form";
import { TaskPanel } from "@/components/tasks/task-panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Table } from "@/components/ui/table";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import { formatProjectDate, priorities, projectPath, type ProjectDetails } from "@/lib/projects";
import {
  type Task,
  type TaskFields,
  type TaskFilters,
  type TaskListItem,
  type TaskStatus,
  taskApi,
  taskError,
  taskLink,
  taskStatuses,
} from "@/lib/tasks";

type FilterValues = Pick<TaskFilters, "status" | "priority">;

function Filters({
  value,
  onChange,
  disabled = false,
}: {
  value: FilterValues;
  disabled?: boolean;
  onChange: (value: FilterValues) => void;
}) {
  return (
    <div className="flex flex-wrap gap-3">
      <label className="grid gap-1 text-xs font-semibold">
        Filter by status
        <select
          className={selectClass}
          disabled={disabled}
          value={value.status ?? ""}
          onChange={(event) =>
            onChange({ ...value, status: event.target.value as FilterValues["status"] })
          }
        >
          <option value="">All statuses</option>
          {Object.entries(taskStatuses).map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label className="grid gap-1 text-xs font-semibold">
        Filter by priority
        <select
          className={selectClass}
          disabled={disabled}
          value={value.priority ?? ""}
          onChange={(event) =>
            onChange({ ...value, priority: event.target.value as FilterValues["priority"] })
          }
        >
          <option value="">All priorities</option>
          {Object.entries(priorities).map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

function TaskTable({
  items,
  open,
  organization,
}: {
  items: TaskListItem[];
  organization: string;
  open?: (task: TaskListItem) => void;
}) {
  return (
    <Card>
      <Table aria-label="Tasks">
        <thead>
          <tr>
            <th scope="col">Task</th>
            <th scope="col">Status</th>
            <th scope="col">Priority</th>
            <th scope="col">Due date</th>
            <th scope="col">Progress</th>
          </tr>
        </thead>
        <tbody>
          {items.map((task) => (
            <tr key={task.id}>
              <td>
                {open ? (
                  <button
                    onClick={() => open(task)}
                    className="text-left font-semibold wrap-anywhere hover:text-primary"
                  >
                    {task.title}
                  </button>
                ) : (
                  <Link
                    href={taskLink(organization, task.project_id, task.id)}
                    className="font-semibold wrap-anywhere text-primary hover:underline"
                  >
                    {task.title}
                  </Link>
                )}
                {!open && (
                  <p className="mt-1 text-xs wrap-anywhere text-muted-foreground">
                    {task.project_name}
                  </p>
                )}
              </td>
              <td>
                <Badge>{taskStatuses[task.status]}</Badge>
              </td>
              <td>{priorities[task.priority]}</td>
              <td className="whitespace-nowrap">
                {task.due_date ? formatProjectDate(task.due_date) : "—"}
              </td>
              <td>{task.completion_percentage}%</td>
            </tr>
          ))}
        </tbody>
      </Table>
    </Card>
  );
}

function Board({
  items,
  open,
  writable,
  busy,
  move,
  status,
}: {
  items: TaskListItem[];
  writable: boolean;
  busy: boolean;
  status?: TaskStatus | "";
  open: (task: TaskListItem) => void;
  move: (task: TaskListItem, status: TaskStatus) => void;
}) {
  const [target, setTarget] = useState<TaskStatus>();
  const drag = useRef<string | null>(null);
  const columns = (Object.keys(taskStatuses) as TaskStatus[]).filter(
    (column) => !status || status === column,
  );
  return (
    <div className="min-w-0 overflow-x-auto pb-3" role="region" aria-label="Kanban board">
      <div
        className={
          status ? "grid max-w-sm grid-cols-1 gap-3" : "grid min-w-[66rem] grid-cols-5 gap-3"
        }
      >
        {columns.map((column) => {
          const cards = items.filter((task) => task.status === column);
          return (
            <section
              key={column}
              aria-label={taskStatuses[column]}
              className={`min-h-60 min-w-0 rounded-xl border p-3 ${target === column ? "border-primary bg-accent" : "bg-secondary/55"}`}
              onDragOver={(event) => {
                if (!drag.current || busy) return;
                event.preventDefault();
                event.dataTransfer.dropEffect = "move";
                setTarget(column);
              }}
              onDrop={(event) => {
                if (!drag.current) return;
                event.preventDefault();
                const task = items.find(({ id }) => id === drag.current);
                drag.current = null;
                setTarget(undefined);
                if (task) move(task, column);
              }}
            >
              <div className="mb-3 flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">{taskStatuses[column]}</h3>
                <Badge>{cards.length}</Badge>
              </div>
              <ul className="grid gap-2">
                {cards.map((task) => (
                  <li
                    key={task.id}
                    draggable={writable && !busy && task.id !== "pending"}
                    onDragStart={(event) => {
                      drag.current = task.id;
                      event.dataTransfer.effectAllowed = "move";
                      event.dataTransfer.setData("text/plain", task.id);
                    }}
                    onDragEnd={() => {
                      drag.current = null;
                      setTarget(undefined);
                    }}
                    className="grid gap-2 rounded-lg border bg-card p-3 shadow-xs"
                  >
                    <button
                      type="button"
                      disabled={task.id === "pending"}
                      className="text-left text-sm font-semibold wrap-anywhere hover:text-primary"
                      onClick={() => open(task)}
                    >
                      {task.title}
                    </button>
                    <div className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
                      <Badge>{priorities[task.priority]}</Badge>
                      <span>{task.completion_percentage}%</span>
                    </div>
                    {task.due_date && (
                      <span className="text-xs text-muted-foreground">
                        Due {formatProjectDate(task.due_date)}
                      </span>
                    )}
                    {writable && (
                      <select
                        disabled={busy}
                        aria-label={`Move ${task.title}`}
                        value={task.status}
                        className="w-full rounded-md border bg-card px-2 py-1 text-xs"
                        onChange={(event) => move(task, event.target.value as TaskStatus)}
                      >
                        {Object.entries(taskStatuses).map(([id, label]) => (
                          <option key={id} value={id}>
                            {label}
                          </option>
                        ))}
                      </select>
                    )}
                  </li>
                ))}
              </ul>
              {!cards.length && <p className="pt-2 text-xs text-muted-foreground">No tasks</p>}
            </section>
          );
        })}
      </div>
    </div>
  );
}

function Pagination({
  page,
  more,
  change,
  disabled = false,
}: {
  disabled?: boolean;
  page: number;
  more: boolean;
  change: (page: number) => void;
}) {
  if (page === 1 && !more) return null;
  return (
    <nav aria-label="Task pages" className="flex flex-wrap items-center gap-3">
      <Button size="small" disabled={disabled || page === 1} onClick={() => change(page - 1)}>
        <ArrowLeft aria-hidden="true" />
        Previous
      </Button>
      <span className="text-sm text-muted-foreground">Page {page}</span>
      <Button size="small" disabled={disabled || !more} onClick={() => change(page + 1)}>
        Next
        <ArrowRight aria-hidden="true" />
      </Button>
    </nav>
  );
}

function TaskLoading() {
  return (
    <div role="status" aria-label="Loading tasks">
      <Skeleton className="h-44" />
    </div>
  );
}

function ProjectTaskResults({
  project,
  filters,
  page,
  setPage,
  view,
  selected,
  clearSelected,
  open,
  onChange,
  setSubmitting,
}: {
  project: ProjectDetails;
  setSubmitting: (value: boolean) => void;
  filters: FilterValues;
  page: number;
  setPage: (value: number) => void;
  view: "board" | "list";
  selected?: string;
  clearSelected: () => void;
  open: (id: string) => void;
  onChange: () => void;
}) {
  const org = project.organization_id;
  const projectId = project.id;
  const writable = project.access !== "viewer" && !project.archived_at;
  const load = useCallback(
    () =>
      taskApi.list(org, projectId, { status: filters.status, priority: filters.priority, page }),
    [org, projectId, filters.status, filters.priority, page],
  );
  const results = useLoad(load);
  const [creating, setCreating] = useState(false);
  const [preview, setPreview] = useState<TaskListItem[]>();
  const [message, setMessage] = useState("");
  const action = useAction(taskError);
  const lock = useRef(false);
  const items = preview ?? results.data?.items ?? [];
  const openTask = (task: TaskListItem) => {
    if (task.id !== "pending") open(task.id);
  };

  function execute(
    request: () => Promise<Task>,
    optimistic: TaskListItem[],
    success: string,
    after?: (task: Task) => void,
  ) {
    if (lock.current) return;
    lock.current = true;
    setSubmitting(true);
    setMessage("");
    setPreview(optimistic);
    void action.perform(async () => {
      try {
        const saved = await request();
        results.setData((previous) => ({
          items: optimistic.map((item) =>
            item.id === "pending" || item.id === saved.id
              ? { ...saved, project_name: item.project_name }
              : item,
          ),
          has_more: previous?.has_more ?? false,
        }));
        after?.(saved);
        setMessage(success);
        results.refresh();
        onChange();
      } finally {
        setPreview(undefined);
        lock.current = false;
        setSubmitting(false);
      }
    });
  }

  function create(fields: TaskFields) {
    const optimistic = {
      ...fields,
      id: "pending",
      project_name: project.name,
      project_id: projectId,
      version: 1,
      created_at: "",
      updated_at: "",
      completion_percentage: fields.completion_percentage ?? 0,
    };
    execute(
      () => taskApi.create(org, projectId, fields),
      [optimistic, ...items],
      "Task created.",
      (task) => {
        setCreating(false);
        open(task.id);
      },
    );
  }

  function move(task: TaskListItem, status: TaskStatus) {
    if (!writable || task.status === status) return;
    const completion_percentage =
      status === "done" ? 100 : task.status === "done" ? 0 : task.completion_percentage;
    execute(
      () => taskApi.status(org, projectId, task, status),
      items.map((item) =>
        item.id === task.id ? { ...item, status, completion_percentage } : item,
      ),
      `Moved ${task.title} to ${taskStatuses[status]}.`,
    );
  }

  const filtered = items.filter(
    (task) =>
      (!filters.status || task.status === filters.status) &&
      (!filters.priority || task.priority === filters.priority),
  );

  return (
    <div className="grid min-w-0 gap-4">
      {writable && (
        <div>
          <Dialog open={creating} onOpenChange={setCreating}>
            <DialogTrigger asChild>
              <Button variant="primary" disabled={action.busy}>
                <Plus aria-hidden="true" />
                New task
              </Button>
            </DialogTrigger>
            <DialogContent className="p-5 sm:p-7">
              <DialogTitle className="mb-1 pr-8 text-lg font-semibold">Create task</DialogTitle>
              <DialogDescription className="mb-4 text-sm text-muted-foreground">
                {project.name}
              </DialogDescription>
              <TaskForm
                project={project}
                error={action.error}
                pending={action.busy}
                onSave={create}
              />
            </DialogContent>
          </Dialog>
        </div>
      )}
      {!creating && action.error && (
        <div className="flex flex-wrap items-center gap-3">
          <Feedback error message={action.error} />
          <Button size="small" onClick={results.reload}>
            Reload tasks
          </Button>
        </div>
      )}
      {message && <Feedback message={message} />}
      {results.error ? (
        <div className="flex flex-wrap items-center gap-3">
          <Feedback error message={results.error} />
          <Button onClick={results.reload}>Retry tasks</Button>
        </div>
      ) : !results.data && !preview ? (
        <TaskLoading />
      ) : view === "board" ? (
        <Board
          items={filtered}
          status={filters.status}
          open={openTask}
          writable={writable}
          busy={action.busy}
          move={move}
        />
      ) : filtered.length ? (
        <TaskTable items={filtered} organization={org} open={openTask} />
      ) : (
        <Card className="p-6 text-sm text-muted-foreground">No tasks match these filters.</Card>
      )}
      {results.data && (
        <Pagination
          page={page}
          more={results.data.has_more}
          change={setPage}
          disabled={action.busy}
        />
      )}
      {selected && (
        <TaskPanel
          key={selected}
          project={project}
          id={selected}
          editable={writable}
          onClose={clearSelected}
          onChange={() => {
            results.refresh();
            onChange();
          }}
        />
      )}
    </div>
  );
}

export function ProjectTasks({
  project,
  selected,
  onChange,
}: {
  project: ProjectDetails;
  selected?: string;
  onChange: () => void;
}) {
  const [view, setView] = useState<"board" | "list">("board");
  const [filters, setFilters] = useState<FilterValues>({});
  const [page, setPage] = useState(1);
  const [submitting, setSubmitting] = useState(false);
  const router = useRouter();
  const base = projectPath(project.organization_id, project.id);
  return (
    <section className="grid min-w-0 gap-4" aria-label="Project tasks">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <Filters
          value={filters}
          disabled={submitting}
          onChange={(value) => {
            setFilters(value);
            setPage(1);
          }}
        />
        <div className="flex gap-2">
          <Button
            size="small"
            aria-pressed={view === "board"}
            variant={view === "board" ? "primary" : "secondary"}
            onClick={() => setView("board")}
          >
            <Columns3 aria-hidden="true" />
            Board
          </Button>
          <Button
            size="small"
            aria-pressed={view === "list"}
            variant={view === "list" ? "primary" : "secondary"}
            onClick={() => setView("list")}
          >
            <List aria-hidden="true" />
            List
          </Button>
        </div>
      </div>
      <ProjectTaskResults
        key={JSON.stringify([filters, page])}
        project={project}
        view={view}
        page={page}
        setPage={setPage}
        filters={filters}
        selected={selected}
        onChange={onChange}
        setSubmitting={setSubmitting}
        clearSelected={() => router.replace(base + "?tab=tasks", { scroll: false })}
        open={(id) =>
          router.replace(taskLink(project.organization_id, project.id, id), { scroll: false })
        }
      />
    </section>
  );
}

function monthText(value: Date) {
  return new Intl.DateTimeFormat("en", { month: "long", year: "numeric", timeZone: "UTC" }).format(
    value,
  );
}

function dateKey(value: Date) {
  return value.toISOString().slice(0, 10);
}

function MonthGrid({
  year,
  month,
  items,
  organization,
}: {
  year: number;
  month: number;
  items: TaskListItem[];
  organization: string;
}) {
  const first = new Date(Date.UTC(year, month, 1)).getUTCDay();
  const count = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  const days = Array.from({ length: count }, (_, index) => {
    const date = new Date(Date.UTC(year, month, index + 1));
    return { date, tasks: items.filter((task) => task.due_date === dateKey(date)) };
  });
  return (
    <Card className="overflow-hidden">
      <div className="hidden grid-cols-7 border-b bg-secondary/70 sm:grid">
        {["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((day) => (
          <p key={day} className="p-2 text-xs font-semibold text-muted-foreground">
            {day}
          </p>
        ))}
      </div>
      <ol className="grid gap-px bg-border sm:grid-cols-7">
        {Array.from({ length: first }, (_, index) => (
          <li key={`pad-${index}`} aria-hidden="true" className="hidden bg-secondary/60 sm:block" />
        ))}
        {days.map(({ date, tasks }) => (
          <li
            key={dateKey(date)}
            className={`min-w-0 bg-card p-2 sm:min-h-24 ${tasks.length ? "" : "hidden sm:block"}`}
          >
            <time className="text-xs font-medium text-muted-foreground" dateTime={dateKey(date)}>
              <span className="sm:hidden">{formatProjectDate(dateKey(date))}</span>
              <span className="hidden sm:inline">{date.getUTCDate()}</span>
            </time>
            <ul className="mt-1 grid gap-1">
              {tasks.map((task) => (
                <li key={task.id}>
                  <Link
                    className="block rounded-md bg-accent px-1.5 py-1 text-xs wrap-anywhere text-accent-foreground hover:underline"
                    href={taskLink(organization, task.project_id, task.id)}
                    title={task.project_name}
                  >
                    {task.title}
                  </Link>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
      {!items.length && (
        <p className="p-5 text-sm text-muted-foreground">No tasks are due in this month.</p>
      )}
    </Card>
  );
}

function WorkspaceTaskResults({
  organization,
  filters,
  calendar,
  year,
  month,
  page,
  setPage,
}: {
  organization: string;
  filters: FilterValues;
  calendar: boolean;
  year: number;
  month: number;
  page: number;
  setPage: (value: number) => void;
}) {
  const start = calendar ? dateKey(new Date(Date.UTC(year, month, 1))) : "";
  const end = calendar ? dateKey(new Date(Date.UTC(year, month + 1, 0))) : "";
  const load = useCallback(
    () =>
      taskApi.list(organization, undefined, {
        status: filters.status,
        priority: filters.priority,
        mine: !calendar,
        due_from: start,
        due_to: end,
        page,
        page_size: calendar ? 100 : 50,
      }),
    [organization, filters.status, filters.priority, calendar, start, end, page],
  );
  const results = useLoad(load);
  if (results.error)
    return (
      <div className="flex flex-wrap items-center gap-3">
        <Feedback error message={results.error} />
        <Button onClick={results.reload}>Retry tasks</Button>
      </div>
    );
  if (!results.data) return <TaskLoading />;
  const { items, has_more } = results.data;
  return (
    <>
      {calendar ? (
        <MonthGrid year={year} month={month} items={items} organization={organization} />
      ) : items.length ? (
        <TaskTable items={items} organization={organization} />
      ) : (
        <Card className="p-6 text-sm text-muted-foreground">
          No assigned tasks match these filters.
        </Card>
      )}
      <Pagination page={page} more={has_more} change={setPage} />
    </>
  );
}

export function WorkspaceTasks({ calendar = false }: { calendar?: boolean }) {
  const { workspace } = useWorkspace();
  const [filters, setFilters] = useState<FilterValues>({});
  const [page, setPage] = useState(1);
  const [date, setDate] = useState(() => {
    const now = new Date();
    return new Date(Date.UTC(now.getFullYear(), now.getMonth(), 1));
  });
  const year = date.getUTCFullYear();
  const month = date.getUTCMonth();
  function moveMonth(by: number) {
    setDate(new Date(Date.UTC(year, month + by, 1)));
    setPage(1);
  }

  return (
    <div className="grid gap-5">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">
          {calendar ? "Calendar" : "My Tasks"}
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {calendar
            ? "Due dates from projects you can access."
            : "Tasks assigned to you in this workspace."}
        </p>
      </div>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <Filters
          value={filters}
          onChange={(value) => {
            setFilters(value);
            setPage(1);
          }}
        />
        {calendar && (
          <div className="flex flex-wrap items-center gap-2">
            <Button size="icon" aria-label="Previous month" onClick={() => moveMonth(-1)}>
              <ArrowLeft aria-hidden="true" />
            </Button>
            <div
              className="flex min-w-36 items-center justify-center gap-2 text-sm font-semibold"
              aria-live="polite"
            >
              <CalendarDays className="size-4 text-primary" aria-hidden="true" />
              {monthText(date)}
            </div>
            <Button size="icon" aria-label="Next month" onClick={() => moveMonth(1)}>
              <ArrowRight aria-hidden="true" />
            </Button>
          </div>
        )}
      </div>
      <WorkspaceTaskResults
        key={JSON.stringify([filters, page, year, month])}
        organization={workspace.id}
        calendar={calendar}
        year={year}
        month={month}
        filters={filters}
        page={page}
        setPage={setPage}
      />
    </div>
  );
}
