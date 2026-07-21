import { Send, Square } from "lucide-react";
import { useRef, useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

import { useChatStore } from "../../state/chatStore";
import { useSessionStore } from "../../state/sessionStore";

export function Composer() {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const busy = useChatStore((s) => s.busy);
  const send = useSessionStore((s) => s.send);
  const stopTurn = useSessionStore((s) => s.stopTurn);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const autoGrow = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  };

  const submit = () => {
    const value = text.trim();
    if (!value || busy) return;
    setText("");
    requestAnimationFrame(autoGrow);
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
        ref={textareaRef}
        className="composer__input"
        rows={1}
        placeholder={t("chat.placeholder")}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          autoGrow();
        }}
        onKeyDown={onKeyDown}
      />
      {busy ? (
        <button
          className="composer__send composer__send--stop"
          onClick={() => void stopTurn()}
          aria-label={t("chat.stop")}
          title={t("chat.stop")}
        >
          <Square size={15} fill="currentColor" />
        </button>
      ) : (
        <button
          className="composer__send"
          onClick={submit}
          disabled={!text.trim()}
          aria-label={t("chat.send")}
        >
          <Send size={16} />
        </button>
      )}
    </div>
  );
}
