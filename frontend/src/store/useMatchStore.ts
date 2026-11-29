import { create } from "zustand";
import type {
  Language,
  MatchFullStateResponse,
  MatchSummary,
  TrajectoryQueryResult,
  WhatIfSimulationResponse,
} from "@/types/match";
import { localTrQuery } from "@/lib/localEngineFallback";

export type HeatmapZoom = "11x11" | "6x6";
export type HeatmapDisplayMode = "live" | "whatif" | "delta";

interface MatchStoreState {
  lang: Language;
  setLang: (lang: Language) => void;

  matches: MatchSummary[];
  setMatches: (matches: MatchSummary[]) => void;

  fullState: MatchFullStateResponse | null;
  setFullState: (state: MatchFullStateResponse) => void;

  scrubbedMinute: number | null;
  scrubbedQuery: TrajectoryQueryResult | null;
  setScrubbedMinute: (minute: number | null) => void;

  activeWhatIf: WhatIfSimulationResponse | null;
  whatIfHistory: WhatIfSimulationResponse[];
  pushWhatIfResult: (res: WhatIfSimulationResponse) => void;
  pinWhatIfToCharts: (res: WhatIfSimulationResponse | null) => void;

  heatmapZoom: HeatmapZoom;
  setHeatmapZoom: (zoom: HeatmapZoom) => void;

  heatmapMode: HeatmapDisplayMode;
  setHeatmapMode: (mode: HeatmapDisplayMode) => void;
}

export const useMatchStore = create<MatchStoreState>((set, get) => ({
  lang: "vi",
  setLang: (lang) => set({ lang }),

  matches: [],
  setMatches: (matches) => set({ matches }),

  fullState: null,
  setFullState: (state) => {
    const prevId = get().fullState?.match.match_id;
    if (prevId && prevId !== state.match.match_id) {
      set({
        fullState: state,
        scrubbedMinute: null,
        scrubbedQuery: null,
        activeWhatIf: null,
        whatIfHistory: [],
        heatmapMode: "live",
      });
    } else {
      set({ fullState: state });
    }
  },

  scrubbedMinute: null,
  scrubbedQuery: null,
  setScrubbedMinute: (minute) => {
    const fs = get().fullState;
    if (minute === null || !fs) {
      set({ scrubbedMinute: null, scrubbedQuery: null });
      return;
    }
    // Infer historical state from events up to `minute` for instant 60fps scrubbing
    let hG = 0;
    let aG = 0;
    let hR = 0;
    let aR = 0;
    for (const ev of fs.events) {
      if (ev.minute + ev.added_minute <= minute + 1e-6) {
        if (ev.type === "goal") {
          if (ev.team === "home") hG++;
          else aG++;
        } else {
          if (ev.team === "home") hR++;
          else aR++;
        }
      }
    }
    if (fs.events.length === 0 && Math.abs(minute - fs.match.current_minute) < 1e-3) {
      hG = fs.match.state.home_goals;
      aG = fs.match.state.away_goals;
      hR = fs.match.state.home_reds;
      aR = fs.match.state.away_reds;
    }
    const q = localTrQuery({
      minute,
      lambdaHomePre: fs.match.lambda_home_pre,
      lambdaAwayPre: fs.match.lambda_away_pre,
      homeGoals: hG,
      awayGoals: aG,
      homeReds: hR,
      awayReds: aR,
      totalMinutes: fs.match.total_minutes,
      addedTime: fs.match.added_time,
    });
    set({ scrubbedMinute: minute, scrubbedQuery: q });
  },

  activeWhatIf: null,
  whatIfHistory: [],
  pushWhatIfResult: (res) =>
    set((state) => ({
      activeWhatIf: res,
      whatIfHistory: [res, ...state.whatIfHistory.slice(0, 14)],
      heatmapMode: "whatif",
    })),
  pinWhatIfToCharts: (res) =>
    set({
      activeWhatIf: res,
      heatmapMode: res ? "whatif" : "live",
    }),

  heatmapZoom: "11x11",
  setHeatmapZoom: (heatmapZoom) => set({ heatmapZoom }),

  heatmapMode: "live",
  setHeatmapMode: (heatmapMode) => set({ heatmapMode }),
}));
