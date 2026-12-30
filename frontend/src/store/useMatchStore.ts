import { create } from "zustand";
import type {
  AlertRuleResponse,
  BroadcastCasterDeskResponse,
  ChainedWhatIfResponse,
  CoachDecisionLabResponse,
  Language,
  MatchAnalyticsResponse,
  MatchFullStateResponse,
  MatchSummary,
  TeamSide,
  TrajectoryQueryResult,
  WhatIfSimulationResponse,
} from "@/types/match";
import { fetchTrajectoryQuery } from "@/lib/apiClient";
import { savePreferences } from "@/lib/preferences";

const SCRUB_DEBOUNCE_MS = 80;

// The scrubber fires on every pointer move: one request in flight at a time, the latest minute wins
let scrubTimer: ReturnType<typeof setTimeout> | null = null;
let scrubAbort: AbortController | null = null;
let scrubSeq = 0;

function cancelScrubQuery(): void {
  scrubSeq += 1;
  if (scrubTimer !== null) clearTimeout(scrubTimer);
  scrubTimer = null;
  scrubAbort?.abort();
  scrubAbort = null;
}

export type HeatmapZoom = "11x11" | "6x6";
export type HeatmapDisplayMode = "live" | "whatif" | "delta";
export type DashboardWorkspaceTab = "overview" | "coach" | "broadcast" | "knockout" | "methodology";

interface MatchStoreState {
  lang: Language;
  setLang: (lang: Language) => void;

  showProMetrics: boolean;
  setShowProMetrics: (show: boolean) => void;

  matches: MatchSummary[];
  setMatches: (matches: MatchSummary[]) => void;

  fullState: MatchFullStateResponse | null;
  setFullState: (state: MatchFullStateResponse) => void;

  workspaceTab: DashboardWorkspaceTab;
  setWorkspaceTab: (tab: DashboardWorkspaceTab) => void;

  coachFocusSide: TeamSide;
  setCoachFocusSide: (side: TeamSide) => void;

  coachLab: CoachDecisionLabResponse | null;
  setCoachLab: (lab: CoachDecisionLabResponse | null) => void;

  broadcastDesk: BroadcastCasterDeskResponse | null;
  setBroadcastDesk: (desk: BroadcastCasterDeskResponse | null) => void;

  analytics: MatchAnalyticsResponse | null;
  setAnalytics: (analytics: MatchAnalyticsResponse | null) => void;

  alerts: AlertRuleResponse[];
  setAlerts: (alerts: AlertRuleResponse[]) => void;

  scrubbedMinute: number | null;
  scrubbedQuery: TrajectoryQueryResult | null;
  setScrubbedMinute: (minute: number | null) => void;

  activeWhatIf: WhatIfSimulationResponse | null;
  whatIfHistory: WhatIfSimulationResponse[];
  pushWhatIfResult: (res: WhatIfSimulationResponse) => void;
  pinWhatIfToCharts: (res: WhatIfSimulationResponse | null) => void;

  chainedWhatIf: ChainedWhatIfResponse | null;
  applyChainedWhatIfToCharts: (res: ChainedWhatIfResponse | null) => void;

  heatmapZoom: HeatmapZoom;
  setHeatmapZoom: (zoom: HeatmapZoom) => void;

  heatmapMode: HeatmapDisplayMode;
  setHeatmapMode: (mode: HeatmapDisplayMode) => void;
}

