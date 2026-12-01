const apiBaseUrl = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000").replace(
  /\/+$/,
  "",
);

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string | undefined,
    public readonly requestId: string | null,
  ) {
    super(`API request failed with HTTP ${status}.`);
    this.name = "ApiError";
  }
}

export class ApiConnectionError extends Error {
  constructor(
    public readonly timedOut: boolean,
    cause: unknown,
  ) {
    super(timedOut ? "The API request timed out." : "Could not connect to the API.", { cause });
    this.name = "ApiConnectionError";
  }
}

function getErrorCode(payload: unknown): string | undefined {
  if (typeof payload !== "object" || payload === null || !("error" in payload)) {
    return;
  }
  const error = payload.error;
  if (
    typeof error === "object" &&
    error !== null &&
    "code" in error &&
    typeof error.code === "string"
  ) {
    return error.code;
  }
}

export async function apiRequest<T>(
  path: `/${string}`,
  decode: (payload: unknown) => T,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  const timeout = AbortSignal.timeout(8000);
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}${path}`, {
      cache: "no-store",
      ...options,
      headers,
      signal,
    });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    if (timeout.aborted || error instanceof TypeError) {
      throw new ApiConnectionError(timeout.aborted, error);
    }
    throw error;
  }

  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      getErrorCode(payload),
      response.headers.get("X-Request-ID"),
    );
  }

  const payload: unknown = response.status === 204 ? undefined : await response.json();
  return decode(payload);
}
