"use client";

import { useCallback, useState } from "react";
import { runWhatIf } from "@/lib/apiClient";
import { WhatIfNotUnderstood } from "@/lib/offline/whatIf";
import { useMatchStore } from "@/store/useMatchStore";
import type { WhatIfQueryRequest } from "@/types/match";

export function useWhatIfSimulator() {
  const fullState = useMatchStore((s) => s.fullState);
  const lang = useMatchStore((s) => s.lang);
  const activeWhatIf = useMatchStore((s) => s.activeWhatIf);
  const whatIfHistory = useMatchStore((s) => s.whatIfHistory);
  const pushWhatIfResult = useMatchStore((s) => s.pushWhatIfResult);
  const pinWhatIfToCharts = useMatchStore((s) => s.pinWhatIfToCharts);

  const [loading, setLoading] = useState(false);
  /** why the last question got no answer */
  const [notUnderstood, setNotUnderstood] = useState<WhatIfNotUnderstood | null>(null);

  const simulateQuestion = useCallback(
    async (question: string) => {
      if (!fullState || !question.trim()) return null;
      setLoading(true);
      setNotUnderstood(null);
      try {
        const res = await runWhatIf(fullState.match, {
          question: question.trim(),
          lang,
          added_time: fullState.match.added_time,
        });
        pushWhatIfResult(res);
        return res;
      } catch (err) {
        if (err instanceof WhatIfNotUnderstood) setNotUnderstood(err);
        else console.warn("What-If simulation failed.", err);
        return null;
      } finally {
        setLoading(false);
      }
    },
    [fullState, lang, pushWhatIfResult]
  );

  const simulateSliders = useCallback(
    async (overrides: Omit<WhatIfQueryRequest, "lang">) => {
      if (!fullState) return null;
      setLoading(true);
      try {
        const res = await runWhatIf(fullState.match, {
          ...overrides,
          lang,
          added_time: fullState.match.added_time,
        });
        pushWhatIfResult(res);
        return res;
      } catch (err) {
        console.warn("What-If simulation failed.", err);
        return null;
      } finally {
        setLoading(false);
      }
    },
    [fullState, lang, pushWhatIfResult]
  );

  return {
    loading,
    activeWhatIf,
    whatIfHistory,
    notUnderstood,
    simulateQuestion,
    simulateSliders,
    pinWhatIfToCharts,
  };
}
