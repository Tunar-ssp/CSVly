import { create } from "zustand";

import { setLanguage } from "../i18n";
import type { Language } from "../api/types";

type Theme = "light" | "dark";

interface UiState {
  language: Language;
  theme: Theme;
  sidebarCollapsed: boolean;
  railCollapsed: boolean;
  setLang: (lang: Language) => void;
  toggleTheme: () => void;
  toggleSidebar: () => void;
  toggleRail: () => void;
}

const storedTheme = (localStorage.getItem("datasohbet.theme") as Theme | null) ?? "light";
document.documentElement.dataset.theme = storedTheme;

export const useUiStore = create<UiState>((set) => ({
  language: (localStorage.getItem("datasohbet.lang") as Language | null) ?? "az",
  theme: storedTheme,
  sidebarCollapsed: localStorage.getItem("datasohbet.sidebarCollapsed") === "1",
  railCollapsed: localStorage.getItem("datasohbet.railCollapsed") === "1",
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
}));
