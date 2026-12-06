"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  Activity,
  Compass,
  Mic,
  Sparkles,
  Trophy,
} from "lucide-react";
import { BroadcastCasterDeskPanel } from "@/components/analytics/BroadcastCasterDeskPanel";
import { CoachTacticalLabPanel } from "@/components/analytics/CoachTacticalLabPanel";
import { KnockoutAlertsPanel } from "@/components/analytics/KnockoutAlertsPanel";
import { ExactScorelinePredictionCard } from "@/components/charts/ExactScorelinePredictionCard";
import { LiveProbabilityRibbon } from "@/components/charts/LiveProbabilityRibbon";
import { ScoreMatrixHeatmap11x11 } from "@/components/charts/ScoreMatrixHeatmap11x11";
import { MatchHeader } from "@/components/match/MatchHeader";
import { WhatIfChatWidget } from "@/components/whatif/WhatIfChatWidget";
import { useLiveMatchSocket } from "@/hooks/useLiveMatchSocket";
import {
  fetchAlerts,
  fetchBroadcastCasterDesk,
  fetchCoachDecisionLab,
  fetchMatchAnalytics,
} from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import {
  useMatchStore,
  type DashboardWorkspaceTab,
} from "@/store/useMatchStore";

interface MatchDashboardClientProps {
  routeMatchId: string;
}

