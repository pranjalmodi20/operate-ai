"use client";

import { AudioLines, Plus, Upload } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";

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
import { approvalPath } from "@/lib/approvals";
import {
  meetingError,
  meetings,
  meetingStatuses,
  type Action,
  type Finding,
  type Segment,
} from "@/lib/meetings";
import { projects } from "@/lib/projects";
import { workspaces } from "@/lib/workspaces";

const field = "min-h-10 w-full rounded-lg border bg-background px-3 text-sm";
const failures: Record<string, string> = {
  transcription_failed: "The transcription service could not process this recording.",
  transcription_invalid_output: "The transcription service returned an invalid transcript.",
  transcription_source_unavailable: "The authorized recording could not be retrieved.",
  meeting_invalid_output: "The analysis did not return valid findings with verified evidence.",
  meeting_processing_interrupted: "Processing stopped before the worker could finish.",
  meeting_analysis_failed: "The analysis provider could not complete this meeting.",
};

function useTick() {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") setTick((tick) => tick + 1);
    }, 4000);
    return () => window.clearInterval(timer);
  }, []);
  return tick;
}

export function MeetingsLibrary({ initialMeeting }: { initialMeeting?: string }) {
  const { workspace } = useWorkspace();
  const tick = useTick();
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState(initialMeeting);
  const [cursor, setCursor] = useState<string>();
  const list = useLoad(
    useCallback(() => {
      void tick;
      return meetings.list(workspace.id, cursor);
    }, [workspace.id, cursor, tick]),
    meetingError,
  );
  return (
    <section className="grid gap-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Meetings</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Review transcripts, decisions, and proposed follow-up tasks.
          </p>
        </div>
        <Dialog open={creating} onOpenChange={setCreating}>
          <DialogTrigger asChild>
            <Button>
              <Plus aria-hidden="true" /> New meeting
            </Button>
          </DialogTrigger>
          {creating && (
            <CreateMeeting
              workspace={workspace.id}
              ownMembership={workspace.membership_id}
              onCreated={(id) => {
                setCreating(false);
                setSelected(id);
                list.refresh();
              }}
            />
          )}
        </Dialog>
      </header>
      {list.error && (
        <div>
          <Feedback error message={list.error} />
          <Button variant="secondary" onClick={list.reload}>
            Retry meetings
          </Button>
        </div>
      )}
      {!list.data && !list.error && <Skeleton className="h-24" aria-label="Loading meetings" />}
      {list.data && !list.error && (
        <div className="overflow-hidden rounded-xl border bg-card">
          {!list.data.items.length && (
            <div className="grid justify-items-center gap-2 p-8 text-center">
              <AudioLines className="text-primary" aria-hidden="true" />
              <h2 className="font-semibold">No meetings yet</h2>
              <p className="text-sm text-muted-foreground">
                Create a meeting to upload a transcript or an authorized recording.
              </p>
            </div>
          )}
          <ul className="divide-y" aria-label="Meetings">
            {list.data.items.map((meeting) => (
              <li key={meeting.id}>
                <button
                  type="button"
                  className="flex w-full flex-wrap items-center justify-between gap-2 px-4 py-3 text-left hover:bg-muted/60 focus-visible:outline-2 focus-visible:outline-primary"
                  onClick={() => setSelected(meeting.id)}
                >
                  <span className="text-sm font-medium wrap-anywhere">{meeting.title}</span>
                  <span className="rounded-full border px-2 py-0.5 text-xs text-muted-foreground">
                    {meetingStatuses[meeting.status]}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {(cursor || list.data.next_cursor) && (
            <div className="flex gap-2 border-t p-3">
              {cursor && (
                <Button size="small" variant="secondary" onClick={() => setCursor(undefined)}>
                  First page
                </Button>
              )}
              {list.data.next_cursor && (
                <Button
                  size="small"
                  variant="secondary"
                  onClick={() => setCursor(list.data?.next_cursor ?? undefined)}
                >
                  Next page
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
        {selected && (
          <MeetingPanel
            key={selected}
            workspace={workspace.id}
            id={selected}
            onChange={list.refresh}
          />
        )}
      </Dialog>
    </section>
  );
}

function CreateMeeting({
  workspace,
  ownMembership,
  onCreated,
}: {
  workspace: string;
  ownMembership: string;
  onCreated: (id: string) => void;
}) {
  const [title, setTitle] = useState("");
  const [project, setProject] = useState("");
  const [projectQuery, setProjectQuery] = useState("");
  const [q, setQuery] = useState("");
  const [participants, setParticipants] = useState<string[]>([]);
  const action = useAction(meetingError);
  const available = useLoad(
    useCallback(
      () =>
        projects.list(workspace, {
          q: projectQuery,
          archive: "active",
          status: "",
          priority: "",
          sort: "name_asc",
          page: 1,
        }),
      [workspace, projectQuery],
    ),
    meetingError,
  );
  const people = useLoad(
    useCallback(() => workspaces.members(workspace, q, undefined, 50), [workspace, q]),
    meetingError,
  );

  function submit(event: FormEvent) {
    event.preventDefault();
    void action.perform(async () => {
      const saved = await meetings.create(workspace, title.trim(), project || null, participants);
      onCreated(saved.id);
    });
  }

  return (
    <DialogContent className="p-5 sm:p-6">
      <DialogTitle className="pr-8 text-lg font-semibold">New meeting</DialogTitle>
      <DialogDescription className="mt-1 text-sm text-muted-foreground">
        Only you and the participants you select can see this meeting. Project meetings also require
        project access.
      </DialogDescription>
      <form className="mt-4 grid gap-3" onSubmit={submit}>
        <label className="grid gap-1 text-sm font-medium">
          Meeting title
          <Input
            required
            maxLength={120}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
        <label className="grid gap-1 text-sm font-medium">
          Find a project
          <Input
            maxLength={120}
            value={projectQuery}
            onChange={(event) => setProjectQuery(event.target.value)}
          />
        </label>
        <label className="grid gap-1 text-sm font-medium">
          Project
          <select
            className={field}
            value={project}
            onChange={(event) => setProject(event.target.value)}
          >
            <option value="">No project</option>
            {project && !available.data?.items.some((entry) => entry.id === project) && (
              <option value={project}>Selected project</option>
            )}
            {available.data?.items.map((entry) => (
              <option key={entry.id} value={entry.id}>
                {entry.name}
              </option>
            ))}
          </select>
        </label>
        {available.error && <Feedback error message={available.error} />}
        <fieldset className="grid min-w-0 gap-2">
          <legend className="mb-1 text-sm font-medium">Participants</legend>
          <Input
            aria-label="Find participants"
            placeholder="Search workspace members"
            maxLength={120}
            value={q}
            onChange={(event) => setQuery(event.target.value)}
          />
          {people.error && <Feedback error message={people.error} />}
          {!people.data && !people.error && (
            <Skeleton className="h-8" aria-label="Loading participants" />
          )}
          {people.data && !people.data.items.some((person) => person.id !== ownMembership) && (
            <p className="text-xs text-muted-foreground">No other members found.</p>
          )}
          <div className="grid max-h-28 gap-2 overflow-y-auto">
            {people.data?.items
              .filter((person) => person.id !== ownMembership)
              .map((person) => (
                <label key={person.id} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={participants.includes(person.id)}
                    disabled={participants.length >= 40 && !participants.includes(person.id)}
                    onChange={(event) =>
                      setParticipants((ids) =>
                        event.target.checked
                          ? [...ids, person.id]
                          : ids.filter((id) => id !== person.id),
                      )
                    }
                  />{" "}
                  {person.name}
                </label>
              ))}
          </div>
          {participants.length > 0 && (
            <p className="text-xs text-muted-foreground">{participants.length} selected</p>
          )}
        </fieldset>
        {action.error && <Feedback error message={action.error} />}
        <Button type="submit" disabled={action.busy || !title.trim()}>
          {action.busy ? "Creating…" : "Create meeting"}
        </Button>
      </form>
    </DialogContent>
  );
}

function MeetingPanel({
  workspace,
  id,
  onChange,
}: {
  workspace: string;
  id: string;
  onChange: () => void;
}) {
  const tick = useTick();
  const request = useLoad(
    useCallback(() => {
      void tick;
      return meetings.details(workspace, id);
    }, [workspace, id, tick]),
    meetingError,
  );
  const meeting = request.error ? undefined : request.data;
  function refresh() {
    request.refresh();
    onChange();
  }

  return (
    <DialogContent className="max-w-3xl space-y-4 p-5 sm:p-6">
      <div>
        <DialogTitle className="pr-8 text-lg font-semibold wrap-anywhere">
          {meeting?.title ?? "Meeting details"}
        </DialogTitle>
        <DialogDescription className="text-sm text-muted-foreground">
          Private transcript and meeting intelligence
        </DialogDescription>
      </div>
      {request.error && (
        <>
          <Feedback error message={request.error} />
          <Button variant="secondary" onClick={request.reload}>
            Retry details
          </Button>
        </>
      )}
      {!meeting && !request.error && <Skeleton className="h-32" aria-label="Loading meeting" />}
      {meeting && (
        <>
          <div role="status" className="rounded-lg bg-muted/60 px-3 py-2 text-sm font-medium">
            {meetingStatuses[meeting.status]}
            {meeting.error_code && (
              <p className="mt-1 font-normal text-muted-foreground">
                {failures[meeting.error_code] ?? "The meeting could not be processed."}
              </p>
            )}
          </div>
          {meeting.can_upload && <SourceUpload workspace={workspace} id={id} onSaved={refresh} />}
          {meeting.transcript && (
            <details className="rounded-lg border p-3">
              <summary className="cursor-pointer font-medium">Transcript</summary>
              <ol className="mt-3 grid max-h-64 gap-2 overflow-y-auto text-sm">
                {meeting.transcript.map((row, index) => (
                  <li key={index}>
                    <span className="mr-2 text-xs font-medium text-muted-foreground">
                      {sourceLabel(row, index + 1)}
                    </span>
                    <span className="wrap-anywhere whitespace-pre-wrap">{row.text}</span>
                  </li>
                ))}
              </ol>
            </details>
          )}
          {meeting.summary && (
            <div className="grid gap-4">
              <section>
                <h3 className="font-semibold">Meeting summary</h3>
                <p className="mt-2 text-sm wrap-anywhere whitespace-pre-wrap">
                  {meeting.summary.summary}
                </p>
              </section>
              <Findings
                title="Discussion topics"
                items={meeting.summary.topics}
                transcript={meeting.transcript}
              />
              <Findings
                title="Explicit decisions"
                items={meeting.decisions.filter((item) => item.classification === "explicit")}
                transcript={meeting.transcript}
              />
              <Findings
                title="AI-inferred interpretations"
                items={meeting.decisions.filter((item) => item.classification === "inferred")}
                transcript={meeting.transcript}
              />
              <Findings
                title="Unresolved questions"
                items={meeting.summary.unresolved_questions}
                transcript={meeting.transcript}
              />
              <Findings
                title="Identified blockers"
                items={meeting.summary.blockers}
                transcript={meeting.transcript}
              />
              <section className="grid gap-2">
                <h3 className="font-semibold">Proposed action items</h3>
                {!meeting.actions.length && (
                  <p className="text-sm text-muted-foreground">No action items found.</p>
                )}
                {!meeting.project_id && meeting.actions.length > 0 && (
                  <p className="text-sm text-muted-foreground">
                    Task approval is available for meetings linked to a project.
                  </p>
                )}
                {meeting.actions.map((action) => (
                  <ActionReview
                    key={action.id}
                    workspace={workspace}
                    meeting={id}
                    action={action}
                    permitted={meeting.can_submit}
                    transcript={meeting.transcript}
                    onSaved={refresh}
                  />
                ))}
              </section>
            </div>
          )}
        </>
      )}
    </DialogContent>
  );
}

function SourceUpload({
  workspace,
  id,
  onSaved,
}: {
  workspace: string;
  id: string;
  onSaved: () => void;
}) {
  const [file, setFile] = useState<File>();
  const [authorized, setAuthorized] = useState(false);
  const [recordingConsent, setRecordingConsent] = useState(false);
  const [progress, setProgress] = useState(0);
  const action = useAction(meetingError);
  const recording = Boolean(file && /\.(wav|mp3|m4a|webm)$/i.test(file.name));

  return (
    <form
      className="grid gap-3 rounded-lg border p-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (!file || !authorized || (recording && !recordingConsent)) return;
        setProgress(0);
        void action.perform(async () => {
          await meetings.upload(workspace, id, file, recordingConsent, setProgress);
          onSaved();
        });
      }}
    >
      <h3 className="font-semibold">Upload meeting source</h3>
      <p className="text-sm text-muted-foreground">
        TXT or Markdown transcript, or WAV, MP3, M4A, or WebM recording up to 10 MiB.
      </p>
      <label className="grid gap-1 text-sm font-medium">
        Meeting file
        <Input
          type="file"
          required
          disabled={action.busy}
          accept=".txt,.md,.wav,.mp3,.m4a,.webm"
          onChange={(event) => {
            setFile(event.target.files?.[0]);
            setAuthorized(false);
            setRecordingConsent(false);
          }}
        />
      </label>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          className="mt-1"
          checked={authorized}
          onChange={(event) => setAuthorized(event.target.checked)}
        />{" "}
        I’m authorized to share this source with the selected participants and the configured AI
        provider for processing.
      </label>
      {recording && (
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-1"
            checked={recordingConsent}
            onChange={(event) => setRecordingConsent(event.target.checked)}
          />{" "}
          All recorded participants gave the required consent to record and process this meeting.
        </label>
      )}
      {action.busy && (
        <div className="grid gap-1 text-sm" role="status">
          Uploading {progress}%
          <progress
            className="w-full accent-primary"
            aria-label="Upload progress"
            max={100}
            value={progress}
          />
        </div>
      )}
      {action.error && <Feedback error message={action.error} />}
      <Button
        className="w-fit"
        type="submit"
        disabled={!file || !authorized || (recording && !recordingConsent) || action.busy}
      >
        <Upload aria-hidden="true" /> Upload and process
      </Button>
    </form>
  );
}

function sourceLabel(row: Segment | undefined, number: number) {
  if (row?.start_ms === undefined || row.start_ms === null) return `Segment ${number}`;
  const seconds = Math.floor(row.start_ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}
function Quote({
  evidence,
  transcript,
}: {
  evidence: Finding["evidence"];
  transcript: Segment[] | null;
}) {
  return (
    <blockquote className="mt-1 border-l-2 pl-2 text-xs break-words text-muted-foreground">
      <span className="mr-2 font-medium">
        {sourceLabel(transcript?.[evidence.segment - 1], evidence.segment)}
      </span>
      “{evidence.quote}”
    </blockquote>
  );
}
function Findings({
  title,
  items,
  transcript,
}: {
  title: string;
  items: Finding[];
  transcript: Segment[] | null;
}) {
  return (
    <section>
      <h3 className="font-semibold">{title}</h3>
      {items.length ? (
        <ul className="mt-1 grid gap-2">
          {items.map((finding, index) => (
            <li key={index} className="text-sm wrap-anywhere">
              {finding.text}
              <Quote evidence={finding.evidence} transcript={transcript} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-1 text-sm text-muted-foreground">None identified.</p>
      )}
    </section>
  );
}

function ActionReview({
  workspace,
  meeting,
  action,
  permitted,
  transcript,
  onSaved,
}: {
  workspace: string;
  meeting: string;
  action: Action;
  permitted: boolean;
  transcript: Segment[] | null;
  onSaved: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(action.title);
  const [description, setDescription] = useState(action.description);
  const [share, setShare] = useState(false);
  const [approval, setApproval] = useState<string>();
  const submit = useAction(meetingError);
  const approvalId = approval ?? action.approval_id;
  return (
    <article className="grid gap-2 rounded-lg border p-3">
      <h4 className="text-sm font-semibold wrap-anywhere">{action.title}</h4>
      <p className="text-sm wrap-anywhere">{action.description}</p>
      {(action.suggested_owner || action.suggested_deadline) && (
        <p className="text-xs text-muted-foreground">
          {action.suggested_owner && <>Suggested owner: {action.suggested_owner}. </>}
          {action.suggested_deadline && <>Suggested deadline: {action.suggested_deadline}.</>}
        </p>
      )}
      <Quote evidence={action.evidence} transcript={transcript} />
      {approvalId && (
        <Link
          className="w-fit text-sm font-medium text-primary underline"
          href={approvalPath(workspace, approvalId)}
        >
          Open approval request
        </Link>
      )}
      {permitted && !approvalId && !editing && (
        <Button className="w-fit" size="small" variant="secondary" onClick={() => setEditing(true)}>
          Review proposed task
        </Button>
      )}
      {permitted && !approvalId && editing && (
        <form
          className="grid gap-2 border-t pt-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (!share || submit.busy) return;
            void submit.perform(async () => {
              const result = await meetings.submit(
                workspace,
                meeting,
                action.id,
                title,
                description,
              );
              setApproval(result.approval_id);
              setEditing(false);
              onSaved();
            });
          }}
        >
          <label className="grid gap-1 text-sm font-medium">
            Task title
            <Input
              required
              maxLength={120}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </label>
          <label className="grid gap-1 text-sm font-medium">
            Task description
            <textarea
              className={field}
              required
              maxLength={500}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          </label>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              className="mt-1"
              checked={share}
              onChange={(event) => setShare(event.target.checked)}
            />{" "}
            Share this title and description with authorized project reviewers.
          </label>
          {submit.error && <Feedback error message={submit.error} />}
          <div className="flex flex-wrap gap-2">
            <Button
              type="submit"
              size="small"
              disabled={!share || !title.trim() || !description.trim() || submit.busy}
            >
              Send for approval
            </Button>
            <Button type="button" size="small" variant="ghost" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </article>
  );
}
