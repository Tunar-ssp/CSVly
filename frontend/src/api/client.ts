import type {
  ApiError,
  Language,
  RowsPreview,
  SessionDetail,
  SessionInfo,
  UploadResponse,
  VersionCreatedPayload,
  VersionInfo,
} from "./types";

const BASE = "/api";

export class RequestError extends Error {
  key: string;
  params: Record<string, unknown>;
  status: number;

  constructor(status: number, key: string, params: Record<string, unknown> = {}) {
    super(key);
    this.status = status;
    this.key = key;
    this.params = params;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, init);
  } catch {
    throw new RequestError(0, "error.network");
  }
  if (!response.ok) {
    let key = "error.internal";
    let params: Record<string, unknown> = {};
    try {
      const body = (await response.json()) as ApiError;
      if (body?.error?.key) {
        key = body.error.key;
        params = body.error.params ?? {};
      }
    } catch {
      /* non-JSON error body */
    }
    throw new RequestError(response.status, key, params);
  }
  return (await response.json()) as T;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  createSession: (language: Language) =>
    request<SessionInfo>("/sessions", json({ language })),

  getSession: (id: string) => request<SessionDetail>(`/sessions/${id}`),

  listSessions: () => request<SessionInfo[]>("/sessions"),

  deleteSession: (id: string) =>
    request<{ ok: boolean }>(`/sessions/${id}`, { method: "DELETE" }),

  upload: (sessionId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<UploadResponse>(`/sessions/${sessionId}/upload`, {
      method: "POST",
      body: form,
    });
  },

  chooseSheet: (sessionId: string, sheetName: string) =>
    request<UploadResponse>(`/sessions/${sessionId}/upload/sheet`, json({ sheet_name: sheetName })),

  sendMessage: (sessionId: string, text: string, mode: "fast" | "deep" = "fast") =>
    request<{ turn_id: string }>(`/sessions/${sessionId}/messages`, json({ text, mode })),

  stopTurn: (sessionId: string) =>
    request<{ ok: boolean }>(`/sessions/${sessionId}/stop`, { method: "POST" }),

  suggestions: (sessionId: string) =>
    request<{ suggestions: string[] }>(`/sessions/${sessionId}/suggestions`),

  confirmAction: (sessionId: string, actionId: string) =>
    request<VersionCreatedPayload>(`/sessions/${sessionId}/actions/${actionId}/confirm`, {
      method: "POST",
    }),

  cancelAction: (sessionId: string, actionId: string) =>
    request<{ ok: boolean }>(`/sessions/${sessionId}/actions/${actionId}/cancel`, {
      method: "POST",
    }),

  revert: (sessionId: string, version: number) =>
    request<VersionCreatedPayload>(`/sessions/${sessionId}/versions/${version}/revert`, {
      method: "POST",
    }),

  undo: (sessionId: string) =>
    request<VersionCreatedPayload>(`/sessions/${sessionId}/undo`, { method: "POST" }),

  versions: (sessionId: string) => request<VersionInfo[]>(`/sessions/${sessionId}/versions`),

  rows: (sessionId: string, limit = 50) =>
    request<RowsPreview>(`/sessions/${sessionId}/rows?limit=${limit}`),

  exportCsvUrl: (sessionId: string, version?: number) =>
    `${BASE}/sessions/${sessionId}/export/csv${version != null ? `?version=${version}` : ""}`,

  exportScriptUrl: (sessionId: string) => `${BASE}/sessions/${sessionId}/export/script`,
};
