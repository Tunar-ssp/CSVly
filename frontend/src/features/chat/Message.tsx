/** Chat message renderers: user bubble, assistant card, error row. */

import { Check, Copy, RotateCcw } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { formatTime, paramsToStrings } from "../../lib/format";
import { renderMarkdown } from "../../lib/markdown";

// the model sometimes echoes the chart spec into its reply (fenced or bare
// JSON) even though the chart renders separately — drop such blocks, including
// ones still incomplete mid-stream
function stripChartJson(text: string): string {
  return text
    .replace(/```(?:json)?\s*\{[^`]*"series"[^`]*(?:```|$)/g, "")
    .replace(/\{\s*"type"\s*:\s*"[a-z]+"[\s\S]*?(?:\}\s*\]\s*\}|$)/g, "")
    .trimEnd();
}
import { useChatStore, type ChatItem } from "../../state/chatStore";
import { useSessionStore } from "../../state/sessionStore";
import { ChartRenderer } from "../charts/ChartRenderer";
import { AgentTrace } from "./AgentTrace";
import { CodeToggle } from "./CodeToggle";

export function UserMessage({ text }: { text: string }) {
  return (
    <div className="msg-row msg-row--user">
      <div className="msg msg--user">{text}</div>
    </div>
  );
}

export function AssistantMessage({
  item,
  isLast,
  regenerateText,
}: {
  item: Extract<ChatItem, { kind: "assistant" }>;
  isLast: boolean;
  regenerateText: string | null;
}) {
  const { t, i18n } = useTranslation();
  const send = useSessionStore((s) => s.send);
  const busy = useChatStore((s) => s.busy);
  const [copied, setCopied] = useState(false);

  const copy = () => {
    void navigator.clipboard.writeText(item.text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };

  const showActions = !item.streaming && item.text.length > 0;

  return (
    <div className="msg-row msg-row--assistant fade-in">
      <span className="msg__avatar" aria-hidden="true">
        C
      </span>
      <div className="msg msg--assistant">
        <div className="msg__head">
          <span className="msg__author">{t("app.title")}</span>
          <span className="msg__time">{formatTime(item.createdAt, i18n.language)}</span>
        </div>
        <AgentTrace trace={item.trace} streaming={item.streaming} />
        {item.text && (
          <div
            className={`msg__text md${item.streaming ? " md--streaming" : ""}`}
            dangerouslySetInnerHTML={{ __html: renderMarkdown(stripChartJson(item.text)) }}
          />
        )}
        {item.streaming && !item.text && item.trace.length === 0 && (
          <p className="msg__status">{t("chat.thinking")}</p>
        )}
        {item.chart && <ChartRenderer spec={item.chart} />}
        {item.code && <CodeToggle code={item.code} output={item.codeOutput} />}
        {showActions && (
          <div className="msg__actions">
            <button className="msg__action" onClick={copy}>
              {copied ? <Check size={12} /> : <Copy size={12} />}
              {copied ? t("chat.copied") : t("chat.copy_message")}
            </button>
            {isLast && regenerateText && (
              <button
                className="msg__action"
                disabled={busy}
                onClick={() => void send(regenerateText)}
              >
                <RotateCcw size={12} /> {t("chat.regenerate")}
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export function ErrorMessage({ item }: { item: Extract<ChatItem, { kind: "error" }> }) {
  const { t } = useTranslation();
  const send = useSessionStore((s) => s.send);
  const busy = useChatStore((s) => s.busy);
  return (
    <div className="msg msg--error fade-in">
      <span>{t(`errors.${item.key}`, paramsToStrings(item.params))}</span>
      {item.retryText && (
        <button
          className="link-btn msg--error__retry"
          disabled={busy}
          onClick={() => void send(item.retryText as string)}
        >
          <RotateCcw size={12} /> {t("errors.retry")}
        </button>
      )}
    </div>
  );
}
