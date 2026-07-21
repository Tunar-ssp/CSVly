/** Left navigation rail: brand, new chat, session history, footer controls. */

import { MessageSquarePlus, Moon, PanelLeftClose, Search, Sun, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { SessionInfo } from "../../api/types";
import { formatRelative } from "../../lib/format";
import { useChatStore } from "../../state/chatStore";
import { useSessionStore } from "../../state/sessionStore";
import { useUiStore } from "../../state/uiStore";

const SESSION_KEY = "datasohbet.session";

function switchTo(sessionId: string): void {
  localStorage.setItem(SESSION_KEY, sessionId);
  location.reload();
}

function newSession(): void {
  localStorage.removeItem(SESSION_KEY);
  location.reload();
}

export function NavRail() {
  const { t, i18n } = useTranslation();
  const currentId = useSessionStore((s) => s.session?.id);
  const messageCount = useChatStore((s) => s.items.length);
  const language = useUiStore((s) => s.language);
  const setLang = useUiStore((s) => s.setLang);
  const theme = useUiStore((s) => s.theme);
  const toggleTheme = useUiStore((s) => s.toggleTheme);
  const toggleRail = useUiStore((s) => s.toggleRail);
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [query, setQuery] = useState("");

  useEffect(() => {
    let alive = true;
    api
      .listSessions()
      .then((list) => {
        if (!alive) return;
        setSessions(list.filter((s) => s.has_data || s.title || s.id === currentId));
      })
      .catch(() => setSessions([]));
    return () => {
      alive = false;
    };
    // refresh the list when the first message of the current chat lands
  }, [currentId, messageCount === 0]);

  const remove = async (id: string) => {
    try {
      await api.deleteSession(id);
    } catch {
      /* already gone */
    }
    if (id === currentId) {
      newSession();
      return;
    }
    setSessions((list) => list.filter((s) => s.id !== id));
  };

  const q = query.trim().toLowerCase();
  const visible = q
    ? sessions.filter((s) =>
        `${s.title ?? ""} ${s.filename ?? ""}`.toLowerCase().includes(q),
      )
    : sessions;

  return (
    <nav className="rail">
      <div className="rail__top">
        <span className="rail__brand">
          <span className="rail__mark" aria-hidden="true">
            C
          </span>
          {t("app.title")}
        </span>
        <button
          className="icon-btn"
          onClick={toggleRail}
          title={t("common.toggle_sidebar")}
          aria-label={t("common.toggle_sidebar")}
        >
          <PanelLeftClose size={16} />
        </button>
      </div>

      <button className="rail__new" onClick={newSession}>
        <MessageSquarePlus size={16} />
        {t("common.new_session")}
      </button>

      <div className="rail__label">{t("common.session_history")}</div>
      {sessions.length > 3 && (
        <div className="rail__search">
          <Search size={13} />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("common.search_sessions")}
            aria-label={t("common.search_sessions")}
          />
        </div>
      )}
      <div className="rail__sessions">
        {visible.length === 0 && <div className="rail__empty">{t("common.no_sessions")}</div>}
        {visible.map((s) => (
          <div key={s.id} className={`rail-item${s.id === currentId ? " is-current" : ""}`}>
            <button className="rail-item__main" onClick={() => s.id !== currentId && switchTo(s.id)}>
              <span className="rail-item__title">
                {s.title ?? s.filename ?? t("common.untitled")}
              </span>
              <span className="rail-item__meta">
                {s.filename ? `${s.filename} · ` : ""}
                {formatRelative(s.created_at, i18n.language)}
              </span>
            </button>
            <button
              className="icon-btn rail-item__delete"
              onClick={() => void remove(s.id)}
              title={t("common.delete_session")}
              aria-label={t("common.delete_session")}
            >
              <Trash2 size={13} />
            </button>
          </div>
        ))}
      </div>

      <div className="rail__footer">
        <button
          className="icon-btn"
          onClick={() => setLang(language === "az" ? "en" : "az")}
          title={t("common.language")}
        >
          {language === "az" ? "EN" : "AZ"}
        </button>
        <button className="icon-btn" onClick={toggleTheme} title={t("common.theme")}>
          {theme === "light" ? <Moon size={15} /> : <Sun size={15} />}
        </button>
        <span className="rail__subtitle">{t("app.subtitle")}</span>
      </div>
    </nav>
  );
}
