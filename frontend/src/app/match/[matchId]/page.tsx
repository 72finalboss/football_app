import React, { Suspense } from "react";
import { MatchDashboardClient } from "@/components/match/MatchDashboardClient";

export function generateStaticParams() {
  return [
    { matchId: "live-epl-clash" },
    { matchId: "replay-ucl-knockout-2leg" },
    { matchId: "replay-redcard-siege" },
    { matchId: "replay-asean-finale" },
    { matchId: "replay-istanbul-comeback" },
    { matchId: "custom" },
  ];
}

export default async function MatchDashboardPage({
  params,
}: {
  params: Promise<{ matchId: string }>;
}) {
  const { matchId } = await params;

  return (
    <Suspense
      fallback={
        <main className="max-w-7xl mx-auto px-4 py-10">
          <div className="surface-card rounded-2xl p-8 text-center text-sm text-slate-400">
            Loading match dashboard...
          </div>
        </main>
      }
    >
      <MatchDashboardClient routeMatchId={matchId} />
    </Suspense>
  );
}
