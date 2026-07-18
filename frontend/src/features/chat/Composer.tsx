import { useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

import { useChatStore } from "../../state/chatStore";
import { useSessionStore } from "../../state/sessionStore";

export function Composer() {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const busy = useChatStore((s) => s.busy);
  const hasData = useSessionStore((s) => s.session?.has_data ?? false);
  const send = useSessionStore((s) => s.send);

  const submit = () => {
    const value = text.trim();
    if (!value || busy || !hasData) return;
    setText("");
    void send(value);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="composer">
      <textarea
        className="composer__input"
        rows={1}
        placeholder={t("chat.placeholder")}
        value={text}
        disabled={!hasData}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKeyDown}
      />
      <button
        className="composer__send"
        onClick={submit}
        disabled={busy || !hasData || !text.trim()}
        aria-label={t("chat.send")}
      >
        ➤
      </button>
    </div>
  );
}
