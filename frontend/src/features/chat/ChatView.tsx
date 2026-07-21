import { ArrowDown, Check, Copy, RotateCcw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { formatTime, paramsToStrings } from "../../lib/format";
import { renderMarkdown } from "../../lib/markdown";
import { useChatStore, type ChatItem } from "../../state/chatStore";
import { useSessionStore } from "../../state/sessionStore";
import { ChartRenderer } from "../charts/ChartRenderer";
import { VersionDivider } from "../versions/VersionDivider";
import { CodeToggle } from "./CodeToggle";
import { ConfirmCard } from "./ConfirmCard";

function AssistantMessage({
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
    <div className="msg msg--assistant fade-in">
      <div className="msg__head">
        <span className="msg__author">{t("app.title")}</span>
        <span className="msg__time">{formatTime(item.createdAt, i18n.language)}</span>
      </div>
      {item.text && (
        <div
          className="msg__text md"
          dangerouslySetInnerHTML={{ __html: renderMarkdown(item.text) }}
        />
      )}
      {item.toolStatus && (
        <p className="msg__status">{t("chat.running_tool", { tool: item.toolStatus })}</p>
      )}
      {item.streaming && !item.text && !item.toolStatus && (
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
  );
}

function Item({
  item,
  isLastAssistant,
  regenerateText,
}: {
  item: ChatItem;
  isLastAssistant: boolean;
  regenerateText: string | null;
}) {
  switch (item.kind) {
    case "user":
      return (
        <div className="msg-row msg-row--user">
          <div className="msg msg--user">{item.text}</div>
        </div>
      );
    case "assistant":
      return (
        <AssistantMessage item={item} isLast={isLastAssistant} regenerateText={regenerateText} />
      );
    case "confirmation":
      return <ConfirmCard payload={item.payload} state={item.state} />;
    case "version":
      return <VersionDivider payload={item.payload} />;
    case "error":
      return <ErrorItem item={item} />;
  }
}

function ErrorItem({ item }: { item: Extract<ChatItem, { kind: "error" }> }) {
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

export function ChatView() {
  const { t } = useTranslation();
  const items = useChatStore((s) => s.items);
  const busy = useChatStore((s) => s.busy);
  const session = useSessionStore((s) => s.session);
  const bottom = useRef<HTMLDivElement>(null);
  const scrollRoot = useRef<HTMLDivElement>(null);
  const [pinnedToBottom, setPinnedToBottom] = useState(true);

  useEffect(() => {
    if (pinnedToBottom) bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [items, pinnedToBottom]);

  useEffect(() => {
    const sentinel = bottom.current;
    if (!sentinel) return;
    const observer = new IntersectionObserver(
      ([entry]) => setPinnedToBottom(entry.isIntersecting),
      { threshold: 1 },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, []);

  const lastAssistantId = [...items].reverse().find((i) => i.kind === "assistant")?.id;

  const regenerateTextFor = (item: ChatItem): string | null => {
    const idx = items.indexOf(item);
    for (let i = idx - 1; i >= 0; i--) {
      const candidate = items[i];
      if (candidate.kind === "user") return candidate.text;
    }
    return null;
  };

  if (items.length === 0) {
    return (
      <div className="chat-empty fade-in">
        <p className="chat-empty__title">
          {session?.has_data ? t("chat.empty_title_data") : t("chat.empty_title_nodata")}
        </p>
        <p className="chat-empty__hint">
          {session?.has_data ? t("chat.empty_hint_data") : t("chat.empty_hint_nodata")}
        </p>
      </div>
    );
  }

  return (
    <div className="chat-view-wrap">
      <div className="chat-view" ref={scrollRoot}>
        {items.map((item) => (
          <Item
            key={item.id}
            item={item}
            isLastAssistant={item.kind === "assistant" && item.id === lastAssistantId}
            regenerateText={item.kind === "assistant" ? regenerateTextFor(item) : null}
          />
        ))}
        <div ref={bottom} />
      </div>
      {!pinnedToBottom && (
        <button
          className="scroll-to-bottom fade-in"
          onClick={() => bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" })}
        >
          <ArrowDown size={13} /> {busy ? t("chat.thinking") : ""}
        </button>
      )}
    </div>
  );
}
