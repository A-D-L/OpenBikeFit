// All interface text goes through t(): French first, English later (issue #30).
import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import fr from "./fr.json";

export const SUPPORTED_LANGUAGES = ["fr"] as const;

void i18n.use(initReactI18next).init({
  resources: { fr: { translation: fr } },
  lng: "fr",
  fallbackLng: "fr",
  interpolation: { escapeValue: false }, // React already escapes
  returnNull: false,
});

export default i18n;
