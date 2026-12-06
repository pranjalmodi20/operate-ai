import { ApiError } from "@/lib/api";
import { fileMutation } from "@/lib/auth";
import { endpoint, read, workspaceError, write } from "@/lib/workspaces";

export const meetingStatuses = {
  awaiting_upload: "Awaiting source",
  queued: "Queued",
  transcribing: "Transcribing recording",
  analyzing: "Analyzing transcript",
  ready: "Ready for review",
  failed: "Processing failed",
} as const;

export type Meeting = {
  id: string;
  title: string;
  project_id: string | null;
  created_at: string;
  source: "audio" | "transcript" | null;
  status: keyof typeof meetingStatuses;
  error_code: string | null;
};
type Evidence = { segment: number; quote: string };
export type Finding = { text: string; evidence: Evidence };
export type Action = {
  id: string;
  title: string;
  description: string;
  evidence: Evidence;
  approval_id: string | null;
  suggested_owner: string | null;
  suggested_deadline: string | null;
};
export type Segment = { text: string; start_ms: number | null; end_ms: number | null };
export type MeetingDetails = Meeting & {
  can_upload: boolean;
  can_submit: boolean;
  transcript: Segment[] | null;
  summary: {
    summary: string;
    topics: Finding[];
    blockers: Finding[];
    unresolved_questions: Finding[];
  } | null;
  decisions: (Finding & { classification: "explicit" | "inferred" })[];
  actions: Action[];
};

function collection(workspace: string) {
  return `${endpoint(workspace)}/meetings` as const;
}
function item(workspace: string, meeting: string) {
  return `${collection(workspace)}/${encodeURIComponent(meeting)}` as const;
}
export function meetingError(error: unknown) {
  return error instanceof ApiError && error.detail ? error.detail : workspaceError(error);
}

export const meetings = {
  list: (workspace: string, cursor?: string) =>
    read<{ items: Meeting[]; next_cursor: string | null }>(
      `${collection(workspace)}${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`,
    ),
  create: (
    workspace: string,
    title: string,
    project_id: string | null,
    participant_ids: string[],
  ) => write<Meeting>(collection(workspace), { title, project_id, participant_ids }),
  details: (workspace: string, meeting: string) => read<MeetingDetails>(item(workspace, meeting)),
  upload: (
    workspace: string,
    meeting: string,
    file: File,
    recordingConsent: boolean,
    progress: (value: number) => void,
  ) => {
    const query = new URLSearchParams({
      filename: file.name,
      processing_consent: "true",
      recording_consent: String(recordingConsent),
    });
    return fileMutation<{ status: "queued" }>(
      `${item(workspace, meeting)}/source?${query}`,
      file,
      progress,
    );
  },
  submit: (
    workspace: string,
    meeting: string,
    action: string,
    title: string,
    description: string,
  ) =>
    write<{ approval_id: string }>(
      `${item(workspace, meeting)}/actions/${encodeURIComponent(action)}/submit`,
      {
        title,
        description,
        share_with_project_reviewers: true,
      },
    ),
};
