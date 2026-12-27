"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useState } from "react";

import { Feedback, Field, Submit } from "@/components/auth/fields";
import { Button } from "@/components/ui/button";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import { type AssignableRole, type Member, roleName, workspaces } from "@/lib/workspaces";

const panel = "min-w-0 rounded-xl border bg-card p-5 sm:p-6";
const selectClass =
  "rounded-md border bg-background px-3 py-2 focus-visible:outline-2 focus-visible:outline-ring";

function InviteForm({ reviewer = false }: { reviewer?: boolean }) {
  const { workspace } = useWorkspace();
  const action = useAction();
  const [created, setCreated] = useState(false);

  function invite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const email = String(fields.get("email"));
    const role = fields.get("role") === "manager" ? "manager" : "member";
    setCreated(false);
    void action.perform(async () => {
      await workspaces.invite(workspace.id, email, role);
      form.reset();
      setCreated(true);
    });
  }

  return (
    <section className={panel} aria-labelledby="invite-title">
      <h2 id="invite-title" className="text-lg font-semibold">
        {reviewer ? "Invite a plan reviewer" : "Invite members"}
      </h2>
      <p className="mt-2 text-sm text-muted-foreground">
        {reviewer
          ? "A Manager can review a new-project plan after accepting the invitation."
          : "Invitees join with the email address you enter."}
      </p>
      <form onSubmit={invite} className="mt-4 grid gap-4">
        <Field label="Invite email" name="email" type="email" maxLength={254} required />
        {workspace.role === "owner" && (
          <label className="grid gap-2 text-sm">
            Invitation role
            <select
              className={selectClass}
              name="role"
              defaultValue={reviewer ? "manager" : "member"}
            >
              <option value="member">Member</option>
              <option value="manager">Manager</option>
            </select>
          </label>
        )}
        {action.error && <Feedback message={action.error} error />}
        {created && (
          <Feedback message="Invitation created. The recipient can join using the link in their email." />
        )}
        <Submit pending={action.busy}>Create invitation</Submit>
      </form>
    </section>
  );
}

function OwnWorkspaceProfile() {
  const { workspace } = useWorkspace();
  const id = workspace.id;
  const memberId = workspace.membership_id;
  const load = useCallback(() => workspaces.member(id, memberId), [id, memberId]);
  const request = useLoad(load);
  const action = useAction();
  const [saved, setSaved] = useState(false);

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const skills = String(fields.get("skills"))
      .split(",")
      .map((skill) => skill.trim())
      .filter(Boolean);
    const hours = String(fields.get("hours")).trim();
    setSaved(false);
    void action.perform(async () => {
      await workspaces.updateProfile(id, memberId, skills, hours ? Number(hours) : null);
      setSaved(true);
    });
  }

  return (
    <section className={panel} aria-labelledby="member-profile-title">
      <h2 id="member-profile-title" className="text-lg font-semibold">
        Your workspace profile
      </h2>
      {request.error ? (
        <div className="mt-4 grid justify-items-start gap-3">
          <Feedback message={request.error} error />
          <Button onClick={request.reload}>Try again</Button>
        </div>
      ) : request.data ? (
        <form className="mt-4 grid gap-4" onSubmit={save}>
          <Field
            label="Skills (comma-separated)"
            name="skills"
            maxLength={1240}
            defaultValue={request.data.skills.join(", ")}
          />
          <Field
            label="Available hours per week"
            name="hours"
            type="number"
            min={0}
            max={168}
            step={1}
            defaultValue={request.data.weekly_hours ?? ""}
          />
          {action.error && <Feedback message={action.error} error />}
          {saved && <Feedback message="Workspace profile saved." />}
          <Submit pending={action.busy}>Save skills and availability</Submit>
        </form>
      ) : (
        <p className="mt-4 text-sm text-muted-foreground" role="status">
          Loading profile…
        </p>
      )}
    </section>
  );
}

function MemberInformation({
  memberId,
  showName = false,
}: {
  memberId: string;
  showName?: boolean;
}) {
  const { workspace } = useWorkspace();
  const id = workspace.id;
  const load = useCallback(() => workspaces.member(id, memberId), [id, memberId]);
  const request = useLoad(load);
  if (request.error) {
    return (
      <div className="grid gap-2">
        <Feedback message={request.error} error />
        <Button onClick={request.reload}>Retry details</Button>
      </div>
    );
  }
  if (!request.data)
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading member details…
      </p>
    );
  return (
    <dl className="grid gap-3 rounded-md border bg-background p-3 text-sm">
      {showName && (
        <div>
          <dt className="sr-only">Member</dt>
          <dd className="font-semibold wrap-anywhere">{request.data.name}</dd>
          <dd className="text-muted-foreground wrap-anywhere">{request.data.email}</dd>
        </div>
      )}
      <div>
        <dt className="text-muted-foreground">Skills</dt>
        <dd className="break-words">{request.data.skills.join(", ") || "No skills listed"}</dd>
      </div>
      <div>
        <dt className="text-muted-foreground">Weekly availability</dt>
        <dd>
          {request.data.weekly_hours === null
            ? "Not specified"
            : `${request.data.weekly_hours} hours`}
        </dd>
      </div>
    </dl>
  );
}

