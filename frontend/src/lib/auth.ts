import { ApiConnectionError, ApiError, apiRequest, apiUrl, errorFields } from "@/lib/api";

export type Profile = {
  id: string;
  name: string;
  email: string;
  status: "active" | "disabled";
  email_verified_at: string | null;
  created_at: string;
  updated_at: string;
};

function profile(payload: unknown): Profile {
  if (
    typeof payload !== "object" ||
    payload === null ||
    !("id" in payload) ||
    typeof payload.id !== "string" ||
    !("name" in payload) ||
    typeof payload.name !== "string" ||
    !("email" in payload) ||
    typeof payload.email !== "string" ||
    !("status" in payload) ||
    (payload.status !== "active" && payload.status !== "disabled") ||
    !("email_verified_at" in payload) ||
    (payload.email_verified_at !== null && typeof payload.email_verified_at !== "string") ||
    !("created_at" in payload) ||
    typeof payload.created_at !== "string" ||
    !("updated_at" in payload) ||
    typeof payload.updated_at !== "string"
  ) {
    throw new Error("Unexpected profile response.");
  }
  return payload as Profile;
}

export function requestCsrfToken() {
  return apiRequest(
    "/api/v1/auth/csrf",
    (payload) => {
      if (
        typeof payload !== "object" ||
        payload === null ||
        !("csrf_token" in payload) ||
        typeof payload.csrf_token !== "string"
      ) {
        throw new Error("Unexpected CSRF response.");
      }
      return payload.csrf_token;
    },
    { credentials: "include" },
  );
}

export async function cookieMutation<T>(
  endpoint: `/api/v1/${string}`,
  decode: (payload: unknown) => T,
  data?: object,
  method = "POST",
  timeoutMs?: number,
): Promise<T> {
  const csrf = await requestCsrfToken();
  const headers: Record<string, string> = { "X-CSRF-Token": csrf };
  if (data) headers["Content-Type"] = "application/json";
  return apiRequest(endpoint, decode, {
    method,
    timeoutMs,
    credentials: "include",
    headers,
    body: data ? JSON.stringify(data) : undefined,
  });
}

export function fileMutation<T>(
  path: `/${string}`,
  file: File,
  progress: (percent: number) => void,
) {
  return authorized(async () => {
    const csrf = await requestCsrfToken();
    return new Promise<T>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", apiUrl(path));
      xhr.withCredentials = true;
      xhr.timeout = 45_000;
      xhr.responseType = "json";
      xhr.setRequestHeader("X-CSRF-Token", csrf);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) progress(Math.round((100 * event.loaded) / event.total));
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300 && xhr.response) resolve(xhr.response as T);
        else {
          const { code, detail } = errorFields(xhr.response);
          reject(new ApiError(xhr.status, code, null, detail));
        }
      };
      xhr.onerror = () => reject(new ApiConnectionError(false, undefined));
      xhr.ontimeout = () => reject(new ApiConnectionError(true, undefined));
      xhr.send(file);
    });
  });
}

export function sessionRequired(error: unknown) {
  return error instanceof ApiError && error.status === 401 && error.code === "session_required";
}

function signedIn() {
  return apiRequest("/api/v1/auth/session", profile, { credentials: "include" });
}

const ignore = () => undefined;
let refreshAttempt: Promise<Profile> | undefined;

function restoreSession() {
  if (!refreshAttempt) {
    const refresh = async () => {
      try {
        return await signedIn();
      } catch (error) {
        if (!sessionRequired(error)) throw error;
      }
      await cookieMutation("/api/v1/auth/refresh", ignore);
      return signedIn();
    };
    const attempt = async () => {
      if (navigator.locks)
        return await navigator.locks.request("operate-ai-session-refresh", refresh);
      return refresh();
    };
    refreshAttempt = attempt().finally(() => {
      refreshAttempt = undefined;
    });
  }
  return refreshAttempt;
}

export async function authorized<T>(action: () => Promise<T>): Promise<T> {
  try {
    return await action();
  } catch (error) {
    if (!sessionRequired(error)) throw error;
    await restoreSession();
    return action();
  }
}

export const authApi = {
  session: () => authorized(signedIn),
  login: (email: string, password: string) =>
    cookieMutation("/api/v1/auth/login", profile, { email, password }),
  register: (name: string, email: string, password: string) =>
    cookieMutation("/api/v1/auth/register", profile, { name, email, password }),
  logout: () => cookieMutation("/api/v1/auth/logout", ignore),
  forgotPassword: (email: string) =>
    cookieMutation("/api/v1/auth/password-reset/request", ignore, { email }),
  resetPassword: (token: string, new_password: string) =>
    cookieMutation("/api/v1/auth/password-reset/confirm", ignore, { token, new_password }),
  updateProfile: (name: string) =>
    authorized(() => cookieMutation("/api/v1/auth/profile", profile, { name }, "PATCH")),
  changePassword: (current_password: string, new_password: string) =>
    authorized(() =>
      cookieMutation("/api/v1/auth/password", ignore, { current_password, new_password }),
    ),
};

const messages: Record<string, string> = {
  invalid_credentials: "The email or password is incorrect.",
  email_in_use: "An account already uses this email.",
  invalid_link: "This link is invalid or expired. Request a new one.",
  password_incorrect: "The current password is incorrect.",
  csrf_invalid: "The request could not be verified. Try again.",
  rate_limited: "Too many attempts. Wait a few minutes before trying again.",
  invalid_input: "Check the information you entered and try again.",
};

export function authErrorMessage(error: unknown) {
  if (error instanceof ApiConnectionError) {
    return error.timedOut
      ? "The account service took too long to respond. Try again."
      : "Could not connect to the account service. Try again in a moment.";
  }
  return (
    (error instanceof ApiError && error.code ? messages[error.code] : undefined) ??
    "Could not complete the request. Try again."
  );
}
