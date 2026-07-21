import { create } from "zustand";

import { setLanguage } from "../i18n";
import type { Language } from "../api/types";

type Theme = "light" | "dark";
export type ChatMode = "fast" | "deep";

interface UiState {
  language: Language;
  theme: Theme;
  sidebarCollapsed: boolean;
  railCollapsed: boolean;
  chatMode: ChatMode;
  setLang: (lang: Language) => void;
  toggleTheme: () => void;
  toggleSidebar: () => void;
  toggleRail: () => void;
  toggleChatMode: () => void;
}

const storedTheme = (localStorage.getItem("datasohbet.theme") as Theme | null) ?? "light";
document.documentElement.dataset.theme = storedTheme;

export const useUiStore = create<UiState>((set) => ({
  language: (localStorage.getItem("datasohbet.lang") as Language | null) ?? "az",
  theme: storedTheme,
  sidebarCollapsed: localStorage.getItem("datasohbet.sidebarCollapsed") === "1",
  railCollapsed: localStorage.getItem("datasohbet.railCollapsed") === "1",
  chatMode: (localStorage.getItem("datasohbet.chatMode") as ChatMode | null) ?? "fast",
  setLang: (lang) => {
    setLanguage(lang);
    set({ language: lang });
  },
  toggleTheme: () =>
    set((state) => {
      const theme: Theme = state.theme === "light" ? "dark" : "light";
      localStorage.setItem("datasohbet.theme", theme);
      document.documentElement.dataset.theme = theme;
      return { theme };
    }),
  toggleSidebar: () =>
    set((state) => {
      const next = !state.sidebarCollapsed;
      localStorage.setItem("datasohbet.sidebarCollapsed", next ? "1" : "0");
      return { sidebarCollapsed: next };
    }),
  toggleRail: () =>
    set((state) => {
      const next = !state.railCollapsed;
      localStorage.setItem("datasohbet.railCollapsed", next ? "1" : "0");
      return { railCollapsed: next };
    }),
  toggleChatMode: () =>
    set((state) => {
      const chatMode: ChatMode = state.chatMode === "fast" ? "deep" : "fast";
      localStorage.setItem("datasohbet.chatMode", chatMode);
      return { chatMode };
    }),
}));
