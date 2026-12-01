"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { AccountForm } from "@/components/auth/account-form";
import { Feedback } from "@/components/auth/fields";
import { Button } from "@/components/ui/button";
import { useAction } from "@/components/workspaces/requests";
import { ApiError } from "@/lib/api";
import { authApi, authErrorMessage, type Profile, sessionRequired } from "@/lib/auth";
import { useEmailToken } from "@/lib/use-email-token";
import { type Decision, workspaceError, workspaces } from "@/lib/workspaces";

function invitationError(error: unknown) {
  if (error instanceof ApiError && error.code === "workspace_resource_not_found") {
    return "This link is unavailable for this account. Check the recipient in the invitation email and use that account. If the address matches, ask the workspace owner for a fresh link.";
  }
  return workspaceError(error);
}

function InvitationResponse({
  token,
  email,
  onSignedOut,
}: {
  token: string;
  email: string;
  onSignedOut: () => void;
}) {
  const router = useRouter();
  const action = useAction(invitationError);

  function decide(decision: Decision) {
    void action.perform(async () => {
      const result = await workspaces.redeem(token, decision);
      router.replace(
        decision === "accept" ? `/workspaces/${result.organization_id}` : "/workspaces",
      );
    });
  }

  function switchAccount() {
    void action.perform(async () => {
      await authApi.logout();
      onSignedOut();
    });
  }

  return (
    <section className="mt-6 grid gap-4 rounded-xl border bg-card p-5">
      <p className="text-sm break-words text-muted-foreground">
        Respond to the invitation as {email}.
      </p>
      {action.error && <Feedback message={action.error} error />}
      <div className="flex flex-wrap gap-3">
        <Button disabled={action.busy} onClick={() => decide("accept")}>
          Accept invitation
        </Button>
        <Button disabled={action.busy} onClick={() => decide("decline")}>
          Decline invitation
        </Button>
        <Button disabled={action.busy} onClick={switchAccount}>
          Use a different account
        </Button>
      </div>
    </section>
  );
}

export default function JoinWorkspace() {
  const [user, setUser] = useState<Profile | null>();
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const token = useEmailToken();

  useEffect(() => {
    if (!token) return;
    let active = true;
    void authApi.session().then(
      (profile) => {
        if (active) setUser(profile);
      },
      (failure: unknown) => {
        if (!active) return;
        if (sessionRequired(failure)) setUser(null);
        else setError(authErrorMessage(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [token, attempt]);
  return (
    <main className="mx-auto max-w-lg px-6 py-12">
      <h1 className="text-3xl font-semibold tracking-tight">Workspace invitation</h1>
      {token === undefined ? (
        <p className="mt-4 text-sm text-muted-foreground" role="status">
          Reading invitation…
        </p>
      ) : token && error ? (
        <div className="mt-4 grid justify-items-start gap-3">
          <Feedback message={error} error />
          <Button
            onClick={() => {
              setError("");
              setAttempt((value) => value + 1);
            }}
          >
            Try again
          </Button>
        </div>
      ) : token && user === undefined ? (
        <p className="mt-4 text-sm text-muted-foreground" role="status">
          Checking your session…
        </p>
      ) : token && user === null ? (
        <section className="mt-6 grid gap-4 rounded-xl border bg-card p-5">
          <p className="text-sm text-muted-foreground">
            Use the email address the invitation was sent to.
          </p>
          <AccountForm key={mode} mode={mode} onAuthenticated={setUser} />
          <Button
            className="justify-self-start"
            onClick={() => setMode(mode === "login" ? "signup" : "login")}
          >
            {mode === "login" ? "Create an account" : "Use an existing account"}
          </Button>
        </section>
      ) : token && user ? (
        <InvitationResponse
          token={token}
          email={user.email}
          onSignedOut={() => {
            setMode("login");
            setUser(null);
          }}
        />
      ) : (
        <p className="mt-4 text-sm text-muted-foreground">
          Open the invitation link from your email or use your workspace inbox.
        </p>
      )}
      <Link href="/workspaces" className="mt-5 inline-block text-sm text-primary hover:underline">
        Back to workspaces
      </Link>
    </main>
  );
}
