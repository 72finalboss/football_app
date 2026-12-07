"use client";

import React from "react";
import { motion } from "framer-motion";
import { Sparkles } from "lucide-react";
import { AnimatedNumber, SPRING_SNAPPY } from "@/components/motion/MotionPrimitives";
import { formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchFullStateResponse, ScorelinePredictionSummary } from "@/types/match";

interface ExactScorelinePredictionCardProps {
  data: MatchFullStateResponse;
}

function fallbackScorelineSummary(data: MatchFullStateResponse): ScorelinePredictionSummary {
  const q = data.current_query;
  const top5 = q.top_exact_scores.slice(0, 5);
  const grid: number[][] = Array.from({ length: 6 }, () => Array(6).fill(0));
  for (let i = 0; i < 11; i++) {
    for (let j = 0; j < 11; j++) {
      grid[Math.min(5, i)][Math.min(5, j)] += q.score_matrix_11x11[i]?.[j] ?? 0;
    }
  }
  return {
    most_likely_score: top5[0] ?? {
      score: `${q.state.home_goals}-${q.state.away_goals}`,
      home_goals: q.state.home_goals,
      away_goals: q.state.away_goals,
      probability: 1,
    },
    top_5_scores: top5,
    projected_final_goals: {
      home: Number((q.state.home_goals + q.remaining_xg.home).toFixed(2)),
      away: Number((q.state.away_goals + q.remaining_xg.away).toFixed(2)),
    },
    projected_final_xg: {
      home: Number((data.match.live_stats.home_xg + q.remaining_xg.home).toFixed(2)),
      away: Number((data.match.live_stats.away_xg + q.remaining_xg.away).toFixed(2)),
    },
    score_grid_6x6: grid,
    grid_labels: ["0", "1", "2", "3", "4", "5+"],
  };
}

