import { create } from "zustand";

import { setLanguage } from "../i18n";
import type { Language } from "../api/types";

type Theme = "light" | "dark";

interface UiState {
  language: Language;
  theme: Theme;
  setLang: (lang: Language) => void;
  toggleTheme: () => void;
}

const storedTheme = (localStorage.getItem("datasohbet.theme") as Theme | null) ?? "light";
document.documentElement.dataset.theme = storedTheme;

export const useUiStore = create<UiState>((set) => ({
  language: (localStorage.getItem("datasohbet.lang") as Language | null) ?? "az",
  theme: storedTheme,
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
}));
