"use client";

import { UsersRound } from "lucide-react";
import { type FormEvent, useCallback, useState } from "react";

import { Feedback } from "@/components/auth/fields";
import { ConfirmProjectAction } from "@/components/projects/project-actions";
import { selectClass } from "@/components/projects/project-form";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table } from "@/components/ui/table";
import { useAction, useLoad } from "@/components/workspaces/requests";
import {
  type AssignableProjectRole,
  type ProjectDetails,
  projectError,
  projectRoles,
  projects,
} from "@/lib/projects";
import { workspaces } from "@/lib/workspaces";

function AddMember({
  project,
  query,
  onChange,
}: {
  project: ProjectDetails;
  query: string;
  onChange: (message: string) => void;
}) {
  const id = project.organization_id;
  const load = useCallback(() => workspaces.members(id, query, undefined, 100), [id, query]);
  const roster = useLoad(load);
  const action = useAction(projectError);
  if (roster.error)
    return (
      <div className="grid justify-items-start gap-3">
        <Feedback error message={roster.error} />
        <Button onClick={roster.reload}>Retry members</Button>
      </div>
    );
  if (!roster.data)
    return (
      <div role="status" aria-label="Loading eligible workspace members">
        <Skeleton className="h-9 max-w-md" />
      </div>
    );
  const candidates = roster.data.items.filter(
    (candidate) => !project.members.some((member) => member.membership_id === candidate.id),
  );
  if (!candidates.length)
    return (
      <p className="text-sm text-muted-foreground">
        No eligible workspace members in these results.
      </p>
    );
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const id = String(fields.get("member"));
    const role = fields.get("role") as AssignableProjectRole;
    void action.perform(async () => {
      await projects.saveMember(project.organization_id, project.id, id, role);
      onChange("Project member added.");
    });
  }
  return (
    <form onSubmit={submit} className="grid items-end gap-3 sm:grid-cols-[1fr_9rem_auto]">
      <label className="grid gap-1.5 text-sm font-medium">
        Workspace member
        <select name="member" className={selectClass} required defaultValue="">
          <option value="" disabled>
            Choose a workspace member
          </option>
          {candidates.map((member) => (
            <option key={member.id} value={member.id}>
              {member.name} · {member.email}
            </option>
          ))}
        </select>
      </label>
      <label className="grid gap-1.5 text-sm font-medium">
        Project access
        <select name="role" className={selectClass} defaultValue="viewer">
          <option value="viewer">Viewer</option>
          <option value="editor">Editor</option>
        </select>
      </label>
      <Button type="submit" variant="primary" disabled={action.busy}>
        Add member
      </Button>
      {action.error && (
        <div className="sm:col-span-3">
          <Feedback error message={action.error} />
        </div>
      )}
    </form>
  );
}

export function ProjectPeople({
  project,
  onChange,
}: {
  project: ProjectDetails;
  onChange: (message: string) => void;
}) {
  const [query, setQuery] = useState("");
  const action = useAction(projectError);
  const manage = project.access === "owner" && !project.archived_at;
  return (
    <div className="grid gap-5">
      {manage && (
        <Card className="grid gap-4 p-5">
          <div>
            <h2 className="font-semibold">Add project members</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              Choose people who already belong to this workspace.
            </p>
          </div>
          <form
            className="flex max-w-md items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              setQuery(String(new FormData(event.currentTarget).get("query")).trim());
            }}
          >
            <label className="grid w-full gap-1.5 text-sm font-medium">
              Find workspace members{" "}
              <Input name="query" type="search" maxLength={120} placeholder="Name or email" />
            </label>
            <Button type="submit">Search</Button>
          </form>
          <AddMember key={query} query={query} project={project} onChange={onChange} />
        </Card>
      )}
      <Card>
        <div className="flex items-center gap-2 border-b p-5">
          <UsersRound aria-hidden="true" className="size-4 text-primary" />
          <h2 className="font-semibold">Project members</h2>
        </div>
        {action.error && (
          <div className="p-5">
            <Feedback error message={action.error} />
          </div>
        )}
        <Table aria-label="Project members">
          <thead>
            <tr>
              <th scope="col">Member</th>
              <th scope="col">Role</th>
              {manage && <th scope="col">Access actions</th>}
            </tr>
          </thead>
          <tbody>
            {project.members.map((member) => (
              <tr key={member.membership_id}>
                <td>
                  <div className="flex items-center gap-2.5">
                    <Avatar name={member.name} />
                    <span className="min-w-0">
                      <span className="block font-medium wrap-anywhere">{member.name}</span>
                      <span className="block text-xs wrap-anywhere text-muted-foreground">
                        {member.email}
                      </span>
                    </span>
                  </div>
                </td>
                <td>
                  <Badge>{projectRoles[member.role]}</Badge>
                </td>
                {manage && (
                  <td>
                    {member.role !== "owner" && (
                      <div className="flex min-w-36 flex-wrap gap-2">
                        <form
                          className="flex flex-wrap gap-2"
                          onSubmit={(event) => {
                            event.preventDefault();
                            const role = new FormData(event.currentTarget).get(
                              "role",
                            ) as AssignableProjectRole;
                            void action.perform(async () => {
                              await projects.saveMember(
                                project.organization_id,
                                project.id,
                                member.membership_id,
                                role,
                              );
                              onChange("Project access updated.");
                            });
                          }}
                        >
                          <select
                            aria-label={`Access for ${member.name}`}
                            name="role"
                            defaultValue={member.role}
                            className={`${selectClass} w-auto`}
                          >
                            <option value="viewer">Viewer</option>
                            <option value="editor">Editor</option>
                          </select>
                          <Button type="submit" size="small" disabled={action.busy}>
                            Save access
                          </Button>
                        </form>
                        <ConfirmProjectAction
                          title="Remove project member"
                          description={`${member.name} will lose access to this project.`}
                          label="Remove member"
                          destructive
                          onConfirm={async () => {
                            await projects.removeMember(
                              project.organization_id,
                              project.id,
                              member.membership_id,
                            );
                            onChange("Project member removed.");
                          }}
                        />
                      </div>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </Table>
      </Card>
    </div>
  );
}
