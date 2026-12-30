import { describe, expect, it } from "vitest";
import type { KeyValueStorage } from "@/lib/local/store";
import { loadPreferences, savePreferences } from "./preferences";

function memory(initial?: string): KeyValueStorage {
  const map = new Map<string, string>(initial === undefined ? [] : [["liveprob.preferences.v1", initial]]);
  return {
    get length() {
      return map.size;
    },
    key: (i) => [...map.keys()][i] ?? null,
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => void map.set(k, v),
    removeItem: (k) => void map.delete(k),
  };
}

describe("the viewer's language and level of detail", () => {
  it("are remembered, each on its own", () => {
    const store = memory();
    expect(loadPreferences(store)).toEqual({});
    savePreferences({ lang: "en" }, store);
    savePreferences({ showProMetrics: false }, store);
    expect(loadPreferences(store)).toEqual({ lang: "en", showProMetrics: false });
  });

  it("are the defaults when what is saved cannot be read, or there is no storage", () => {
    for (const saved of ["not json", "null", '{"lang":"fr","showProMetrics":"yes"}']) {
      expect(loadPreferences(memory(saved))).toEqual({});
    }
    savePreferences({ lang: "en" }, null);
    expect(loadPreferences(null)).toEqual({});
  });
});
