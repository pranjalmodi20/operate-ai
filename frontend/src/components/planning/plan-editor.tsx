"use client";

import { type ComponentProps } from "react";

import { Field } from "@/components/auth/fields";
import { selectClass } from "@/components/projects/project-form";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { type Plan, type PlannedTask, type TeamMember } from "@/lib/planning";
import { formatProjectDate, priorities, type Priority } from "@/lib/projects";

export function Notes({
  label,
  className,
  ...props
}: ComponentProps<"textarea"> & { label: string }) {
  return (
    <label className="grid gap-2 text-sm font-medium">
      {label}
      <textarea
        rows={3}
        className={`w-full rounded-lg border border-input bg-card px-3 py-2 text-base sm:text-sm ${className ?? ""}`}
        {...props}
      />
    </label>
  );
}

function LineEditor({
  label,
  value,
  change,
}: {
  label: string;
  value: string[];
  change: (value: string[]) => void;
}) {
  return (
    <Notes
      label={label}
      value={value.join("\n")}
      onChange={(event) => change(event.target.value.split("\n"))}
    />
  );
}

function TaskEditor({
  item,
  plan,
  team,
  change,
}: {
  item: PlannedTask;
  plan: Plan;
  team: TeamMember[];
  change: (item: PlannedTask) => void;
}) {
  return (
    <details className="rounded-xl border bg-card p-4">
      <summary className="cursor-pointer font-medium wrap-anywhere">
        {item.title || item.key} · {item.estimated_hours}h
      </summary>
      <div className="mt-4 grid gap-3">
        <Field
          label="Task title"
          value={item.title}
          maxLength={120}
          required
          onChange={(event) => change({ ...item, title: event.target.value })}
        />
        <Notes
          label="Task description"
          value={item.description}
          maxLength={300}
          required
          onChange={(event) => change({ ...item, description: event.target.value })}
        />
        <div className="grid gap-3 sm:grid-cols-3">
          <Field
            label="Task start"
            type="date"
            required
            value={item.start_date}
            onChange={(event) => change({ ...item, start_date: event.target.value })}
          />
          <Field
            label="Task due"
            type="date"
            required
            value={item.due_date}
            onChange={(event) => change({ ...item, due_date: event.target.value })}
          />
          <Field
            label="Estimated hours"
            type="number"
            min={1}
            max={160}
            required
            value={item.estimated_hours || ""}
            onChange={(event) => change({ ...item, estimated_hours: Number(event.target.value) })}
          />
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="grid gap-2 text-sm font-medium">
            Priority
            <select
              className={selectClass}
              value={item.priority}
              onChange={(event) => change({ ...item, priority: event.target.value as Priority })}
            >
              {Object.entries(priorities).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-2 text-sm font-medium">
            Suggested assignee
            <select
              className={selectClass}
              value={item.assignee_ref ?? ""}
              onChange={(event) => change({ ...item, assignee_ref: event.target.value || null })}
            >
              <option value="">Unassigned</option>
              {team.map((member) => (
                <option
                  key={member.ref}
                  value={member.ref}
                  disabled={member.weekly_hours === null || member.weekly_hours === 0}
                >
                  {member.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <LineEditor
          label="Required skills (one per line)"
          value={item.required_skills}
          change={(required_skills) => change({ ...item, required_skills })}
        />
        <LineEditor
          label="Subtasks (one per line)"
          value={item.subtasks}
          change={(subtasks) => change({ ...item, subtasks })}
        />
        <LineEditor
          label="Task acceptance criteria (one per line)"
          value={item.acceptance_criteria}
          change={(acceptance_criteria) => change({ ...item, acceptance_criteria })}
        />
        {plan.tasks.length > 1 && (
          <fieldset className="grid gap-2 rounded-xl border p-3">
            <legend className="px-1 text-sm font-medium">Prerequisites</legend>
            {plan.tasks
              .filter((task) => task.key !== item.key)
              .map((task) => (
                <label key={task.key} className="flex gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={item.dependency_keys.includes(task.key)}
                    className="accent-primary"
                    onChange={(event) =>
                      change({
                        ...item,
                        dependency_keys: event.target.checked
                          ? [...item.dependency_keys, task.key]
                          : item.dependency_keys.filter((key) => key !== task.key),
                      })
                    }
                  />
                  {task.title}
                </label>
              ))}
          </fieldset>
        )}
      </div>
    </details>
  );
}

export function PlanEditor({
  plan,
  team,
  change,
}: {
  plan: Plan;
  team: TeamMember[];
  change: (plan: Plan) => void;
}) {
  return (
    <div className="grid gap-5">
      <Card className="grid gap-3 p-4 sm:p-6">
        <h2 className="font-semibold">Project outline</h2>
        <Field
          label="Project name"
          value={plan.project_name}
          maxLength={120}
          required
          onChange={(event) => change({ ...plan, project_name: event.target.value })}
        />
        <LineEditor
          label="Objectives (one per line)"
          value={plan.objectives}
          change={(objectives) => change({ ...plan, objectives })}
        />
        <LineEditor
          label="Requirements (one per line)"
          value={plan.requirements}
          change={(requirements) => change({ ...plan, requirements })}
        />
        <LineEditor
          label="Assumptions (one per line)"
          value={plan.assumptions}
          change={(assumptions) => change({ ...plan, assumptions })}
        />
        <LineEditor
          label="Project acceptance criteria (one per line)"
          value={plan.acceptance_criteria}
          change={(acceptance_criteria) => change({ ...plan, acceptance_criteria })}
        />
      </Card>
      <section className="grid gap-3" aria-label="Milestones">
        <h2 className="font-semibold">
          Milestones <Badge>{plan.milestones.length}</Badge>
        </h2>
        {plan.milestones.map((item, index) => {
          const update = (changes: Partial<typeof item>) =>
            change({
              ...plan,
              milestones: plan.milestones.map((milestone, i) =>
                i === index ? { ...milestone, ...changes } : milestone,
              ),
            });
          return (
            <details key={index} className="rounded-xl border bg-card p-4">
              <summary className="cursor-pointer font-medium wrap-anywhere">{item.name}</summary>
              <div className="mt-4 grid gap-3">
                <Field
                  label="Milestone name"
                  value={item.name}
                  maxLength={120}
                  required
                  onChange={(event) => update({ name: event.target.value })}
                />
                <Notes
                  label="Milestone description"
                  value={item.description}
                  maxLength={300}
                  required
                  onChange={(event) => update({ description: event.target.value })}
                />
                <Field
                  label="Milestone due"
                  type="date"
                  required
                  value={item.due_date}
                  onChange={(event) => update({ due_date: event.target.value })}
                />
                <LineEditor
                  label="Milestone acceptance criteria (one per line)"
                  value={item.acceptance_criteria}
                  change={(acceptance_criteria) => update({ acceptance_criteria })}
                />
              </div>
            </details>
          );
        })}
      </section>
      <section className="grid gap-3" aria-label="Tasks">
        <h2 className="font-semibold">
          Tasks <Badge>{plan.tasks.length}</Badge>
        </h2>
        {plan.tasks.map((item) => (
          <TaskEditor
            key={item.key}
            item={item}
            plan={plan}
            team={team}
            change={(value) =>
              change({
                ...plan,
                tasks: plan.tasks.map((before) => (before.key === item.key ? value : before)),
              })
            }
          />
        ))}
      </section>
      <section className="grid gap-3" aria-label="Risks">
        <h2 className="font-semibold">Potential risks</h2>
        {plan.risks.length ? (
          plan.risks.map((item, index) => (
            <Card key={index} className="grid gap-3 p-4 sm:grid-cols-2">
              <Notes
                label="Risk"
                value={item.risk}
                maxLength={300}
                required
                onChange={(event) =>
                  change({
                    ...plan,
                    risks: plan.risks.map((value, i) =>
                      i === index ? { ...value, risk: event.target.value } : value,
                    ),
                  })
                }
              />
              <Notes
                label="Mitigation"
                value={item.mitigation}
                maxLength={300}
                required
                onChange={(event) =>
                  change({
                    ...plan,
                    risks: plan.risks.map((value, i) =>
                      i === index ? { ...value, mitigation: event.target.value } : value,
                    ),
                  })
                }
              />
            </Card>
          ))
        ) : (
          <p className="text-sm text-muted-foreground">No risks identified in this draft.</p>
        )}
      </section>
    </div>
  );
}

export function DependencyPreview({ plan }: { plan: Plan }) {
  const titles = new Map(plan.tasks.map((task) => [task.key, task.title]));
  return (
    <Card className="grid gap-3 p-5">
      <h2 className="font-semibold">Dependency preview</h2>
      <p className="text-sm text-muted-foreground">
        Prerequisites must finish by the start of the task that depends on them.
      </p>
      <ul className="grid gap-2">
        {plan.tasks.map((task) => (
          <li key={task.key} className="grid gap-1 rounded-lg border p-3 text-sm">
            <strong className="wrap-anywhere">{task.title}</strong>
            <span className="text-muted-foreground">
              {formatProjectDate(task.start_date)} – {formatProjectDate(task.due_date)} ·{" "}
              {task.estimated_hours}h
            </span>
            {task.dependency_keys.length ? (
              <span className="wrap-anywhere">
                After {task.dependency_keys.map((key) => titles.get(key) ?? key).join(", ")}
              </span>
            ) : (
              <span className="text-muted-foreground">No prerequisites</span>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function cleanPlan(plan: Plan): Plan {
  const lines = (items: string[]) => items.map((item) => item.trim()).filter(Boolean);
  return {
    ...plan,
    objectives: lines(plan.objectives),
    requirements: lines(plan.requirements),
    assumptions: lines(plan.assumptions),
    acceptance_criteria: lines(plan.acceptance_criteria),
    milestones: plan.milestones.map((milestone) => ({
      ...milestone,
      acceptance_criteria: lines(milestone.acceptance_criteria),
    })),
    tasks: plan.tasks.map((task) => ({
      ...task,
      required_skills: lines(task.required_skills),
      subtasks: lines(task.subtasks),
      acceptance_criteria: lines(task.acceptance_criteria),
    })),
  };
}
