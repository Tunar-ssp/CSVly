import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { useEffect } from "react";
import { useTranslation } from "react-i18next";

import { ChatView } from "./features/chat/ChatView";
import { Composer } from "./features/chat/Composer";
import { Header } from "./features/layout/Header";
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
  const sidebarCollapsed = useUiStore((s) => s.sidebarCollapsed);
  const toggleSidebar = useUiStore((s) => s.toggleSidebar);

  useEffect(() => {
    void init(language);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const hasData = session?.has_data ?? false;

  return (
    <div className="shell">
      <Header />

      {hasData ? (
        <div className={`workspace${sidebarCollapsed ? " workspace--collapsed" : ""}`}>
          {!sidebarCollapsed && <SidePanel />}
          <button
            className="sidebar-toggle"
            onClick={toggleSidebar}
            title={t("common.toggle_sidebar")}
            aria-label={t("common.toggle_sidebar")}
          >
            {sidebarCollapsed ? <PanelLeftOpen size={15} /> : <PanelLeftClose size={15} />}
          </button>
          <div className="chat-column">
            <main className="main">
              <SuggestionChips />
              <ChatView />
            </main>
            <footer className="footer">
              <Composer />
            </footer>
          </div>
        </div>
      ) : (
        <>
          <main className="main">
            <DropZone />
            <SheetPicker />
            <ChatView />
          </main>
          <footer className="footer">
            <Composer />
          </footer>
        </>
      )}
    </div>
  );
}
