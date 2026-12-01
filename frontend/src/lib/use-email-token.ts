"use client";

import { useEffect, useState } from "react";

export function useEmailToken(enabled = true) {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    queueMicrotask(() => {
      if (!active) return;
      const hash = window.location.hash;
      const value = new URLSearchParams(hash.slice(1)).get("token");
      if (hash)
        window.history.replaceState(
          window.history.state,
          "",
          window.location.pathname + window.location.search,
        );
      setToken(value && /^[A-Za-z0-9_-]{43}$/.test(value) ? value : null);
    });
    return () => {
      active = false;
    };
  }, [enabled]);
  return token;
}
