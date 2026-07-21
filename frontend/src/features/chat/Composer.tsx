import { BrainCircuit, FileSpreadsheet, Loader2, Paperclip, Send, Square, Zap } from "lucide-react";
import { useRef, useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

import { useChatStore } from "../../state/chatStore";
import { useSessionStore } from "../../state/sessionStore";
import { useUiStore } from "../../state/uiStore";

const ACCEPT = ".csv,.tsv,.txt,.xlsx,.xls,.xlsm,.parquet";

export function Composer() {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const busy = useChatStore((s) => s.busy);
  const send = useSessionStore((s) => s.send);
  const stopTurn = useSessionStore((s) => s.stopTurn);
  const uploadFile = useSessionStore((s) => s.uploadFile);
  const uploading = useSessionStore((s) => s.uploading);
  const session = useSessionStore((s) => s.session);
  const chatMode = useUiStore((s) => s.chatMode);
  const toggleChatMode = useUiStore((s) => s.toggleChatMode);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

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
    <div className="composer-wrap">
      {session?.has_data && session.filename && (
        <button
          className="dataset-chip"
          onClick={() => fileRef.current?.click()}
          disabled={uploading || busy}
          title={t("chat.attach")}
        >
          <FileSpreadsheet size={12} />
          <span className="dataset-chip__name">{session.filename}</span>
          <span className="dataset-chip__version">v{session.current_version}</span>
        </button>
      )}
      <div className="composer">
      <input
        ref={fileRef}
        type="file"
        accept={ACCEPT}
        hidden
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) void uploadFile(file);
          e.target.value = "";
        }}
      />
      <button
        className="composer__attach"
        onClick={() => fileRef.current?.click()}
        disabled={uploading || busy}
        title={t("chat.attach")}
        aria-label={t("chat.attach")}
      >
        {uploading ? <Loader2 size={16} className="spin" /> : <Paperclip size={16} />}
      </button>
      <button
        className={`mode-toggle${chatMode === "deep" ? " mode-toggle--deep" : ""}`}
        onClick={toggleChatMode}
        disabled={busy}
        title={chatMode === "deep" ? t("chat.mode_deep_hint") : t("chat.mode_fast_hint")}
        aria-label={t("chat.mode_toggle")}
      >
        {chatMode === "deep" ? <BrainCircuit size={13} /> : <Zap size={13} />}
        {chatMode === "deep" ? t("chat.mode_deep") : t("chat.mode_fast")}
      </button>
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
      <p className="composer-hint">{t("chat.enter_hint")}</p>
    </div>
  );
}
