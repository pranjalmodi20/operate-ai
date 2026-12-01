"use client";

import { type ReactNode, createContext, useContext, useEffect, useState } from "react";

import { Feedback } from "@/components/auth/fields";
import { Button } from "@/components/ui/button";
import { authApi, type Profile, sessionRequired } from "@/lib/auth";

const AuthContext = createContext<{ user: Profile; setUser: (profile: Profile) => void } | null>(
  null,
);

export function leaveSession() {
  window.location.replace("/login");
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Profile | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    void authApi.session().then(
      (profile) => {
        if (active) setUser(profile);
      },
      (error: unknown) => {
        if (!active) return;
        if (sessionRequired(error)) leaveSession();
        else setFailed(true);
      },
    );
    return () => {
      active = false;
    };
  }, [attempt]);

  if (failed) {
    return (
      <div className="mx-auto grid max-w-lg justify-items-start gap-4 px-6 py-12">
        <Feedback message="Could not load your session. Try again." error />
        <Button
          onClick={() => {
            setFailed(false);
            setAttempt((previous) => previous + 1);
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  if (!user) {
    return (
      <p className="mx-auto max-w-lg px-6 py-12 text-muted-foreground" role="status">
        Checking your session…
      </p>
    );
  }
  return <AuthContext.Provider value={{ user, setUser }}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("An authenticated account is required.");
  return auth;
}
