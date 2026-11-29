"use client";

import React, { useState } from "react";
import { useSearchParams } from "next/navigation";
import { Sparkles } from "lucide-react";
import { LiveProbabilityRibbon } from "@/components/charts/LiveProbabilityRibbon";
import { ScoreMatrixHeatmap11x11 } from "@/components/charts/ScoreMatrixHeatmap11x11";
import { MatchHeader } from "@/components/match/MatchHeader";
import { WhatIfChatWidget } from "@/components/whatif/WhatIfChatWidget";
import { useLiveMatchSocket } from "@/hooks/useLiveMatchSocket";

interface MatchDashboardClientProps {
  routeMatchId: string;
}

export function MatchDashboardClient({
  routeMatchId,
}: MatchDashboardClientProps) {
  const searchParams = useSearchParams();
  const effectiveMatchId =
    routeMatchId === "custom"
      ? searchParams.get("id") || "live-epl-clash"
      : routeMatchId;

  const { fullState, connected, sendPlaybackCommand } =
    useLiveMatchSocket(effectiveMatchId);

  const [mobileWhatIfOpen, setMobileWhatIfOpen] = useState(false);

  if (!fullState) {
    return (
      <main className="max-w-7xl mx-auto px-4 py-10">
        <div className="surface-card rounded-2xl p-8 text-center text-sm text-slate-400 animate-pulse">
          Loading quantitative trajectory engine & 11×11 score matrix...
        </div>
      </main>
    );
  }

  return (
    <main className="max-w-7xl mx-auto px-3 sm:px-6 py-4 sm:py-6 space-y-4 sm:space-y-5 pb-20 lg:pb-8">
      <h1 className="sr-only">
        {fullState.match.home_team} vs {fullState.match.away_team} — Live Match
        Win-Probability & What-If Simulator
      </h1>

      <MatchHeader
        data={fullState}
        connected={connected}
        onControl={sendPlaybackCommand}
        onOpenMobileWhatIf={() => setMobileWhatIfOpen(true)}
      />

      {/* Responsive Split Dashboard: Left = Ribbon + 11x11 Heatmap, Right = Sticky What-If Simulator */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 sm:gap-5 items-start">
        <div className="lg:col-span-7 xl:col-span-8 space-y-4 sm:space-y-5 min-w-0">
          <LiveProbabilityRibbon data={fullState} />
          <ScoreMatrixHeatmap11x11 data={fullState} />
        </div>

        <div className="hidden lg:block lg:col-span-5 xl:col-span-4 lg:sticky lg:top-4">
          <WhatIfChatWidget match={fullState.match} idPrefix="desktop" />
        </div>
      </div>

      {/* Floating Mobile Bottom Action Button */}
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

      {/* Mobile Bottom Sheet Drawer for What-If Simulator */}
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
