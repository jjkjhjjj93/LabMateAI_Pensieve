// i18n: 한국어 문장을 키로 쓰는 gettext 방식. 한국어는 키가 곧 표시 문구이며,
// 다른 언어는 i18n/<lang>.json 에 "한국어 문장": "번역" 을 추가하면 된다(없는 키는 한국어로 표시).
import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import en from "./en.json";
import ko from "./ko.json";

const saved = (() => { try { return localStorage.getItem("pensieve.lang"); } catch { return null; } })();

i18n.use(initReactI18next).init({
  resources: { ko: { translation: ko }, en: { translation: en } },
  lng: saved || "ko",
  fallbackLng: "ko",
  keySeparator: false,
  nsSeparator: false,
  returnEmptyString: false,
  interpolation: { escapeValue: false },
});

export function setLanguage(lang: string) {
  i18n.changeLanguage(lang);
  document.documentElement.lang = lang;
  try { localStorage.setItem("pensieve.lang", lang); } catch { /* 저장 실패는 무시 */ }
}

export default i18n;
