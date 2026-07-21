import { useTranslation } from "react-i18next";

import { Recipes } from "../chat/Recipes";
import { useChatStore } from "../../state/chatStore";
import { useSessionStore } from "../../state/sessionStore";

export function SuggestionChips() {
  const { t } = useTranslation();
  const suggestions = useChatStore((s) => s.suggestions);
  const busy = useChatStore((s) => s.busy);
  const hasMessages = useChatStore((s) => s.items.length > 0);
  const send = useSessionStore((s) => s.send);

  // the empty state renders suggestions as cards; chips only accompany a live chat
  if (suggestions.length === 0 || !hasMessages) return null;
  return (
    <div className="suggestions fade-in">
      <p className="suggestions__title">{t("chat.suggestions_title")}</p>
      <div className="chip-row">
        {suggestions.map((q) => (
          <button key={q} className="chip" disabled={busy} onClick={() => void send(q)}>
            {q}
          </button>
        ))}
        <Recipes compact />
      </div>
    </div>
  );
}
