import React, { Suspense } from "react";
import { MatchDashboardClient } from "@/components/match/MatchDashboardClient";

export function generateStaticParams() {
  return [
    { matchId: "sb-3943043" },
    { matchId: "sb-3942226" },
    { matchId: "sb-3869685" },
    { matchId: "sb-2302764" },
    { matchId: "sb-18245" },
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
