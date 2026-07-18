/** Typed EventSource wrapper with automatic reconnect + Last-Event-ID resume. */

import type { ChartSpec, ConfirmationPayload, VersionCreatedPayload } from "./types";

export interface StreamHandlers {
  onToken?: (turnId: string, text: string) => void;
  onToolStatus?: (turnId: string, tool: string) => void;
  onCode?: (turnId: string, code: string, output?: string) => void;
  onChart?: (turnId: string, chart: ChartSpec) => void;
  onConfirmation?: (turnId: string, payload: ConfirmationPayload) => void;
  onVersionCreated?: (payload: VersionCreatedPayload) => void;
  onError?: (key: string, params: Record<string, unknown>) => void;
  onDone?: (turnId: string) => void;
  onTurnStarted?: (turnId: string) => void;
}

const EVENT_TYPES = [
  "turn_started",
  "token",
  "tool_status",
  "code",
  "chart",
  "confirmation_required",
  "version_created",
  "message_saved",
  "error",
  "done",
] as const;

export class ChatStream {
  private source: EventSource | null = null;
  private lastEventId: string | null = null;
  private closedByUs = false;

  constructor(
    private sessionId: string,
    private handlers: StreamHandlers,
  ) {}

  open(): void {
    this.closedByUs = false;
    const resume = this.lastEventId ? `?last_event_id=${this.lastEventId}` : "";
    this.source = new EventSource(`/api/sessions/${this.sessionId}/stream${resume}`);

    for (const type of EVENT_TYPES) {
      this.source.addEventListener(type, (raw) => {
        const event = raw as MessageEvent<string>;
        if (event.lastEventId) this.lastEventId = event.lastEventId;
        let data: any;
        try {
          data = JSON.parse(event.data);
        } catch {
          return;
        }
        this.route(type, data);
      });
    }

    this.source.onerror = () => {
      // EventSource reconnects on its own; if it gave up (readyState CLOSED),
      // reopen manually with the resume cursor.
      if (this.closedByUs) return;
      if (this.source?.readyState === EventSource.CLOSED) {
        setTimeout(() => !this.closedByUs && this.open(), 2000);
      }
    };
  }

  private route(type: (typeof EVENT_TYPES)[number], data: any): void {
    const h = this.handlers;
    const turnId: string = data.turn_id ?? "";
    switch (type) {
      case "turn_started":
        h.onTurnStarted?.(turnId);
        break;
      case "token":
        if (data.text) h.onToken?.(turnId, data.text);
        break;
      case "tool_status":
        h.onToolStatus?.(turnId, data.tool ?? "");
        break;
      case "code":
        if (data.code) h.onCode?.(turnId, data.code, data.output);
        break;
      case "chart":
        h.onChart?.(turnId, data as ChartSpec);
        break;
      case "confirmation_required":
        h.onConfirmation?.(turnId, data as ConfirmationPayload);
        break;
      case "version_created":
        h.onVersionCreated?.(data as VersionCreatedPayload);
        break;
      case "error":
        h.onError?.(data.key ?? "error.internal", data.params ?? {});
        break;
      case "done":
        h.onDone?.(turnId);
        break;
    }
  }

  close(): void {
    this.closedByUs = true;
    this.source?.close();
    this.source = null;
  }
}
