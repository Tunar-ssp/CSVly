import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";

import { paramsToStrings } from "../../lib/format";
import { renderMarkdown } from "../../lib/markdown";
import { useChatStore, type ChatItem } from "../../state/chatStore";
import { ChartRenderer } from "../charts/ChartRenderer";
import { VersionDivider } from "../versions/VersionDivider";
import { CodeToggle } from "./CodeToggle";
import { ConfirmCard } from "./ConfirmCard";

function Item({ item }: { item: ChatItem }) {
  const { t } = useTranslation();
  switch (item.kind) {
    case "user":
      return (
        <div className="msg-row msg-row--user">
          <div className="msg msg--user">{item.text}</div>
        </div>
      );
    case "assistant":
      return (
        <div className="msg msg--assistant fade-in">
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
        </div>
      );
    case "confirmation":
      return <ConfirmCard payload={item.payload} state={item.state} />;
    case "version":
      return <VersionDivider payload={item.payload} />;
    case "error":
      return (
        <div className="msg msg--error fade-in">
          {t(`errors.${item.key}`, paramsToStrings(item.params))}
        </div>
      );
  }
}

export function ChatView() {
  const items = useChatStore((s) => s.items);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [items]);

  return (
    <div className="chat-view">
      {items.map((item) => (
        <Item key={item.id} item={item} />
      ))}
      <div ref={bottom} />
    </div>
  );
}
