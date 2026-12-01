"use client";

import { useEffect, useState } from "react";

import { leaveSession } from "@/components/auth/auth-state";
import { sessionRequired } from "@/lib/auth";
import { workspaceError } from "@/lib/workspaces";

export function useLoad<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let active = true;
    void load().then(
      (value) => {
        if (active) setData(value);
      },
      (failure: unknown) => {
        if (!active) return;
        if (sessionRequired(failure)) leaveSession();
        else setError(workspaceError(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [load, revision]);

  function reload() {
    setData(undefined);
    setError("");
    setRevision((value) => value + 1);
  }

  return { data, error, reload };
}

export function useAction(formatError = workspaceError) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (failure) {
      if (sessionRequired(failure)) leaveSession();
      else setError(formatError(failure));
    } finally {
      setBusy(false);
    }
  }

  return { busy, error, perform };
}
