import { useEffect } from "react";
import { useTranslation } from "react-i18next";

import { ChatView } from "./features/chat/ChatView";
import { Composer } from "./features/chat/Composer";
import { ProfileBand } from "./features/profile/ProfileBand";
import { SuggestionChips } from "./features/suggestions/SuggestionChips";
import { DropZone } from "./features/upload/DropZone";
import { SheetPicker } from "./features/upload/SheetPicker";
import { useSessionStore } from "./state/sessionStore";
import { useUiStore } from "./state/uiStore";

export default function App() {
  const { t } = useTranslation();
  const language = useUiStore((s) => s.language);
  const setLang = useUiStore((s) => s.setLang);
  const theme = useUiStore((s) => s.theme);
  const toggleTheme = useUiStore((s) => s.toggleTheme);
  const session = useSessionStore((s) => s.session);
  const init = useSessionStore((s) => s.init);

  useEffect(() => {
    void init(language);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const hasData = session?.has_data ?? false;

  return (
    <div className="shell">
      <header className="header">
        <span className="header__brand">
          <span className="header__dot" /> {t("app.title")}
        </span>
        <span className="header__side">
          <span className="header__subtitle">{t("app.subtitle")}</span>
          <button
            className="ghost-btn"
            onClick={() => setLang(language === "az" ? "en" : "az")}
            title={t("common.language")}
          >
            {language === "az" ? "EN" : "AZ"}
          </button>
          <button className="ghost-btn" onClick={toggleTheme}>
            {theme === "light" ? "◐" : "◑"}
          </button>
          <button
            className="ghost-btn"
            title={t("common.new_session")}
            onClick={() => {
              localStorage.removeItem("datasohbet.session");
              location.reload();
            }}
          >
            +
          </button>
        </span>
      </header>

      <main className="main">
        {hasData ? <ProfileBand /> : <DropZone />}
        <SheetPicker />
        {hasData && <SuggestionChips />}
        <ChatView />
      </main>

      <footer className="footer">
        <Composer />
      </footer>
    </div>
  );
}
