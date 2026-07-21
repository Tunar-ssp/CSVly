/** Chat timeline state: messages, live streaming buffers, pending confirmations. */

import { create } from "zustand";

import type {
  ApiMessage,
  ChartSpec,
  ConfirmationPayload,
  VersionCreatedPayload,
} from "../api/types";

export interface TraceStep {
  tool: string;
  status: "running" | "done";
}

export type ChatItem =
  | { kind: "user"; id: string; text: string }
  | {
      kind: "assistant";
      id: string;
      text: string;
      code: string | null;
      codeOutput: string | null;
      chart: ChartSpec | null;
      streaming: boolean;
      toolStatus: string | null;
      trace: TraceStep[];
      createdAt: number;
    }
  | { kind: "confirmation"; id: string; payload: ConfirmationPayload; state: "pending" | "applying" | "resolved" }
  | { kind: "version"; id: string; payload: VersionCreatedPayload }
  | {
      kind: "error";
      id: string;
      key: string;
      params: Record<string, unknown>;
      retryText: string | null;
    };

interface ChatState {
  items: ChatItem[];
  busy: boolean;
  suggestions: string[];
  suggestionsState: "idle" | "loading" | "ready" | "error";

  loadHistory: (messages: ApiMessage[]) => void;
  addUser: (text: string) => void;
  ensureAssistant: (turnId: string) => void;
  appendToken: (turnId: string, text: string) => void;
  setToolStatus: (turnId: string, tool: string | null) => void;
  attachCode: (turnId: string, code: string, output?: string) => void;
  attachChart: (turnId: string, chart: ChartSpec) => void;
  addConfirmation: (payload: ConfirmationPayload) => void;
  setConfirmationState: (actionId: string, state: "pending" | "applying" | "resolved") => void;
  addVersion: (payload: VersionCreatedPayload) => void;
  addError: (key: string, params: Record<string, unknown>) => void;
  finishTurn: (turnId: string) => void;
  setSuggestions: (items: string[]) => void;
  setSuggestionsState: (state: "idle" | "loading" | "ready" | "error") => void;
  setBusy: (busy: boolean) => void;
  reset: () => void;
}

let counter = 0;
const localId = () => `local-${++counter}`;

export const useChatStore = create<ChatState>((set, get) => ({
  items: [],
  busy: false,
  suggestions: [],
  suggestionsState: "idle",

  loadHistory: (messages) =>
    set({
      items: messages.flatMap<ChatItem>((message) => {
        if (message.meta?.version_created) {
          return [{ kind: "version", id: message.id, payload: message.meta.version_created }];
        }
        if (message.meta?.confirmation) {
          // historical confirmations are shown resolved (no live buttons)
          return [
            {
              kind: "confirmation",
              id: message.id,
              payload: message.meta.confirmation,
              state: "resolved",
            },
          ];
        }
        if (message.role === "user") {
          return [{ kind: "user", id: message.id, text: message.content }];
        }
        if (message.role === "assistant" && (message.content || message.code || message.chart)) {
          return [
            {
              kind: "assistant",
              id: message.id,
              text: message.content,
              code: message.code,
              codeOutput: null,
              chart: message.chart,
              streaming: false,
              toolStatus: null,
              trace: [],
              createdAt: Date.parse(message.created_at) || Date.now(),
            },
          ];
        }
        return [];
      }),
    }),

  addUser: (text) =>
    set((s) => ({ items: [...s.items, { kind: "user", id: localId(), text }], busy: true })),

  ensureAssistant: (turnId) => {
    const exists = get().items.some((i) => i.kind === "assistant" && i.id === turnId);
    if (!exists) {
      set((s) => ({
        items: [
          ...s.items,
          {
            kind: "assistant",
            id: turnId,
            text: "",
            code: null,
            codeOutput: null,
            chart: null,
            streaming: true,
            toolStatus: null,
            trace: [],
            createdAt: Date.now(),
          },
        ],
      }));
    }
  },

  appendToken: (turnId, text) => {
    get().ensureAssistant(turnId);
    set((s) => ({
      items: s.items.map((item) =>
        item.kind === "assistant" && item.id === turnId
          ? { ...item, text: item.text + text, toolStatus: null }
          : item,
      ),
    }));
  },

  setToolStatus: (turnId, tool) => {
    get().ensureAssistant(turnId);
    set((s) => ({
      items: s.items.map((item) => {
        if (item.kind !== "assistant" || item.id !== turnId) return item;
        const trace = item.trace.map((step): TraceStep => ({ ...step, status: "done" }));
        if (tool) trace.push({ tool, status: "running" });
        return { ...item, toolStatus: tool, trace };
      }),
    }));
  },

  attachCode: (turnId, code, output) => {
    get().ensureAssistant(turnId);
    set((s) => ({
      items: s.items.map((item) =>
        item.kind === "assistant" && item.id === turnId
          ? {
              ...item,
              code: item.code ? `${item.code}\n\n# ---\n\n${code}` : code,
              codeOutput: output
                ? item.codeOutput
                  ? `${item.codeOutput}\n---\n${output}`
                  : output
                : item.codeOutput,
            }
          : item,
      ),
    }));
  },

  attachChart: (turnId, chart) => {
    get().ensureAssistant(turnId);
    set((s) => ({
      items: s.items.map((item) =>
        item.kind === "assistant" && item.id === turnId ? { ...item, chart } : item,
      ),
    }));
  },

  addConfirmation: (payload) =>
    set((s) => ({
      items: [
        ...s.items,
        { kind: "confirmation", id: payload.action_id, payload, state: "pending" },
      ],
      busy: false,
    })),

  setConfirmationState: (actionId, state) =>
    set((s) => ({
      items: s.items.map((item) =>
        item.kind === "confirmation" && item.payload.action_id === actionId
          ? { ...item, state }
          : item,
      ),
    })),

  addVersion: (payload) =>
    set((s) => ({ items: [...s.items, { kind: "version", id: localId(), payload }] })),

  addError: (key, params) =>
    set((s) => {
      const lastUser = [...s.items].reverse().find((i) => i.kind === "user");
      return {
        items: [
          ...s.items,
          {
            kind: "error",
            id: localId(),
            key,
            params,
            retryText: lastUser?.kind === "user" ? lastUser.text : null,
          },
        ],
        busy: false,
      };
    }),

  finishTurn: (turnId) =>
    set((s) => ({
      busy: false,
      items: s.items
        .map((item) =>
          item.kind === "assistant" && item.id === turnId
            ? {
                ...item,
                streaming: false,
                toolStatus: null,
                trace: item.trace.map((step): TraceStep => ({ ...step, status: "done" })),
              }
            : item,
        )
        // drop empty assistant shells (e.g. turn ended in a confirmation card)
        .filter(
          (item) =>
            !(item.kind === "assistant" && item.id === turnId && !item.text && !item.code && !item.chart),
        ),
    })),

  setSuggestions: (items) => set({ suggestions: items, suggestionsState: "ready" }),
  setBusy: (busy) => set({ busy }),
  setSuggestionsState: (state) => set({ suggestionsState: state }),
  reset: () => set({ items: [], busy: false, suggestions: [], suggestionsState: "idle" }),
}));
