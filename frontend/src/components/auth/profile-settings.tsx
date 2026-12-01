"use client";

import Link from "next/link";
import { type FormEvent, useState } from "react";

import { leaveSession, useAuth } from "@/components/auth/auth-state";
import { Feedback, Field, Submit } from "@/components/auth/fields";
import { Button } from "@/components/ui/button";
import { authApi, authErrorMessage, sessionRequired } from "@/lib/auth";

type Action = "profile" | "password" | "logout";

export function ProfileSettings() {
  const { user, setUser } = useAuth();
  const [pending, setPending] = useState<Action | null>(null);
  const [feedback, setFeedback] = useState<{ action: Action; message: string; error?: boolean }>();

  function shownFeedback(action: Action) {
    return feedback?.action === action ? <Feedback {...feedback} /> : null;
  }

  async function perform(action: Action, request: () => Promise<void>) {
    setPending(action);
    setFeedback(undefined);
    try {
      await request();
    } catch (error) {
      if (sessionRequired(error)) leaveSession();
      else setFeedback({ action, message: authErrorMessage(error), error: true });
    } finally {
      setPending(null);
    }
  }

  function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = String(new FormData(event.currentTarget).get("name"));
    void perform("profile", async () => {
      setUser(await authApi.updateProfile(name));
      setFeedback({ action: "profile", message: "Profile updated." });
    });
  }

  function savePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const next = String(form.get("new-password"));
    if (next !== form.get("confirmation")) {
      setFeedback({ action: "password", message: "The passwords do not match.", error: true });
      return;
    }
    void perform("password", async () => {
      await authApi.changePassword(String(form.get("current-password")), next);
      leaveSession();
    });
  }

  return (
    <>
      <header className="border-b bg-card">
        <div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-3 px-6 py-4">
          <Link href="/" className="font-semibold tracking-tight">
            Operate AI
          </Link>
          <div className="grid justify-items-end gap-2">
            <Button
              disabled={pending !== null}
              onClick={() =>
                void perform("logout", async () => {
                  await authApi.logout();
                  leaveSession();
                })
              }
            >
              {pending === "logout" ? "Signing out…" : "Sign out"}
            </Button>
            {shownFeedback("logout")}
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-3xl px-6 py-10 sm:py-14">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Account settings</h1>
        <div className="mt-8 grid gap-6">
          <section
            className="rounded-xl border bg-card p-5 sm:p-7"
            aria-labelledby="profile-heading"
          >
            <h2 id="profile-heading" className="text-lg font-semibold">
              Profile
            </h2>
            <form className="mt-5 grid max-w-sm gap-4" onSubmit={saveProfile}>
              <Field
                key={user.name}
                label="Full name"
                name="name"
                defaultValue={user.name}
                autoComplete="name"
                maxLength={120}
                required
              />
              <Field
                label="Email address"
                type="email"
                value={user.email}
                readOnly
                autoComplete="email"
              />
              {shownFeedback("profile")}
              <fieldset disabled={pending !== null}>
                <Submit pending={pending === "profile"}>Save profile</Submit>
              </fieldset>
            </form>
          </section>
          <section
            className="rounded-xl border bg-card p-5 sm:p-7"
            aria-labelledby="password-heading"
          >
            <h2 id="password-heading" className="text-lg font-semibold">
              Change password
            </h2>
            <p className="mt-2 text-sm text-muted-foreground">
              Use at least 12 characters. You’ll be signed out on all devices.
            </p>
            <form className="mt-5 grid max-w-sm gap-4" onSubmit={savePassword}>
              <Field
                label="Current password"
                name="current-password"
                type="password"
                autoComplete="current-password"
                maxLength={128}
                required
              />
              <Field
                label="New password"
                name="new-password"
                type="password"
                autoComplete="new-password"
                minLength={12}
                maxLength={128}
                required
              />
              <Field
                label="Confirm new password"
                name="confirmation"
                type="password"
                autoComplete="new-password"
                required
              />
              {shownFeedback("password")}
              <fieldset disabled={pending !== null}>
                <Submit pending={pending === "password"}>Change password</Submit>
              </fieldset>
            </form>
          </section>
        </div>
      </main>
    </>
  );
}
