"use client";

import { useEffect, useRef, useState } from "react";

import { EVENT_TYPES } from "./constants";

export interface RunEvent {
  type: string;
  payload: Record<string, unknown>;
  id?: string;
}

export type StreamState = "idle" | "connecting" | "open" | "closed" | "error";

/**
 * Single SSE subscription for a run. The backend replays durable events from the start (or from
 * Last-Event-ID after reconnects), so a finished run still reconstructs its log history.
 */
export function useRunEvents(
  runId: string | null | undefined,
  onEvent: (event: RunEvent) => void,
): StreamState {
  const [state, setState] = useState<StreamState>("idle");
  const callbackRef = useRef(onEvent);
  callbackRef.current = onEvent;

  useEffect(() => {
    if (!runId) {
      setState("idle");
      return;
    }
    let terminal = false;
    let source: EventSource | null = null;
    setState("connecting");
    source = new EventSource(`/api/v1/runs/${runId}/events`);
    source.onopen = () => setState("open");
    source.onerror = () => {
      if (!terminal) setState("error");
    };
    const handlers: Array<[string, (ev: Event) => void]> = EVENT_TYPES.map((type) => [
      type,
      (event: Event) => {
        const message = event as MessageEvent<string>;
        let payload: Record<string, unknown> = {};
        try {
          payload = JSON.parse(message.data) as Record<string, unknown>;
        } catch {
          payload = { text: message.data };
        }
        callbackRef.current({ type, payload, id: message.lastEventId || undefined });
        if (type === "run.finished") {
          terminal = true;
          source?.close();
          setState("closed");
        }
      },
    ]);
    for (const [type, handler] of handlers) source.addEventListener(type, handler);
    return () => {
      terminal = true;
      source?.close();
      for (const [type, handler] of handlers) source?.removeEventListener(type, handler);
    };
  }, [runId]);

  return state;
}
