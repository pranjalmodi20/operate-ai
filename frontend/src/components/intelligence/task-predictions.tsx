"use client";

import Link from "next/link";
import { useCallback, useState } from "react";

import { LoadState, NoItems, Pages, stamp } from "@/components/monitoring/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useLoad } from "@/components/workspaces/requests";
import { intelligenceError } from "@/lib/intelligence";
import { projectPredictions } from "@/lib/predictions";
import { taskLink } from "@/lib/tasks";

const percentage = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });
const ruleLabels: Record<string, string> = {
  dependency_blocked: "This task is part of a dependency with an unfinished prerequisite.",
  negative_slack: "The current schedule puts this task past its deadline.",
  task_overdue: "This task is overdue.",
  tight_slack: "The schedule leaves little time for delays.",
};

export function TaskPredictions({ workspace, project }: { workspace: string; project: string }) {
  const [page, setPage] = useState(1);
  const request = useLoad(
    useCallback(() => projectPredictions(workspace, project, page), [workspace, project, page]),
    intelligenceError,
  );
  const data = request.data;
  return (
    <section className="grid min-w-0 gap-3" aria-labelledby="task-delay-heading">
      <Card className="grid gap-3 p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="task-delay-heading" className="text-xl font-semibold">
              Task delay predictions
            </h2>
            {data && (
              <p className="text-sm text-muted-foreground">
                {data.source === "rules"
                  ? "Rule-based signals are active while this workspace has no approved predictive model."
                  : "Estimated probability of missing the task’s current deadline."}
              </p>
            )}
          </div>
          <Button size="small" onClick={request.refresh}>
            Refresh predictions
          </Button>
        </div>
        <LoadState request={request} title="task delay predictions" />
        {data && !request.error && (
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <span>Open tasks due within {data.horizon_days} calendar days</span>
            <time dateTime={data.prediction_timestamp}>
              Calculated {stamp(data.prediction_timestamp)}
            </time>
            {data.model_version && (
              <span title={data.model_version}>Model {data.model_version.slice(0, 12)}</span>
            )}
          </div>
        )}
      </Card>
      {data?.items.length === 0 && !request.error && (
        <NoItems
          title="No eligible tasks"
          description="Open tasks with a deadline in the prediction window will appear here."
        />
      )}
      {!!data?.items.length && !request.error && (
        <ul className="grid gap-2" aria-label="Task delay estimates">
          {data.items.map((item) => (
            <li key={item.task_id}>
              <Card className="grid gap-2 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Link
                    href={taskLink(workspace, project, item.task_id)}
                    className="min-w-0 wrap-anywhere text-sm font-semibold text-primary hover:underline"
                  >
                    {item.title}
                  </Link>
                  {item.delay_probability === null ? (
                    <Badge variant={item.rule_flag ? "destructive" : "secondary"}>
                      {item.rule_flag ? "Rule flagged" : "No rule flag"}
                    </Badge>
                  ) : (
                    <Badge>{percentage.format(item.delay_probability)} estimated delay risk</Badge>
                  )}
                </div>
                {item.rule_reasons?.length > 0 && (
                  <ul
                    className="list-inside list-disc text-sm text-muted-foreground"
                    aria-label="Schedule risk signals"
                  >
                    {item.rule_reasons.map((reason) => (
                      <li key={reason}>{ruleLabels[reason]}</li>
                    ))}
                  </ul>
                )}
                {item.explanations.length > 0 && (
                  <details className="text-sm">
                    <summary className="cursor-pointer font-medium">
                      What influenced this estimate
                    </summary>
                    <p className="mt-2 text-xs text-muted-foreground">
                      Each factor is compared with a representative training value.
                    </p>
                    <ul className="mt-2 grid gap-1">
                      {item.explanations.map((factor) => (
                        <li key={factor.feature} className="wrap-anywhere">
                          {factor.label} · {factor.value} compared with {factor.reference_value} ·{" "}
                          {factor.probability_difference > 0 ? "+" : "−"}
                          {Math.abs(factor.probability_difference * 100).toFixed(1)} percentage
                          points
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </Card>
            </li>
          ))}
        </ul>
      )}
      {data && !request.error && (
        <Pages
          page={page}
          more={data.has_more}
          setPage={(value) => {
            setPage(value);
            request.reload();
          }}
        />
      )}
    </section>
  );
}
