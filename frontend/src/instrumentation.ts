import type { Instrumentation } from "next";

export const onRequestError: Instrumentation.onRequestError = (_error, _request, context) => {
  // Log only framework-supplied route templates. Raw paths can contain private identifiers.
  console.error(
    JSON.stringify({
      timestamp: new Date().toISOString(),
      level: "ERROR",
      event: "frontend_request_failed",
      route: context.routePath,
    }),
  );
};
