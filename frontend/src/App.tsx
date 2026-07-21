import { FileUp, PanelLeftOpen, PanelRightClose, PanelRightOpen } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent } from "react";
import { useTranslation } from "react-i18next";

import { ChatView } from "./features/chat/ChatView";
import { Composer } from "./features/chat/Composer";
import { NavRail } from "./features/layout/NavRail";
import { SidePanel } from "./features/sidebar/SidePanel";
import { SuggestionChips } from "./features/suggestions/SuggestionChips";
import { DropZone } from "./features/upload/DropZone";
import { SheetPicker } from "./features/upload/SheetPicker";
import { useSessionStore } from "./state/sessionStore";
import { useUiStore } from "./state/uiStore";

export default function App() {
  const { t } = useTranslation();
  const language = useUiStore((s) => s.language);
  const session = useSessionStore((s) => s.session);
  const init = useSessionStore((s) => s.init);
  const railCollapsed = useUiStore((s) => s.railCollapsed);
  const toggleRail = useUiStore((s) => s.toggleRail);
  const panelCollapsed = useUiStore((s) => s.sidebarCollapsed);
  const togglePanel = useUiStore((s) => s.toggleSidebar);
  const uploadFile = useSessionStore((s) => s.uploadFile);
  const [dragOver, setDragOver] = useState(false);
  const dragDepth = useRef(0);

  useEffect(() => {
    void init(language);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const hasData = session?.has_data ?? false;

  const onDragEnter = (e: DragEvent) => {
    if (!hasData || !e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    dragDepth.current += 1;
    setDragOver(true);
  };
  const onDragLeave = () => {
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (dragDepth.current === 0) setDragOver(false);
  };
  const onDrop = (e: DragEvent) => {
    if (!hasData) return;
    e.preventDefault();
    dragDepth.current = 0;
    setDragOver(false);
    const file = e.dataTransfer.files[0];
    if (file) void uploadFile(file);
  };

  return (
    <div className="app">
      {!railCollapsed && <NavRail />}

      <div className="app-main">
        <div className="app-topbar">
          {railCollapsed && (
            <button
              className="icon-btn"
              onClick={toggleRail}
              title={t("common.toggle_sidebar")}
              aria-label={t("common.toggle_sidebar")}
            >
              <PanelLeftOpen size={16} />
            </button>
          )}
          <span className="app-topbar__title">
            {hasData ? (session?.filename ?? "") : t("app.subtitle")}
          </span>
          {hasData && (
            <button
              className="icon-btn app-topbar__panel"
              onClick={togglePanel}
              title={t("common.toggle_data_panel")}
              aria-label={t("common.toggle_data_panel")}
            >
              {panelCollapsed ? <PanelRightOpen size={16} /> : <PanelRightClose size={16} />}
            </button>
          )}
        </div>

        <div
          className="app-body"
          onDragEnter={onDragEnter}
          onDragOver={(e) => hasData && e.preventDefault()}
          onDragLeave={onDragLeave}
          onDrop={onDrop}
        >
          {dragOver && (
            <div className="drop-overlay" aria-hidden="true">
              <FileUp size={28} />
              <span>{t("upload.drop_title")}</span>
            </div>
          )}
          <div className="chat-column">
            <main className="main">
              {!hasData && <DropZone />}
              <SheetPicker />
              {hasData && <SuggestionChips />}
              <ChatView />
            </main>
            <footer className="footer">
              <Composer />
            </footer>
          </div>
          {hasData && !panelCollapsed && <SidePanel />}
        </div>
      </div>
    </div>
  );
}
