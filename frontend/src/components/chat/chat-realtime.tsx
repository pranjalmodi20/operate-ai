"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { leaveSession } from "@/components/auth/auth-state";
import { authApi, sessionRequired } from "@/lib/auth";
import { chat } from "@/lib/chat";

type Frame =
  { type: "sync" } | { type: "event"; channel_id: string; message_id: string | null; kind: string };
type State = { live: boolean; revision: number; frame?: Frame };
const Realtime = createContext<State>({ live: false, revision: 0 });

export function useChatRealtime() {
  return useContext(Realtime);
}

export function ChatRealtime({ workspace, children }: { workspace: string; children: ReactNode }) {
  const [state, setState] = useState<State>({ live: false, revision: 0 });
  useEffect(() => {
    let stopped = false;
    let timer: number | undefined;
    let socket: WebSocket | undefined;
    let attempts = 0;

    function retry() {
      if (stopped) return;
      timer = window.setTimeout(() => void connect(true), Math.min(1000 * 2 ** attempts, 10000));
      attempts += 1;
    }

    async function connect(refresh: boolean) {
      try {
        if (refresh) await authApi.session();
        if (stopped) return;
        socket = new WebSocket(chat.socket(workspace));
        socket.onmessage = (event) => {
          try {
            const frame = JSON.parse(event.data as string) as Frame;
            if (frame.type !== "sync" && frame.type !== "event") return;
            attempts = 0;
            setState((previous) => ({ live: true, revision: previous.revision + 1, frame }));
          } catch {
            // Only typed synchronization hints are consumed.
          }
        };
        socket.onclose = () => {
          if (stopped) return;
          setState((previous) => ({ live: false, revision: previous.revision + 1 }));
          retry();
        };
      } catch (error) {
        if (stopped) return;
        if (sessionRequired(error)) leaveSession();
        else retry();
      }
    }

    void connect(false);
    const poll = window.setInterval(() => {
      setState((previous) =>
        previous.live ? previous : { live: false, revision: previous.revision + 1 },
      );
    }, 8000);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      window.clearInterval(poll);
      socket?.close();
    };
  }, [workspace]);

  return <Realtime.Provider value={state}>{children}</Realtime.Provider>;
}
