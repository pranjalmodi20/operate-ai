"use client";

import Link from "next/link";
import { type FormEvent, useState } from "react";

import { Feedback, Field, Submit } from "@/components/auth/fields";
import { authApi, authErrorMessage, type Profile } from "@/lib/auth";
import { useEmailToken } from "@/lib/use-email-token";

const modes = {
  login: {
    title: "Sign in",
    description: "Enter your email and password to access your account.",
    action: "Sign in",
  },
  signup: {
    title: "Create an account",
    description: "Use your email address and choose a password.",
    action: "Create account",
  },
  forgot: {
    title: "Reset your password",
    description: "Enter the email address associated with your account.",
    action: "Request reset link",
  },
  reset: {
    title: "Choose a new password",
    description: "Use at least 12 characters. Updating your password signs you out on all devices.",
    action: "Update password",
  },
} as const;

type Mode = keyof typeof modes;

const linkClass =
  "rounded font-medium text-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ring";

export function AccountForm({
  mode,
  onAuthenticated,
}: {
  mode: Mode;
  onAuthenticated?: (user: Profile) => void;
}) {
  const token = useEmailToken(mode === "reset");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  const config = modes[mode];
  const Heading = onAuthenticated ? "h2" : "h1";
  const emailMode = mode !== "reset";
  const passwordMode = mode !== "forgot";
  const newPassword = mode === "signup" || mode === "reset";
  const readingLink = mode === "reset" && token === undefined;

  function finishSignIn(user: Profile) {
    if (onAuthenticated) onAuthenticated(user);
    else window.location.replace("/workspaces");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const email = String(fields.get("email") ?? "");
    const password = String(fields.get("password") ?? "");
    setError("");
    if (mode === "reset" && password !== fields.get("confirm-password")) {
      setError("The passwords do not match.");
      return;
    }
    setPending(true);
    try {
      switch (mode) {
        case "login":
          finishSignIn(await authApi.login(email, password));
          return;
        case "signup":
          finishSignIn(await authApi.register(String(fields.get("name")), email, password));
          return;
        case "forgot":
          await authApi.forgotPassword(email);
          setResult("If an account matches that address, a reset link will be sent.");
          break;
        case "reset":
          if (!token) return;
          await authApi.resetPassword(token, password);
          setResult("Your password was updated. Sign in with your new password.");
          break;
      }
      form.reset();
    } catch (failure) {
      setError(authErrorMessage(failure));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="w-full max-w-sm">
      <Heading className="text-3xl font-semibold tracking-tight sm:text-4xl">
        {config.title}
      </Heading>
      <p className="mt-3 text-sm leading-6 text-muted-foreground">{config.description}</p>

      <div className="mt-8">
        {result ? (
          <div className="grid gap-3 rounded-lg border bg-card p-4">
            <Feedback message={result} />
          </div>
        ) : readingLink ? (
          <p className="text-sm text-muted-foreground" role="status">
            Reading link…
          </p>
        ) : mode === "reset" && !token ? (
          <div className="grid gap-3">
            <Feedback message="Open the latest reset link from your inbox." error />
            <Link className={linkClass} href="/forgot-password">
              Request a new reset link
            </Link>
          </div>
        ) : (
          <form className="grid gap-5" onSubmit={submit}>
            {mode === "signup" && (
              <Field label="Full name" name="name" autoComplete="name" maxLength={120} required />
            )}
            {emailMode && (
              <Field
                label="Email address"
                type="email"
                name="email"
                autoComplete={mode === "login" ? "username" : "email"}
                maxLength={254}
                required
              />
            )}
            {passwordMode && (
              <Field
                label={newPassword ? "New password" : "Password"}
                type="password"
                name="password"
                autoComplete={newPassword ? "new-password" : "current-password"}
                minLength={newPassword ? 12 : undefined}
                maxLength={128}
                required
              />
            )}
            {mode === "signup" && (
              <p className="-mt-2 text-xs text-muted-foreground">Use at least 12 characters.</p>
            )}
            {mode === "reset" && (
              <Field
                label="Confirm new password"
                type="password"
                name="confirm-password"
                autoComplete="new-password"
                required
              />
            )}
            {mode === "login" && (
              <Link href="/forgot-password" className={`justify-self-end text-sm ${linkClass}`}>
                Forgot password?
              </Link>
            )}
            {error && <Feedback message={error} error />}
            {mode === "reset" && error && (
              <Link href="/forgot-password" className={linkClass}>
                Request another reset link
              </Link>
            )}
            <Submit pending={pending}>{config.action}</Submit>
          </form>
        )}
      </div>

      {!onAuthenticated && (
        <div className="mt-6 flex flex-wrap gap-x-2 gap-y-3 text-sm text-muted-foreground">
          {mode === "login" ? (
            <>
              New to Operate AI?{" "}
              <Link className={linkClass} href="/signup">
                Create an account
              </Link>
            </>
          ) : (
            <Link className={linkClass} href="/login">
              Back to sign in
            </Link>
          )}
        </div>
      )}
    </div>
  );
}
