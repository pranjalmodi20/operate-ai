"use client";

import Link from "next/link";
import { useCallback, useState } from "react";

import { Feedback } from "@/components/auth/fields";
import {
  Evidence,
  LoadState,
  NoItems,
  Pages,
  SeverityBadge,
  stamp,
} from "@/components/monitoring/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useAction, useLoad } from "@/components/workspaces/requests";
import { useWorkspace } from "@/components/workspaces/workspace-shell";
import { insightsPath } from "@/lib/intelligence";
import { monitoring, type Notice, type Period, type Report } from "@/lib/monitoring";
import { formatProjectDate } from "@/lib/projects";
import { workspacePath } from "@/lib/workspace-navigation";

const periodLabels = { daily: "Daily brief", weekly: "Weekly reports" };

function ReportCard({ workspace, report }: { workspace: string; report: Report }) {
  const { content } = report;
  return (
    <Card className="grid gap-4 p-4 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold">{report.project_name}</h2>
          <p className="text-xs text-muted-foreground">
            {formatProjectDate(report.period_start)}
            {report.kind === "weekly" && ` – ${formatProjectDate(report.period_end)}`} ·{" "}
            {content.timezone}
          </p>
          <p className="text-xs text-muted-foreground">
            Generated <time dateTime={report.created_at}>{stamp(report.created_at)}</time>
          </p>
        </div>
        <SeverityBadge severity={content.severity} />
      </div>
      <p className="text-sm">{content.summary}</p>
      <dl className="grid grid-cols-2 gap-3 rounded-xl bg-muted/50 p-3 text-sm lg:grid-cols-4">
        {[
          ["Progress", `${content.metrics.progress}%`],
          [
            "Progress change",
            content.progress_delta === null
              ? "No baseline"
              : `${content.progress_delta > 0 ? "+" : ""}${content.progress_delta} pp`,
          ],
          [
            "Milestones complete",
            `${content.metrics.milestones_completed} / ${content.metrics.milestones_total}`,
          ],
          [
            "Forecast finish",
            content.metrics.estimated_completion_date
              ? formatProjectDate(content.metrics.estimated_completion_date)
              : "—",
          ],
        ].map(([name, value]) => (
          <div key={name}>
            <dt className="text-xs text-muted-foreground">{name}</dt>
            <dd className="font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      {content.recommendation && (
        <p className="text-sm font-medium">Suggested focus · {content.recommendation}</p>
      )}
      {content.highlights.length > 0 && (
        <details className="rounded-xl border p-3">
          <summary className="cursor-pointer text-sm font-medium">
            Supporting evidence ({content.highlights.length})
          </summary>
          <ul className="mt-2 divide-y">
            {content.highlights.map((item, index) => (
              <li key={item.code + index} className="grid gap-2 py-3">
                <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
                  {item.title} <SeverityBadge severity={item.severity} />
                </div>
                <Evidence item={item} workspace={workspace} project={report.project_id} />
              </li>
            ))}
          </ul>
        </details>
      )}
      <Link
        className="w-fit text-sm font-medium text-primary hover:underline"
        href={insightsPath(workspace, report.project_id)}
      >
        View project insights
      </Link>
    </Card>
  );
}

export function WorkspaceReports({
  initialKind,
  initialReport,
}: {
  initialKind: Period;
  initialReport?: string;
}) {
  const { workspace } = useWorkspace();
  const [kind, setKind] = useState<Period>(initialKind);
  const [report, setReport] = useState(initialReport);
  const [page, setPage] = useState(1);
  const request = useLoad(
    useCallback(
      () => monitoring.reports(workspace.id, page, kind, report),
      [workspace.id, page, kind, report],
    ),
  );
  return (
    <div className="grid gap-4">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight">Reports</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Scheduled project summaries, grounded in workspace data.
        </p>
      </header>
      <div className="flex flex-wrap gap-2">
        {(["daily", "weekly"] as const).map((period) => (
          <Button
            key={period}
            variant={kind === period ? "primary" : "secondary"}
            aria-pressed={kind === period}
            onClick={() => {
              if (kind !== period || report) {
                setKind(period);
                setReport(undefined);
                setPage(1);
                request.reload();
              }
            }}
          >
            {periodLabels[period]}
          </Button>
        ))}
        <Button onClick={request.refresh}>Refresh reports</Button>
      </div>
      <LoadState request={request} title="project reports" />
      {request.data?.items.length === 0 && (
        <NoItems
          title={report ? "Report unavailable" : "No project reports yet"}
          description={
            report
              ? "This report may be missing or outside your current project access."
              : "Enable scheduled reporting for a project from AI Insights."
          }
        />
      )}
      {request.data?.items.map((row) => (
        <ReportCard key={row.id} workspace={workspace.id} report={row} />
      ))}
      <Pages
        page={page}
        more={!!request.data?.has_more}
        setPage={(value) => {
          setPage(value);
          request.reload();
        }}
      />
    </div>
  );
}

function noticePath(workspace: string, item: Notice) {
  return item.kind === "daily" || item.kind === "weekly"
    ? `${workspacePath(workspace, "reports")}?kind=${item.kind}&report=${encodeURIComponent(item.subject_id)}`
    : `${insightsPath(workspace, item.project_id)}&insight=${encodeURIComponent(item.subject_id)}#monitoring-feed`;
}

export function NotificationCenter() {
  const { workspace } = useWorkspace();
  const [page, setPage] = useState(1);
  const request = useLoad(
    useCallback(() => monitoring.inbox(workspace.id, page), [workspace.id, page]),
  );
  const action = useAction();
  return (
    <div className="grid gap-4">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight">Notification center</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Risk alerts, daily briefs, and weekly reports for your projects.
        </p>
      </header>
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={request.refresh}>Refresh notifications</Button>
        {request.data && <Badge>{request.data.unread} unread</Badge>}
      </div>
      <LoadState request={request} title="project notifications" />
      {action.error && <Feedback error message={action.error} />}
      {request.data?.items.length === 0 && (
        <NoItems
          title="No project notifications"
          description="Project updates will appear here when a monitoring audience is configured and new findings are delivered."
        />
      )}
      {request.data?.items.map((item) => (
        <Card key={item.id} className="flex flex-wrap items-center justify-between gap-3 p-4">
          <div className="grid min-w-0 gap-1">
            <Link
              href={noticePath(workspace.id, item)}
              className="wrap-anywhere font-semibold text-primary hover:underline"
            >
              {item.title}
            </Link>
            <p className="text-xs text-muted-foreground">
              {item.project_name} · <time dateTime={item.created_at}>{stamp(item.created_at)}</time>
            </p>
          </div>
          {item.read_at ? (
            <Badge>Read</Badge>
          ) : (
            <Button
              size="small"
              disabled={action.busy}
              onClick={() =>
                void action.perform(async () => {
                  await monitoring.markRead(workspace.id, item.id);
                  request.refresh();
                })
              }
            >
              Mark as read
            </Button>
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
    </div>
  );
}
