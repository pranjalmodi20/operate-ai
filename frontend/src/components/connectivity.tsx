"use client";

import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiError, apiRequest } from "@/lib/api";

const checks = [
  { service: "api", name: "Backend API", path: "/api/v1/health" },
  { service: "database", name: "PostgreSQL", path: "/api/v1/health/db" },
  { service: "background", name: "Background processing", path: "/api/v1/health/background" },
] as const;

type HealthCheck = (typeof checks)[number];
type CheckResult =
  | { state: "loading" }
  | { state: "connected" }
  | { state: "failed"; description: string }
  | { state: "unknown" };

const initialResults: Record<HealthCheck["service"], CheckResult> = {
  api: { state: "loading" },
  database: { state: "loading" },
  background: { state: "loading" },
};

const labels = {
  loading: "Checking",
  connected: "Connected",
  failed: "Unavailable",
  unknown: "Unknown",
};

function verifyHealthResponse(payload: unknown, expected: HealthCheck["service"]) {
  if (expected === "background") {
    if (
      typeof payload === "object" &&
      payload !== null &&
      "redis" in payload &&
      payload.redis === "ok" &&
      "scheduled_worker" in payload &&
      payload.scheduled_worker === "ok"
    )
      return;
    throw new Error("Unexpected background health response.");
  }
  if (
    typeof payload !== "object" ||
    payload === null ||
    !("service" in payload) ||
    payload.service !== expected ||
    !("status" in payload) ||
    payload.status !== "ok"
  ) {
    throw new Error("Unexpected health check response.");
  }
}

async function runCheck(check: HealthCheck, signal: AbortSignal): Promise<CheckResult> {
  try {
    await apiRequest(check.path, (payload) => verifyHealthResponse(payload, check.service), {
      signal,
    });
    return { state: "connected" };
  } catch (error) {
    if (check.service === "api") {
      return {
        state: "failed",
        description: "The browser did not receive a successful API health response.",
      };
    }
    if (
      error instanceof ApiError &&
      error.status === 503 &&
      error.code === "database_unavailable"
    ) {
      return { state: "failed", description: "The API could not query PostgreSQL." };
    }
    if (check.service === "background" && error instanceof ApiError && error.status === 503) {
      return {
        state: "failed",
        description: "Redis is unavailable or no recent scheduled job reached a worker.",
      };
    }
    return { state: "unknown" };
  }
}

function describe(check: HealthCheck, result: CheckResult) {
  switch (result.state) {
    case "loading":
      return "Waiting for the health check.";
    case "connected":
      if (check.service === "background") return "A scheduled job recently reached a worker.";
      return check.service === "api"
        ? "The API responded successfully."
        : "The API ran a query against PostgreSQL.";
    case "failed":
      return result.description;
    case "unknown":
      return check.service === "background"
        ? "The browser could not verify background processing."
        : "The browser could not verify the database connection.";
  }
}

export function Connectivity() {
  const [attempt, setAttempt] = useState(0);
  const [results, setResults] = useState(initialResults);
  const checking = checks.some((check) => results[check.service].state === "loading");

  useEffect(() => {
    const controller = new AbortController();

    for (const check of checks) {
      void runCheck(check, controller.signal).then((result) => {
        if (!controller.signal.aborted) {
          setResults((previous) => ({ ...previous, [check.service]: result }));
        }
      });
    }

    return () => controller.abort();
  }, [attempt]);

  function refresh() {
    setResults(initialResults);
    setAttempt((previous) => previous + 1);
  }

  return (
    <section aria-label="Service status" className="mt-8 max-w-2xl">
      <div className="rounded-xl border bg-card text-card-foreground" aria-live="polite">
        <ul className="divide-y divide-border">
          {checks.map((check) => {
            const result = results[check.service];
            const variant =
              result.state === "connected"
                ? "success"
                : result.state === "failed"
                  ? "destructive"
                  : "secondary";
            return (
              <li
                key={check.service}
                className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-5 py-5 sm:px-6"
              >
                <div>
                  <h2 className="text-sm font-semibold">{check.name}</h2>
                  <p className="mt-1 text-sm text-muted-foreground">{describe(check, result)}</p>
                </div>
                <Badge variant={variant}>
                  <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
                  {labels[result.state]}
                </Badge>
              </li>
            );
          })}
        </ul>
      </div>
      <Button className="mt-5" onClick={refresh} aria-disabled={checking} disabled={checking}>
        Refresh status
      </Button>
    </section>
  );
}
