const developmentApiUrl = process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "";
const apiBaseUrl = (process.env.NEXT_PUBLIC_API_BASE_URL ?? developmentApiUrl).replace(/\/+$/, "");

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string | undefined,
    public readonly requestId: string | null,
    public readonly detail?: string,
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

type ApiOptions = RequestInit & { timeoutMs?: number };

export function errorFields(payload: unknown) {
  if (typeof payload !== "object" || payload === null || !("error" in payload)) return {};
  const error = payload.error;
  if (typeof error !== "object" || error === null) return {};
  return {
    code: "code" in error && typeof error.code === "string" ? error.code : undefined,
    detail: "message" in error && typeof error.message === "string" ? error.message : undefined,
  };
}

export async function apiResponse(
  path: `/${string}`,
  { timeoutMs = 8000, ...options }: ApiOptions = {},
): Promise<Response> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  const timeout = AbortSignal.timeout(timeoutMs);
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
  let response: Response;
  try {
    response = await fetch(apiUrl(path), {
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
    const error = errorFields(payload);
    throw new ApiError(
      response.status,
      error.code,
      response.headers.get("X-Request-ID"),
      error.detail,
    );
  }

  return response;
}

export async function apiRequest<T>(
  path: `/${string}`,
  decode: (payload: unknown) => T,
  options: ApiOptions = {},
): Promise<T> {
  const response = await apiResponse(path, options);
  const payload: unknown = response.status === 204 ? undefined : await response.json();
  return decode(payload);
}

export function apiUrl(path: `/${string}`) {
  return `${apiBaseUrl}${path}`;
}

export function websocketUrl(path: `/${string}`) {
  const url = new URL(apiUrl(path), window.location.origin);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.href;
}
