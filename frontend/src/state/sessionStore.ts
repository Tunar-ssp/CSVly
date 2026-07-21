/** Session lifecycle: creation, upload, profile, versions, SSE wiring. */

import { create } from "zustand";

import { api, RequestError } from "../api/client";
import { ChatStream } from "../api/sse";
import type { DataProfile, Language, SessionInfo, VersionInfo } from "../api/types";
import { useChatStore } from "./chatStore";
import { useUiStore } from "./uiStore";

interface SessionState {
  session: SessionInfo | null;
  profile: DataProfile | null;
  versions: VersionInfo[];
  sheets: string[] | null;
  uploading: boolean;
  stream: ChatStream | null;

  init: (language: Language) => Promise<void>;
  uploadFile: (file: File) => Promise<void>;
  chooseSheet: (name: string) => Promise<void>;
  send: (text: string, mode?: "fast" | "deep") => Promise<void>;
  stopTurn: () => Promise<void>;
  confirm: (actionId: string) => Promise<void>;
  cancel: (actionId: string) => Promise<void>;
  revertTo: (version: number) => Promise<void>;
  undo: () => Promise<void>;
  refresh: () => Promise<void>;
  reloadSuggestions: () => Promise<void>;
}

const SESSION_KEY = "datasohbet.session";

export const useSessionStore = create<SessionState>((set, get) => {
  const chat = () => useChatStore.getState();

  function openStream(sessionId: string): void {
    get().stream?.close();
    const stream = new ChatStream(sessionId, {
      onTurnStarted: (turnId) => {
        chat().setBusy(true); // covers turns resumed after a confirmation
        chat().ensureAssistant(turnId);
      },
      onToken: (turnId, text) => chat().appendToken(turnId, text),
      onToolStatus: (turnId, tool) => chat().setToolStatus(turnId, tool),
      onCode: (turnId, code, output) => chat().attachCode(turnId, code, output),
      onChart: (turnId, spec) => chat().attachChart(turnId, spec),
      onConfirmation: (_turnId, payload) => chat().addConfirmation(payload),
      onVersionCreated: (payload) => {
        chat().addVersion(payload);
        void get().refresh();
        void loadSuggestions(sessionId); // columns may have changed
      },
      onError: (key, params) => chat().addError(key, params),
      onDone: (turnId) => chat().finishTurn(turnId),
    });
    stream.open();
    set({ stream });
  }

  async function loadSuggestions(sessionId: string): Promise<void> {
    chat().setSuggestionsState("loading");
    try {
      const { suggestions } = await api.suggestions(sessionId);
      chat().setSuggestions(suggestions);
    } catch {
      chat().setSuggestions([]);
      chat().setSuggestionsState("error");
    }
  }

  return {
    session: null,
    profile: null,
    versions: [],
    sheets: null,
    uploading: false,
    stream: null,

    init: async (language) => {
      const storedId = localStorage.getItem(SESSION_KEY);
      if (storedId) {
        try {
          const detail = await api.getSession(storedId);
          set({ session: detail, profile: detail.profile, versions: detail.versions });
          chat().loadHistory(detail.messages);
          openStream(detail.id);
          if (detail.has_data) void loadSuggestions(detail.id);
          return;
        } catch {
          localStorage.removeItem(SESSION_KEY);
        }
      }
      const session = await api.createSession(language);
      localStorage.setItem(SESSION_KEY, session.id);
      set({ session, profile: null, versions: [] });
      chat().reset();
      openStream(session.id);
    },

    uploadFile: async (file) => {
      const session = get().session;
      if (!session) return;
      set({ uploading: true, sheets: null });
      try {
        const result = await api.upload(session.id, file);
        if (result.status === "needs_sheet_choice") {
          set({ sheets: result.sheets, uploading: false });
          return;
        }
        set({ profile: result.profile, uploading: false });
        // reload from the server so chat history survives a dataset replace
        const detail = await api.getSession(session.id);
        set({ session: detail, profile: detail.profile, versions: detail.versions });
        chat().loadHistory(detail.messages);
        void loadSuggestions(session.id);
      } catch (e) {
        set({ uploading: false });
        if (e instanceof RequestError) chat().addError(e.key, e.params);
        else chat().addError("error.internal", {});
      }
    },

    chooseSheet: async (name) => {
      const session = get().session;
      if (!session) return;
      set({ uploading: true });
      try {
        const result = await api.chooseSheet(session.id, name);
        set({ profile: result.profile, sheets: null, uploading: false });
        const detail = await api.getSession(session.id);
        set({ session: detail, profile: detail.profile, versions: detail.versions });
        chat().loadHistory(detail.messages);
        void loadSuggestions(session.id);
      } catch (e) {
        set({ uploading: false, sheets: null });
        if (e instanceof RequestError) chat().addError(e.key, e.params);
      }
    },

    send: async (text, mode) => {
      const session = get().session;
      const trimmed = text.trim();
      if (!session || !trimmed || chat().busy) return;
      chat().addUser(trimmed);
      try {
        await api.sendMessage(session.id, trimmed, mode ?? useUiStore.getState().chatMode);
      } catch (e) {
        if (e instanceof RequestError) chat().addError(e.key, e.params);
        else chat().addError("error.network", {});
      }
    },

    stopTurn: async () => {
      const session = get().session;
      if (!session) return;
      try {
        await api.stopTurn(session.id);
      } catch {
        /* best-effort */
      }
    },

    confirm: async (actionId) => {
      const session = get().session;
      if (!session) return;
      chat().setConfirmationState(actionId, "applying");
      try {
        await api.confirmAction(session.id, actionId);
        chat().setConfirmationState(actionId, "resolved");
        // version_created arrives over SSE and refreshes state
      } catch (e) {
        chat().setConfirmationState(actionId, "resolved");
        if (e instanceof RequestError) chat().addError(e.key, e.params);
      }
    },

    cancel: async (actionId) => {
      const session = get().session;
      if (!session) return;
      chat().setConfirmationState(actionId, "resolved");
      try {
        await api.cancelAction(session.id, actionId);
      } catch {
        /* already gone — fine */
      }
    },

    revertTo: async (version) => {
      const session = get().session;
      if (!session) return;
      try {
        await api.revert(session.id, version);
      } catch (e) {
        if (e instanceof RequestError) chat().addError(e.key, e.params);
      }
    },

    undo: async () => {
      const session = get().session;
      if (!session) return;
      try {
        await api.undo(session.id);
      } catch (e) {
        if (e instanceof RequestError) chat().addError(e.key, e.params);
      }
    },

    refresh: async () => {
      const session = get().session;
      if (!session) return;
      try {
        const detail = await api.getSession(session.id);
        set({ session: detail, profile: detail.profile, versions: detail.versions });
      } catch {
        /* transient */
      }
    },

    reloadSuggestions: async () => {
      const session = get().session;
      if (session) await loadSuggestions(session.id);
    },
  };
});