export const useMatchStore = create<MatchStoreState>((set, get) => ({
  lang: "vi",
  setLang: (lang) => {
    set({ lang });
    savePreferences({ lang });
  },

  showProMetrics: true,
  setShowProMetrics: (showProMetrics) => {
    set({ showProMetrics });
    savePreferences({ showProMetrics });
  },

  matches: [],
  setMatches: (matches) => set({ matches }),

  fullState: null,
  setFullState: (state) => {
    const prevId = get().fullState?.match.match_id;
    if (prevId && prevId !== state.match.match_id) {
      cancelScrubQuery();
      set({
        fullState: state,
        workspaceTab: "overview",
        coachFocusSide: "home",
        coachLab: null,
        broadcastDesk: null,
        analytics: null,
        alerts: [],
        scrubbedMinute: null,
        scrubbedQuery: null,
        activeWhatIf: null,
        whatIfHistory: [],
        chainedWhatIf: null,
        heatmapMode: "live",
      });
    } else {
      set({ fullState: state });
    }
  },

  workspaceTab: "overview",
  setWorkspaceTab: (workspaceTab) => set({ workspaceTab }),

  coachFocusSide: "home",
  setCoachFocusSide: (coachFocusSide) => set({ coachFocusSide }),

  coachLab: null,
  setCoachLab: (coachLab) => set({ coachLab }),

  broadcastDesk: null,
  setBroadcastDesk: (broadcastDesk) => set({ broadcastDesk }),

  analytics: null,
  setAnalytics: (analytics) => set({ analytics }),

  alerts: [],
  setAlerts: (alerts) => set({ alerts }),

  scrubbedMinute: null,
  scrubbedQuery: null,
  setScrubbedMinute: (minute) => {
    cancelScrubQuery();
    const fs = get().fullState;
    if (minute === null || !fs) {
      set({ scrubbedMinute: null, scrubbedQuery: null });
      return;
    }
    // the previous query stays on screen until the new minute's arrives
    set({ scrubbedMinute: minute });
    const seq = scrubSeq;
    scrubTimer = setTimeout(() => {
      scrubTimer = null;
      const ctrl = new AbortController();
      scrubAbort = ctrl;
      fetchTrajectoryQuery(fs, { minute }, ctrl.signal)
        .then((q) => {
          if (seq === scrubSeq) set({ scrubbedQuery: q });
        })
        .catch((err: unknown) => {
          if (seq === scrubSeq) console.warn("Trajectory query failed; keeping the previous scrub result.", err);
        })
        .finally(() => {
          if (scrubAbort === ctrl) scrubAbort = null;
        });
    }, SCRUB_DEBOUNCE_MS);
  },

  activeWhatIf: null,
  whatIfHistory: [],
  pushWhatIfResult: (res) =>
    set((state) => ({
      activeWhatIf: res,
      whatIfHistory: [res, ...state.whatIfHistory.slice(0, 14)],
      chainedWhatIf: null,
      heatmapMode: "whatif",
    })),
  pinWhatIfToCharts: (res) =>
    set({
      activeWhatIf: res,
      chainedWhatIf: null,
      heatmapMode: res ? "whatif" : "live",
    }),

  chainedWhatIf: null,
  applyChainedWhatIfToCharts: (res) => {
    if (!res) {
      set({ chainedWhatIf: null, activeWhatIf: null, heatmapMode: "live" });
      return;
    }
    const bridged: WhatIfSimulationResponse = {
      question: res.lang === "vi" ? `Chuỗi ${res.steps.length} kịch bản` : `${res.steps.length}-Step Chain`,
      lang: res.lang,
      scenario: {
        intent_type: "compound",
        target_minute: res.final_result.minute,
        baseline_minute: res.baseline.minute,
        compare_against_current: true,
        target_home_goals: res.final_result.state.home_goals,
        target_away_goals: res.final_result.state.away_goals,
        target_home_reds: res.final_result.state.home_reds,
        target_away_reds: res.final_result.state.away_reds,
        target_team: null,
        target_win_prob_threshold: null,
        parser_source: "slider",
        description_vi: res.summary_vi,
        description_en: res.summary_en,
      },
      baseline: res.baseline,
      counterfactual: res.final_result,
      deltas: res.cumulative_deltas,
      delta_matrix_11x11: res.delta_matrix_11x11,
      ghost_ribbon: res.ghost_ribbon,
      survival_probability: res.joint_hold_likelihood,
      inverse_solution: null,
      answer_vi: res.summary_vi,
      answer_en: res.summary_en,
      answer: res.lang === "vi" ? res.summary_vi : res.summary_en,
    };
    set({
      chainedWhatIf: res,
      activeWhatIf: bridged,
      heatmapMode: "whatif",
    });
  },

  heatmapZoom: "11x11",
  setHeatmapZoom: (heatmapZoom) => set({ heatmapZoom }),

  heatmapMode: "live",
  setHeatmapMode: (heatmapMode) => set({ heatmapMode }),
}));