function MemberRow({ member, onChange }: { member: Member; onChange: () => void }) {
  const { workspace, memberRemoved } = useWorkspace();
  const action = useAction();
  const [details, setDetails] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const canChangeRole = workspace.role === "owner" && member.role !== "owner";
  const canRemove =
    member.role !== "owner" &&
    (workspace.role === "owner" || (workspace.role === "manager" && member.role === "member"));

  function saveRole(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const role = new FormData(event.currentTarget).get("role") as AssignableRole;
    void action.perform(async () => {
      await workspaces.updateRole(workspace.id, member.id, role);
      onChange();
    });
  }

  function remove() {
    void action.perform(async () => {
      await workspaces.remove(workspace.id, member.id);
      memberRemoved();
      onChange();
    });
  }

  return (
    <li className="grid gap-3 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="break-words font-medium">{member.name}</p>
          <p className="text-sm break-words text-muted-foreground">{member.email}</p>
        </div>
        <span className="rounded-md border px-2 py-1 text-xs">{roleName[member.role]}</span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button aria-expanded={details} onClick={() => setDetails((value) => !value)}>
          {details ? "Hide details" : "View details"}
        </Button>
        {canChangeRole && (
          <form onSubmit={saveRole} className="flex flex-wrap gap-2">
            <select
              aria-label={`Role for ${member.name}`}
              name="role"
              defaultValue={member.role}
              className={selectClass}
              disabled={action.busy}
            >
              <option value="member">Member</option>
              <option value="manager">Manager</option>
            </select>
            <Button type="submit" disabled={action.busy}>
              Save role
            </Button>
          </form>
        )}
        {canRemove && !confirm && (
          <Button disabled={action.busy} onClick={() => setConfirm(true)}>
            Remove
          </Button>
        )}
      </div>
      {confirm && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm">Remove {member.name} from this workspace?</span>
          <Button disabled={action.busy} onClick={remove}>
            Confirm removal
          </Button>
          <Button disabled={action.busy} onClick={() => setConfirm(false)}>
            Cancel
          </Button>
        </div>
      )}
      {action.error && <Feedback message={action.error} error />}
      {details && <MemberInformation memberId={member.id} />}
    </li>
  );
}

function DirectoryResults({ query }: { query: string }) {
  const { workspace } = useWorkspace();
  const id = workspace.id;
  const load = useCallback(() => workspaces.members(id, query), [id, query]);
  const request = useLoad(load);
  const action = useAction();
  const [additional, setAdditional] = useState<{ items: Member[]; next_cursor: string | null }>();
  const [updated, setUpdated] = useState(false);

  if (request.error)
    return (
      <div className="mt-4 grid justify-items-start gap-3">
        <Feedback message={request.error} error />
        <Button onClick={request.reload}>Try again</Button>
      </div>
    );
  if (!request.data)
    return (
      <p role="status" className="mt-4 text-sm text-muted-foreground">
        Loading members…
      </p>
    );
  const rows = [...request.data.items, ...(additional?.items ?? [])];
  const cursor = additional ? additional.next_cursor : request.data.next_cursor;
  return (
    <div className="mt-4">
      {updated && <Feedback message="Team membership updated." />}
      {rows.length ? (
        <ul className="divide-y divide-border">
          {rows.map((member) => (
            <MemberRow
              key={member.id}
              member={member}
              onChange={() => {
                setAdditional(undefined);
                setUpdated(true);
                request.reload();
              }}
            />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No members match your search.</p>
      )}
      {action.error && <Feedback message={action.error} error />}
      {cursor && (
        <Button
          disabled={action.busy}
          onClick={() =>
            void action.perform(async () => {
              const next = await workspaces.members(id, query, cursor);
              setAdditional((previous) => ({
                items: [...(previous?.items ?? []), ...next.items],
                next_cursor: next.next_cursor,
              }));
            })
          }
        >
          Load more members
        </Button>
      )}
    </div>
  );
}

export function WorkspaceTeam({
  onboarding,
  selectedMember,
  inviteReviewer,
}: {
  onboarding: boolean;
  selectedMember?: string;
  inviteReviewer?: boolean;
}) {
  const { workspace } = useWorkspace();
  const [query, setQuery] = useState("");
  return (
    <>
      <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Team members</h1>
      {selectedMember && (
        <section className={`mt-5 max-w-xl ${panel}`} aria-labelledby="selected-member-title">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h2 id="selected-member-title" className="font-semibold">
              Member details
            </h2>
            <Link
              href={`/workspaces/${workspace.id}/team`}
              className="rounded text-sm text-accent-foreground hover:underline"
            >
              Clear selection
            </Link>
          </div>
          <MemberInformation memberId={selectedMember} showName />
        </section>
      )}
      {onboarding && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-4 rounded-lg border bg-card p-4">
          <p className="text-sm text-muted-foreground">
            Your workspace is ready. Invite your team or continue to the dashboard.
          </p>
          <Link
            href={`/workspaces/${workspace.id}`}
            className="text-sm font-medium text-primary hover:underline"
          >
            Continue to dashboard
          </Link>
        </div>
      )}
      {inviteReviewer && workspace.role === "owner" && (
        <div className="mt-6 max-w-xl">
          <InviteForm reviewer />
        </div>
      )}
      <div className="mt-6 grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(17rem,0.65fr)]">
        <section className={panel} aria-labelledby="directory-title">
          <h2 id="directory-title" className="text-lg font-semibold">
            Member directory
          </h2>
          <form
            className="mt-4 flex flex-wrap items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              setQuery(String(new FormData(event.currentTarget).get("query")).trim());
            }}
          >
            <div className="min-w-0 flex-1">
              <Field
                label="Find members"
                name="query"
                type="search"
                maxLength={120}
                placeholder="Name or email"
              />
            </div>
            <Button type="submit">Search</Button>
          </form>
          <DirectoryResults key={query} query={query} />
        </section>
        <div className="grid gap-5">
          {workspace.role !== "member" && !(inviteReviewer && workspace.role === "owner") && (
            <InviteForm />
          )}
          <OwnWorkspaceProfile />
        </div>
      </div>
    </>
  );
}
