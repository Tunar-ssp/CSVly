/** Empty-chat hero: title, hint, and suggested questions as cards. */

import { RotateCcw, Sparkles } from "lucide-react";
import { useTranslation } from "react-i18next";

import { useChatStore } from "../../state/chatStore";
import { useSessionStore } from "../../state/sessionStore";
import { Recipes } from "./Recipes";

export function EmptyState() {
  const { t } = useTranslation();
  const session = useSessionStore((s) => s.session);
  const send = useSessionStore((s) => s.send);
  const reload = useSessionStore((s) => s.reloadSuggestions);
  const suggestions = useChatStore((s) => s.suggestions);
  const state = useChatStore((s) => s.suggestionsState);
  const busy = useChatStore((s) => s.busy);

  const hasData = session?.has_data ?? false;

  return (
    <div className="chat-empty fade-in">
      <p className="chat-empty__title">
        {hasData ? t("chat.empty_title_data") : t("chat.empty_title_nodata")}
      </p>
      <p className="chat-empty__hint">
        {hasData ? t("chat.empty_hint_data") : t("chat.empty_hint_nodata")}
      </p>

      {hasData && (
        <div className="suggestion-grid">
          {state === "loading" &&
            [0, 1, 2, 3].map((i) => <div key={i} className="suggestion-card skeleton" />)}
          {state === "ready" &&
            suggestions.slice(0, 4).map((q) => (
              <button
                key={q}
                className="suggestion-card fade-in"
                disabled={busy}
                onClick={() => void send(q)}
              >
                <Sparkles size={14} className="suggestion-card__icon" />
                <span>{q}</span>
              </button>
            ))}
          {state === "error" && (
            <button className="suggestion-card suggestion-card--retry" onClick={() => void reload()}>
              <RotateCcw size={14} className="suggestion-card__icon" />
              <span>{t("chat.suggestions_retry")}</span>
            </button>
          )}
        </div>
      )}
      {hasData && <Recipes />}
    </div>
  );
}
