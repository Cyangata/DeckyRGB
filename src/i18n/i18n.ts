import de from "./locales/de.json";
import en from "./locales/en.json";
import es from "./locales/es.json";
import fr from "./locales/fr.json";
import it from "./locales/it.json";
import ja from "./locales/ja.json";
import pt from "./locales/pt.json";
import zhCN from "./locales/zh-CN.json";

export type LocaleKey = keyof typeof en;
type Dictionary = Record<LocaleKey, string>;

const LOCALES: Record<string, Dictionary> = {
  en,
  es,
  pt,
  fr,
  de,
  it,
  ja,
  "zh-CN": zhCN,
};

let activeLocale = "en";

export function normalizeLocale(raw: string | null | undefined): string {
  if (!raw) return "en";
  const lowered = raw.trim().toLowerCase();
  const steamMap: Record<string, string> = {
    english: "en",
    spanish: "es",
    latam: "es",
    portuguese: "pt",
    brazilian: "pt",
    french: "fr",
    german: "de",
    italian: "it",
    japanese: "ja",
    schinese: "zh-CN",
    tchinese: "zh-CN",
  };
  if (steamMap[lowered]) return steamMap[lowered]!;
  if (lowered.startsWith("zh")) return "zh-CN";
  const short = lowered.split(/[-_]/)[0] ?? "en";
  return LOCALES[short] ? short : "en";
}

export function setLocale(raw: string): string {
  activeLocale = normalizeLocale(raw);
  return activeLocale;
}

export function getLocale(): string {
  return activeLocale;
}

export function t(key: LocaleKey, vars?: Record<string, string | number>): string {
  const dict = LOCALES[activeLocale] ?? en;
  let text = dict[key] ?? en[key] ?? String(key);
  if (vars) {
    for (const [k, v] of Object.entries(vars)) {
      text = text.replace(new RegExp(`\\{${k}\\}`, "g"), String(v));
    }
  }
  return text;
}
