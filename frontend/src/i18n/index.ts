import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import az from "./az.json";
import en from "./en.json";

const stored = localStorage.getItem("datasohbet.lang");
const initial = stored === "en" || stored === "az" ? stored : "az";

void i18n.use(initReactI18next).init({
  resources: {
    az: { translation: az },
    en: { translation: en },
  },
  lng: initial,
  fallbackLng: "en",
  interpolation: { escapeValue: false },
  returnEmptyString: false,
});

export function setLanguage(lang: "az" | "en"): void {
  localStorage.setItem("datasohbet.lang", lang);
  void i18n.changeLanguage(lang);
  document.documentElement.lang = lang;
}

export default i18n;