export function ExactScorelinePredictionCard({ data }: ExactScorelinePredictionCardProps) {
  const lang = useMatchStore((s) => s.lang);
  const showProMetrics = useMatchStore((s) => s.showProMetrics);
  const scrubbedQuery = useMatchStore((s) => s.scrubbedQuery);
  const activeWhatIf = useMatchStore((s) => s.activeWhatIf);

  const activeQuery = activeWhatIf
    ? activeWhatIf.counterfactual
    : scrubbedQuery ?? data.current_query;

  const sp = activeQuery.scoreline_prediction ?? fallbackScorelineSummary(data);
  const { match } = data;
  const st = activeQuery.state;
  const best = sp.most_likely_score;
  const labels = sp.grid_labels?.length === 6 ? sp.grid_labels : ["0", "1", "2", "3", "4", "5+"];
  const maxTopProb = Math.max(0.05, ...(sp.top_5_scores.map((s) => s.probability) || [0.2]));

  const bestAccent =
    best.home_goals > best.away_goals
      ? "text-emerald-400"
      : best.home_goals < best.away_goals
      ? "text-amber-400"
      : "text-[#D1D5DB]";

  return (
    <section
      id="exact-scoreline-prediction-card"
      className="surface-card rounded-2xl p-5 sm:p-6 space-y-6"
    >
      {/* Header */}
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <div>
          {showProMetrics ? (
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              Dixon-Coles Bivariate · <span className="normal-case">ρ</span> = −0.071
            </p>
          ) : (
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              {lang === "vi" ? "Dự báo kết quả trận đấu" : "Match Score Forecast"}
            </p>
          )}
          <h2 className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
            {lang === "vi"
              ? "Dự báo tỉ số chung cuộc chính xác"
              : "Exact Final Scoreline Forecast"}
          </h2>
        </div>

        {activeWhatIf && (
          <span className="inline-flex items-center gap-1.5 text-[11px] font-mono text-amber-400">
            <Sparkles className="w-3 h-3" />
            <span>{lang === "vi" ? "Kịch bản What-If" : "What-If Active"}</span>
          </span>
        )}
      </div>

      {/* Flattened Two-Column Editorial Split (Hairline Separated, Zero Nested Cards) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-start">
        {/* Left: Hero #1 Scoreline + Projected Totals + Top 5 */}
        <div className="lg:col-span-5 space-y-6">
          <div className="grid grid-cols-2 gap-4 pb-5 hairline-b items-end">
            <div id="most-likely-final-score-box">
              <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#646B78]">
                {lang === "vi" ? "Tỉ số khả dĩ #1" : "#1 Likely Final"}
              </div>
              <div className="mt-1.5 flex items-baseline gap-2.5 font-mono tabular-nums">
                <span className="text-4xl font-light tracking-[-0.04em] text-[#F5F6F8]">
                  {best.score.replace("-", "–")}
                </span>
                <span className={`text-sm font-medium ${bestAccent}`}>
                  <AnimatedNumber value={best.probability * 100} decimals={1} suffix="%" />
                </span>
              </div>
              <div className="text-[11px] text-[#9CA3AF] mt-1">
                {best.home_goals > best.away_goals
                  ? `${match.home_team} ${lang === "vi" ? "thắng" : "win"}`
                  : best.home_goals < best.away_goals
                  ? `${match.away_team} ${lang === "vi" ? "thắng" : "win"}`
                  : lang === "vi"
                  ? "Hòa chung cuộc"
                  : "Full-time Draw"}
              </div>
            </div>

            <div className="space-y-3 pl-4 border-l border-white/[0.075]">
              <div>
                <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#646B78]">
                  {lang === "vi" ? "Bàn thắng dự kiến" : "Expected Goals"}
                </div>
                <div className="font-mono text-lg font-medium tabular-nums mt-0.5">
                  <span className="text-emerald-400">
                    <AnimatedNumber value={sp.projected_final_goals.home} decimals={2} />
                  </span>
                  <span className="text-[#4B5260] mx-1">–</span>
                  <span className="text-amber-400">
                    <AnimatedNumber value={sp.projected_final_goals.away} decimals={2} />
                  </span>
                </div>
              </div>
              {showProMetrics && (
                <div>
                  <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#646B78]">
                    {lang === "vi" ? "Tổng xG cả trận" : "Proj. Final xG"}
                  </div>
                  <div className="font-mono text-xs text-[#D1D5DB] tabular-nums mt-0.5">
                    {match.home_short} {sp.projected_final_xg.home.toFixed(2)} –{" "}
                    {sp.projected_final_xg.away.toFixed(2)} {match.away_short}
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Top 5 Most Likely Scorelines with Spring Bars */}
          <div className="space-y-2.5">
            <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#646B78]">
              {lang === "vi" ? "Top 5 tỉ số khả dĩ nhất" : "Top 5 Most Likely Scorelines"}
            </div>
            <div className="space-y-2">
              {sp.top_5_scores.slice(0, 5).map((sc, idx) => {
                const barPct = Math.max(3, (sc.probability / maxTopProb) * 100);
                const barCls =
                  sc.home_goals > sc.away_goals
                    ? "bg-emerald-400"
                    : sc.home_goals < sc.away_goals
                    ? "bg-amber-400"
                    : "bg-white/45";
                return (
                  <div
                    key={sc.score}
                    className="grid grid-cols-12 items-center gap-2.5 text-xs font-mono tabular-nums"
                  >
                    <span className="col-span-3 text-[#F5F6F8] flex items-center gap-2">
                      <span className="text-[10px] text-[#646B78] w-3">0{idx + 1}</span>
                      <span className="font-medium">{sc.score.replace("-", "–")}</span>
                    </span>
                    <div className="col-span-6 h-[3px] rounded-full bg-white/[0.06] overflow-hidden">
                      <motion.div
                        className={`h-full rounded-full ${barCls}`}
                        initial={{ width: 0 }}
                        animate={{ width: `${barPct}%` }}
                        transition={SPRING_SNAPPY}
                      />
                    </div>
                    <span className="col-span-3 text-right text-[#D1D5DB]">
                      {formatPct(sc.probability)}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* Right: Minimalist 0-5+ x 0-5+ Folded Scoreline Probability Grid */}
        <div className="lg:col-span-7 lg:pl-8 lg:border-l lg:border-white/[0.075] space-y-3 overflow-x-auto">
          <div className="flex items-center justify-between gap-2 text-[11px]">
            <span className="font-mono uppercase tracking-[0.12em] text-[#9CA3AF]">
              {lang === "vi"
                ? `Lưới xác suất 0–5+ (${match.home_short} × ${match.away_short})`
                : `0–5+ Probability Grid (${match.home_short} × ${match.away_short})`}
            </span>
            <span className="font-mono text-[10px] text-[#646B78]">Σ = 100.0%</span>
          </div>

          <table
            id="compact-scoreline-grid-6x6"
            className="w-full border-separate border-spacing-1 text-center font-mono text-[11px] tabular-nums"
          >
            <thead>
              <tr>
                <th className="p-1 text-[10px] text-[#646B78] font-normal">
                  {match.home_short}\{match.away_short}
                </th>
                {labels.map((lbl) => (
                  <th key={`col-${lbl}`} className="p-1 text-amber-400/80 font-medium">
                    {lbl}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sp.score_grid_6x6.slice(0, 6).map((row, rIdx) => (
                <tr key={`row-${labels[rIdx]}`}>
                  <th className="p-1 text-emerald-400/80 font-medium text-center">
                    {labels[rIdx]}
                  </th>
                  {row.slice(0, 6).map((prob, cIdx) => {
                    const impossible =
                      (rIdx < 5 && rIdx < st.home_goals) || (cIdx < 5 && cIdx < st.away_goals);
                    const isBestCell =
                      Math.min(5, best.home_goals) === rIdx && Math.min(5, best.away_goals) === cIdx;
                    const alpha = Math.min(0.5, Math.max(0.035, prob * 2.1));
                    const bgStyle = impossible
                      ? undefined
                      : rIdx > cIdx
                      ? { backgroundColor: `rgba(16, 185, 129, ${alpha.toFixed(3)})` }
                      : rIdx < cIdx
                      ? { backgroundColor: `rgba(245, 158, 11, ${alpha.toFixed(3)})` }
                      : { backgroundColor: `rgba(255, 255, 255, ${(alpha * 0.45).toFixed(3)})` };

                    return (
                      <td
                        key={`cell-${rIdx}-${cIdx}`}
                        style={bgStyle}
                        className={`py-2 px-1.5 rounded-lg border transition-transform duration-150 ${
                          impossible
                            ? "border-white/[0.03] bg-white/[0.015] text-white/15"
                            : isBestCell
                            ? "border-[#F5F6F8] text-white font-semibold scale-[1.03]"
                            : "border-white/[0.05] text-[#E5E7EB] hover:scale-[1.04] hover:border-white/25"
                        }`}
                      >
                        {impossible ? "—" : prob < 0.001 ? "<0.1%" : `${(prob * 100).toFixed(1)}%`}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
