"use client";

import { useEffect, useLayoutEffect } from "react";
import { loadPreferences } from "@/lib/preferences";
import { useMatchStore } from "@/store/useMatchStore";

/** Applies the saved language and level of detail once the page is up (the server renders the defaults). */
export function PreferencesLoader() {
  const lang = useMatchStore((s) => s.lang);
  useLayoutEffect(() => {
    useMatchStore.setState(loadPreferences());
  }, []);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  return null;
}
