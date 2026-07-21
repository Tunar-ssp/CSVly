import { ChevronDown, FileClock, Moon, Plus, Sun } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { SessionInfo } from "../../api/types";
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

function SessionSwitcher() {
  const { t, i18n } = useTranslation();
  const currentId = useSessionStore((s) => s.session?.id);
  const [open, setOpen] = useState(false);
  const [sessions, setSessions] = useState<SessionInfo[] | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    api
      .listSessions()
      .then((list) => setSessions(list.filter((s) => s.has_data)))
      .catch(() => setSessions([]));
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [open]);

  return (
    <div className="session-switcher" ref={ref}>
      <button
        className="ghost-btn"
        onClick={() => setOpen((v) => !v)}
        title={t("common.session_history")}
        aria-label={t("common.session_history")}
      >
        <FileClock size={14} />
        <ChevronDown size={12} />
      </button>
      {open && (
        <div className="session-switcher__menu fade-in">
          {sessions === null && <div className="session-switcher__empty">…</div>}
          {sessions !== null && sessions.length === 0 && (
            <div className="session-switcher__empty">{t("common.no_sessions")}</div>
          )}
          {sessions?.map((s) => (
            <button
              key={s.id}
              className={`session-switcher__item${s.id === currentId ? " is-current" : ""}`}
              onClick={() => switchTo(s.id)}
            >
              <span className="session-switcher__name">{s.filename ?? t("common.untitled")}</span>
              <span className="session-switcher__date">
                {new Date(s.created_at).toLocaleDateString(i18n.language === "az" ? "az-Latn-AZ" : "en-US")}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function Header() {
  const { t } = useTranslation();
  const language = useUiStore((s) => s.language);
  const setLang = useUiStore((s) => s.setLang);
  const theme = useUiStore((s) => s.theme);
  const toggleTheme = useUiStore((s) => s.toggleTheme);

  return (
    <header className="header">
      <span className="header__brand">
        <span className="header__mark" aria-hidden="true">
          C
        </span>
        {t("app.title")}
      </span>
      <span className="header__side">
        <span className="header__subtitle">{t("app.subtitle")}</span>
        <SessionSwitcher />
        <button
          className="ghost-btn"
          onClick={() => setLang(language === "az" ? "en" : "az")}
          title={t("common.language")}
        >
          {language === "az" ? "EN" : "AZ"}
        </button>
        <button className="ghost-btn" onClick={toggleTheme} title={t("common.theme")}>
          {theme === "light" ? <Moon size={14} /> : <Sun size={14} />}
        </button>
        <button
          className="ghost-btn"
          title={t("common.new_session")}
          aria-label={t("common.new_session")}
          onClick={newSession}
        >
          <Plus size={14} />
        </button>
      </span>
    </header>
  );
}