export function MatchDashboardClient({
  routeMatchId,
}: MatchDashboardClientProps) {
  const searchParams = useSearchParams();
  const effectiveMatchId =
    routeMatchId === "custom"
      ? searchParams.get("id") || "sb-3943043"
      : routeMatchId;

  const { fullState, connected, sendPlaybackCommand } =
    useLiveMatchSocket(effectiveMatchId);

  const lang = useMatchStore((s) => s.lang);
  const workspaceTab = useMatchStore((s) => s.workspaceTab);
  const setWorkspaceTab = useMatchStore((s) => s.setWorkspaceTab);
  const coachFocusSide = useMatchStore((s) => s.coachFocusSide);
  const setCoachFocusSide = useMatchStore((s) => s.setCoachFocusSide);
  const coachLab = useMatchStore((s) => s.coachLab);
  const setCoachLab = useMatchStore((s) => s.setCoachLab);
  const broadcastDesk = useMatchStore((s) => s.broadcastDesk);
  const setBroadcastDesk = useMatchStore((s) => s.setBroadcastDesk);
  const analytics = useMatchStore((s) => s.analytics);
  const setAnalytics = useMatchStore((s) => s.setAnalytics);
  const alerts = useMatchStore((s) => s.alerts);
  const setAlerts = useMatchStore((s) => s.setAlerts);

  const [mobileWhatIfOpen, setMobileWhatIfOpen] = useState(false);

  const copy = t(lang);

  const refreshSupplementalData = useCallback(async () => {
    if (!fullState) return;
    const [aData, cData, bData, alData] = await Promise.all([
      fetchMatchAnalytics(fullState),
      fetchCoachDecisionLab(fullState, coachFocusSide),
      fetchBroadcastCasterDesk(fullState),
      fetchAlerts(fullState.match.match_id),
    ]);
    setAnalytics(aData);
    setCoachLab(cData);
    setBroadcastDesk(bData);
    setAlerts(alData);
  }, [
    fullState,
    coachFocusSide,
    setAnalytics,
    setCoachLab,
    setBroadcastDesk,
    setAlerts,
  ]);

  useEffect(() => {
    void refreshSupplementalData();
  }, [
    fullState?.match.match_id,
    fullState?.match.current_minute,
    fullState?.events.length,
    fullState?.match.live_stats.home_xg,
    fullState?.match.live_stats.away_xg,
    fullState?.match.knockout.enabled,
    coachFocusSide,
    refreshSupplementalData,
  ]);

  if (!fullState) {
    return (
      <main className="max-w-7xl mx-auto px-4 py-10">
        <div className="surface-card rounded-2xl p-8 text-center text-sm text-slate-400 animate-pulse">
          Loading LiveProb Tactical engine & Exact Scoreline Distribution...
        </div>
      </main>
    );
  }

  const tabs: { id: DashboardWorkspaceTab; label: string; icon: React.ReactNode }[] = [
    { id: "overview", label: copy.wsOverview, icon: <Activity className="w-3.5 h-3.5" /> },
    { id: "coach", label: copy.wsCoach, icon: <Compass className="w-3.5 h-3.5" /> },
    { id: "broadcast", label: copy.wsBroadcast, icon: <Mic className="w-3.5 h-3.5" /> },
    { id: "knockout", label: copy.wsKnockout, icon: <Trophy className="w-3.5 h-3.5" /> },
  ];

  return (
    <main className="max-w-7xl mx-auto px-3 sm:px-6 py-4 sm:py-6 space-y-4 sm:space-y-5 pb-20 lg:pb-8">
      <h1 className="sr-only">
        {fullState.match.home_team} vs {fullState.match.away_team} — LiveProb Tactical Analytics
      </h1>

      <MatchHeader
        data={fullState}
        analytics={analytics}
        alerts={alerts}
        connected={connected}
        onControl={sendPlaybackCommand}
        onOpenMobileWhatIf={() => setMobileWhatIfOpen(true)}
        onJumpToAlerts={() => setWorkspaceTab("knockout")}
      />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 sm:gap-5 items-start">
        <div className="lg:col-span-7 xl:col-span-8 space-y-4 min-w-0">
          {/* Segmented 4-Tab Workspace Navigation */}
          <nav
            aria-label="Tactical Workspace Tabs"
            className="flex items-center gap-1.5 overflow-x-auto p-1.5 rounded-2xl surface-card"
          >
            {tabs.map((tb) => {
              const active = workspaceTab === tb.id;
              return (
                <button
                  key={tb.id}
                  type="button"
                  id={`workspace-tab-${tb.id}`}
                  onClick={() => setWorkspaceTab(tb.id)}
                  className={`shrink-0 flex-1 py-2 px-3 rounded-xl text-xs font-bold inline-flex items-center justify-center gap-1.5 transition ${
                    active
                      ? "bg-emerald-500 text-slate-950 shadow-sm"
                      : "text-slate-400 hover:text-white hover:bg-slate-800/70"
                  }`}
                >
                  {tb.icon}
                  <span className="whitespace-nowrap">{tb.label}</span>
                </button>
              );
            })}
          </nav>

          {/* Tab 1: Overview — Explicit Exact Scoreline Prediction + Live Ribbon + 11x11 Heatmap */}
          {workspaceTab === "overview" && (
            <div className="space-y-4 sm:space-y-5">
              <ExactScorelinePredictionCard data={fullState} />
              <LiveProbabilityRibbon
                data={fullState}
                momentumWave={analytics?.momentum_wave ?? []}
              />
              <ScoreMatrixHeatmap11x11 data={fullState} />
            </div>
          )}

          {/* Tab 2: Coach's Tactical Decision Lab — Calibrated Postures, Real Starter->Sub Swaps & Roster */}
          {workspaceTab === "coach" && coachLab && analytics && (
            <CoachTacticalLabPanel
              match={fullState.match}
              coachLab={coachLab}
              analytics={analytics}
              focusSide={coachFocusSide}
              onChangeFocusSide={setCoachFocusSide}
              onRefresh={refreshSupplementalData}
            />
          )}

          {/* Tab 3: Live Broadcast & Caster Desk + Tap-on-Pitch Geometric Shot Logger + WPA MVP */}
          {workspaceTab === "broadcast" && broadcastDesk && analytics && (
            <BroadcastCasterDeskPanel
              match={fullState.match}
              desk={broadcastDesk}
              analytics={analytics}
              onStatsUpdated={refreshSupplementalData}
            />
          )}

          {/* Tab 4: 5-Taker Markov Knockout / Extra Time / Penalties & Coach/Caster Smart Alerts */}
          {workspaceTab === "knockout" && analytics && (
            <KnockoutAlertsPanel
              match={fullState.match}
              knockout={analytics.knockout}
              alerts={alerts}
              onRefresh={refreshSupplementalData}
            />
          )}
        </div>

        {/* Sticky Desktop What-If Rail */}
        <div className="hidden lg:block lg:col-span-5 xl:col-span-4 lg:sticky lg:top-4">
          <WhatIfChatWidget match={fullState.match} idPrefix="desktop" />
        </div>
      </div>

      {/* Floating Mobile What-If Trigger */}
      <div className="fixed bottom-4 inset-x-4 z-30 lg:hidden flex justify-center pointer-events-none">
        <button
          type="button"
          id="floating-mobile-whatif-btn"
          onClick={() => setMobileWhatIfOpen(true)}
          className="pointer-events-auto inline-flex items-center gap-2 px-5 py-3 rounded-full bg-emerald-500 text-slate-950 font-bold text-sm shadow-xl"
        >
          <Sparkles className="w-4 h-4" />
          <span>What-If Simulator</span>
        </button>
      </div>

      {/* Mobile Bottom Sheet Drawer */}
      {mobileWhatIfOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex flex-col justify-end bg-black/75 backdrop-blur-sm">
          <div className="max-h-[86vh] overflow-y-auto rounded-t-2xl">
            <WhatIfChatWidget
              match={fullState.match}
              idPrefix="mobile"
              onCloseMobile={() => setMobileWhatIfOpen(false)}
            />
          </div>
        </div>
      )}
    </main>
  );
}
