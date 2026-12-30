// The language and level of detail this viewer chose, remembered on this device.
import { browserStorage, type KeyValueStorage } from "@/lib/local/store";
import type { Language } from "@/types/match";

const KEY = "liveprob.preferences.v1";

export interface Preferences {
  lang: Language;
  showProMetrics: boolean;
}

/** What was chosen before (nothing for a first visit or an unreadable entry). */
export function loadPreferences(storage: KeyValueStorage | null = browserStorage()): Partial<Preferences> {
  try {
    const saved = JSON.parse(storage?.getItem(KEY) ?? "{}") as Partial<Record<keyof Preferences, unknown>> | null;
    return {
      ...(saved?.lang === "vi" || saved?.lang === "en" ? { lang: saved.lang } : {}),
      ...(typeof saved?.showProMetrics === "boolean" ? { showProMetrics: saved.showProMetrics } : {}),
    };
  } catch {
    return {};
  }
}

export function savePreferences(chosen: Partial<Preferences>, storage: KeyValueStorage | null = browserStorage()): void {
  try {
    storage?.setItem(KEY, JSON.stringify({ ...loadPreferences(storage), ...chosen }));
  } catch {
    // storage full or blocked: the choice lasts until the app closes
  }
}
