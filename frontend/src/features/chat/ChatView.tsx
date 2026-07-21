/** Chat timeline: scroll management + item dispatch. Rendering lives in Message.tsx. */

import { ArrowDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useChatStore, type ChatItem } from "../../state/chatStore";
import { VersionDivider } from "../versions/VersionDivider";
import { ConfirmCard } from "./ConfirmCard";
import { EmptyState } from "./EmptyState";
import { AssistantMessage, ErrorMessage, UserMessage } from "./Message";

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
      return <UserMessage text={item.text} />;
    case "assistant":
      return (
        <AssistantMessage item={item} isLast={isLastAssistant} regenerateText={regenerateText} />
      );
    case "confirmation":
      return <ConfirmCard payload={item.payload} state={item.state} />;
    case "version":
      return <VersionDivider payload={item.payload} />;
    case "error":
      return <ErrorMessage item={item} />;
  }
}

export function ChatView() {
  const { t } = useTranslation();
  const items = useChatStore((s) => s.items);
  const busy = useChatStore((s) => s.busy);
  const bottom = useRef<HTMLDivElement>(null);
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

  if (items.length === 0) return <EmptyState />;

  return (
    <div className="chat-view-wrap">
      <div className="chat-view">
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
