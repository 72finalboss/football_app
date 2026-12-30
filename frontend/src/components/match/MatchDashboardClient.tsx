"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import { Sparkles } from "lucide-react";
import { BroadcastCasterDeskPanel } from "@/components/analytics/BroadcastCasterDeskPanel";
import { CoachTacticalLabPanel } from "@/components/analytics/CoachTacticalLabPanel";
import { KnockoutAlertsPanel } from "@/components/analytics/KnockoutAlertsPanel";
import { ModelMethodologyPanel } from "@/components/analytics/ModelMethodologyPanel";
import { ExactScorelinePredictionCard } from "@/components/charts/ExactScorelinePredictionCard";
import { LiveProbabilityRibbon } from "@/components/charts/LiveProbabilityRibbon";
import { ScoreMatrixHeatmap11x11 } from "@/components/charts/ScoreMatrixHeatmap11x11";
import { MatchHeader } from "@/components/match/MatchHeader";
import {
  EASE_EDITORIAL,
  MotionSlideDrawer,
  SPRING_SNAPPY,
  SPRING_SMOOTH,
} from "@/components/motion/MotionPrimitives";
import { WhatIfChatWidget } from "@/components/whatif/WhatIfChatWidget";
import { useMatchSource } from "@/hooks/useMatchSource";
import {
  matchAlerts,
  fetchBroadcastCasterDesk,
  fetchCoachDecisionLab,
  fetchMatchAnalytics,
  isLocalMatchId,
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

  const { fullState, connected, device, control, loadError } = useMatchSource(effectiveMatchId);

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
  const activeWhatIf = useMatchStore((s) => s.activeWhatIf);

  const [whatIfOpen, setWhatIfOpen] = useState(false);
  const [whatIfPinned, setWhatIfPinned] = useState(false);

  const copy = t(lang);

  // Cmd+K / Ctrl+K toggles the What-If drawer
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (whatIfPinned) {
          setWhatIfPinned(false);
        } else {
          setWhatIfOpen((prev) => !prev);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [whatIfPinned]);

  // Only what the open tab shows is computed (the coach lab and the broadcast desk are the costly ones, on the server
  // and on a phone playing a replay alike); a panel whose request fails keeps showing its previous data
  const refreshSupplementalData = useCallback(async () => {
    if (!fullState) return;
    const [aData, cData, bData] = await Promise.allSettled([
      fetchMatchAnalytics(fullState),
      workspaceTab === "coach" ? fetchCoachDecisionLab(fullState, coachFocusSide) : Promise.resolve(null),
      workspaceTab === "broadcast" ? fetchBroadcastCasterDesk(fullState) : Promise.resolve(null),
    ]);
    if (aData.status === "fulfilled") setAnalytics(aData.value);
    else console.warn("Analytics refresh failed.", aData.reason);
    // this device's alert rules, checked against what this page shows
    setAlerts(matchAlerts(fullState, aData.status === "fulfilled" ? aData.value : null));
    if (cData.status === "fulfilled") {
      if (cData.value) setCoachLab(cData.value);
    } else console.warn("Coach lab refresh failed.", cData.reason);
    if (bData.status === "fulfilled") {
      if (bData.value) setBroadcastDesk(bData.value);
    } else console.warn("Broadcast desk refresh failed.", bData.reason);
  }, [
    fullState,
    workspaceTab,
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
    workspaceTab,
    coachFocusSide,
    refreshSupplementalData,
  ]);

  if (!fullState && loadError) {
    return (
      <main className="max-w-[1080px] mx-auto px-4 sm:px-6 py-24">
        <div className="max-w-md mx-auto text-center space-y-3">
          <p className="text-sm text-[#F5F6F8]">
            {loadError.notFound
              ? isLocalMatchId(effectiveMatchId) && !effectiveMatchId.startsWith("sb-")
                ? lang === "vi"
                  ? "Trận này không có trên máy này."
                  : "This match is not on this device."
                : lang === "vi"
                ? "Không tìm thấy trận đấu này trên máy chủ."
                : "This match is not available on the backend."
              : lang === "vi"
              ? "Không tải được trận đấu."
              : "The match could not be loaded."}
          </p>
          <p className="text-xs text-[#9CA3AF]">
            {loadError.notFound
              ? isLocalMatchId(effectiveMatchId) && !effectiveMatchId.startsWith("sb-")
                ? lang === "vi"
                  ? "Trận tự tạo và Sandbox chỉ lưu trên thiết bị đã tạo ra chúng (hoặc đã bị xóa)."
                  : "Custom matches and sandboxes stay on the device that made them (or this one was deleted)."
                : lang === "vi"
                ? "Máy chủ không giữ trận này, hoặc mã trận sai. Hãy nhập lại trận từ trang chủ."
                : "The server does not keep this match, or its id is wrong. Import it again from the home page."
              : lang === "vi"
              ? "Máy chủ chưa trả lời. Trang sẽ tự thử lại."
              : "The server did not answer. This page keeps trying."}
          </p>
          {!loadError.notFound && (
            <p className="text-[11px] font-mono text-[#646B78]">{loadError.message}</p>
          )}
          <a href="/" className="inline-block text-xs text-emerald-300 underline underline-offset-4">
            {lang === "vi" ? "Về trang chủ" : "Back to all matches"}
          </a>
        </div>
      </main>
    );
  }

  if (!fullState) {
    return (
      <main className="max-w-[1080px] mx-auto px-4 sm:px-6 py-24">
        <div className="flex flex-col items-center justify-center gap-3 text-center">
          <span className="w-2 h-2 rounded-full bg-emerald-400 animate-ping" />
          <p className="text-xs font-mono tracking-wider uppercase text-[#646B78]">
            Loading LiveProb Tactical Engine...
          </p>
        </div>
      </main>
    );
  }

  const tabs: { id: DashboardWorkspaceTab; label: string }[] = [
    { id: "overview", label: copy.wsOverview },
    { id: "coach", label: copy.wsCoach },
    { id: "broadcast", label: copy.wsBroadcast },
    { id: "knockout", label: copy.wsKnockout },
    { id: "methodology", label: copy.wsMethodology },
  ];

  const handleTogglePin = () => {
    if (whatIfPinned) {
      setWhatIfPinned(false);
    } else {
      setWhatIfOpen(false);
      setWhatIfPinned(true);
    }
  };

  return (
    <div className="min-h-screen pb-24">
      <motion.main
        layout
        transition={SPRING_SMOOTH}
        className={`mx-auto px-4 sm:px-6 py-4 sm:py-6 space-y-8 ${
          whatIfPinned ? "max-w-[1440px]" : "max-w-[1080px]"
        }`}
      >
        <h1 className="sr-only">
          {fullState.match.home_team} vs {fullState.match.away_team} — LiveProb Tactical Analytics
        </h1>

        <MatchHeader
          data={fullState}
          analytics={analytics}
          alerts={alerts}
          connected={connected}
          device={device}
          onControl={control}
          onJumpToAlerts={() => setWorkspaceTab("knockout")}
        />

        <div
          className={
            whatIfPinned
              ? "grid grid-cols-1 xl:grid-cols-12 gap-8 items-start"
              : "space-y-8"
          }
        >
          <motion.div
            layout
            transition={SPRING_SMOOTH}
            className={whatIfPinned ? "xl:col-span-8 space-y-7 min-w-0" : "space-y-7 min-w-0"}
          >
            <nav
              aria-label="Tactical Workspace Tabs"
              className="flex items-center gap-6 sm:gap-8 overflow-x-auto hairline-b"
            >
              {tabs.map((tb) => {
                const active = workspaceTab === tb.id;
                return (
                  <button
                    key={tb.id}
                    type="button"
                    id={`workspace-tab-${tb.id}`}
                    onClick={() => setWorkspaceTab(tb.id)}
                    className={`relative pb-3.5 text-xs sm:text-[13px] font-medium whitespace-nowrap transition-colors ${
                      active ? "text-[#F5F6F8]" : "text-[#646B78] hover:text-[#D1D5DB]"
                    }`}
                  >
                    {tb.label}
                    {active && (
                      <motion.span
                        layoutId="workspace-tab-underline"
                        transition={SPRING_SNAPPY}
                        className="absolute left-0 right-0 bottom-0 h-[1.5px] bg-[#F5F6F8]"
                      />
                    )}
                  </button>
                );
              })}
            </nav>

            <AnimatePresence mode="wait">
              {workspaceTab === "overview" && (
                <motion.div
                  key="tab-overview"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
                  className="space-y-7"
                >
                  <ExactScorelinePredictionCard data={fullState} />
                  <LiveProbabilityRibbon
                    data={fullState}
                    momentumWave={analytics?.momentum_wave ?? []}
                    onControl={control}
                  />
                  <ScoreMatrixHeatmap11x11 data={fullState} />
                </motion.div>
              )}

              {workspaceTab === "coach" && coachLab && analytics && (
                <motion.div
                  key="tab-coach"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
                >
                  <CoachTacticalLabPanel
                    match={fullState.match}
                    coachLab={coachLab}
                    analytics={analytics}
                    focusSide={coachFocusSide}
                    onChangeFocusSide={setCoachFocusSide}
                    onRefresh={refreshSupplementalData}
                  />
                </motion.div>
              )}

              {workspaceTab === "broadcast" && broadcastDesk && analytics && (
                <motion.div
                  key="tab-broadcast"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
                >
                  <BroadcastCasterDeskPanel
                    match={fullState.match}
                    desk={broadcastDesk}
                    analytics={analytics}
                    onStatsUpdated={refreshSupplementalData}
                  />
                </motion.div>
              )}

              {workspaceTab === "knockout" && analytics && (
                <motion.div
                  key="tab-knockout"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
                >
                  <KnockoutAlertsPanel
                    match={fullState.match}
                    knockout={analytics.knockout}
                    alerts={alerts}
                    onRefresh={refreshSupplementalData}
                  />
                </motion.div>
              )}

              {workspaceTab === "methodology" && (
                <motion.div
                  key="tab-methodology"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
                >
                  <ModelMethodologyPanel />
                </motion.div>
              )}
            </AnimatePresence>
          </motion.div>

          {/* Optional Pinned Side-by-Side What-If Pane (Desktop XL) */}
          <AnimatePresence>
            {whatIfPinned && (
              <motion.div
                key="pinned-whatif"
                initial={{ opacity: 0, x: 24 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 24 }}
                transition={SPRING_SMOOTH}
                className="hidden xl:block xl:col-span-4 xl:sticky xl:top-6"
              >
                <div className="surface-card rounded-2xl p-5">
                  <WhatIfChatWidget
                    match={fullState.match}
                    idPrefix="desktop"
                    isPinnedSide
                    onTogglePin={handleTogglePin}
                    onClose={() => setWhatIfPinned(false)}
                  />
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </motion.main>

      <AnimatePresence>
        {!whatIfPinned && !whatIfOpen && (
          <motion.div
            initial={{ opacity: 0, y: 16, scale: 0.94 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 12, scale: 0.94 }}
            transition={SPRING_SNAPPY}
            className="fixed bottom-5 right-5 z-30"
          >
            <motion.button
              type="button"
              id="floating-whatif-trigger-btn"
              whileHover={{ scale: 1.03, y: -1 }}
              whileTap={{ scale: 0.97 }}
              onClick={() => setWhatIfOpen(true)}
              className="inline-flex items-center gap-2.5 pl-4 pr-3.5 py-2.5 rounded-full bg-[#14171F]/90 backdrop-blur-xl border border-white/[0.14] shadow-[0_14px_36px_-10px_rgba(0,0,0,0.85)] text-xs font-medium text-[#F5F6F8] hover:border-white/[0.26] transition-colors"
            >
              <span className="relative flex items-center justify-center">
                <Sparkles className="w-3.5 h-3.5 text-emerald-400" />
                {activeWhatIf && (
                  <span className="absolute -top-1 -right-1 w-2 h-2 rounded-full bg-emerald-400" />
                )}
              </span>
              <span>{lang === "vi" ? "Mô phỏng What-If" : "What-If Simulator"}</span>
              <kbd className="hidden sm:inline-block px-1.5 py-0.5 rounded bg-white/[0.06] font-mono text-[10px] text-[#9CA3AF]">
                ⌘K
              </kbd>
            </motion.button>
          </motion.div>
        )}
      </AnimatePresence>

      <MotionSlideDrawer open={whatIfOpen} onClose={() => setWhatIfOpen(false)}>
        <WhatIfChatWidget
          match={fullState.match}
          idPrefix="drawer"
          isPinnedSide={false}
          onTogglePin={handleTogglePin}
          onClose={() => setWhatIfOpen(false)}
        />
      </MotionSlideDrawer>
    </div>
  );
}
