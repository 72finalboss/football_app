"use client";

import React from "react";
import { Crosshair, Sparkles, TrendingUp } from "lucide-react";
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

  const bestOutcomeTone =
    best.home_goals > best.away_goals
      ? "border-emerald-500/45 bg-emerald-500/12 text-emerald-300"
      : best.home_goals < best.away_goals
      ? "border-orange-500/45 bg-orange-500/12 text-orange-300"
      : "border-slate-500/45 bg-slate-800/80 text-slate-200";

  return (
    <section
      id="exact-scoreline-prediction-card"
      className="surface-card rounded-2xl p-4 sm:p-5 space-y-4"
    >
      {/* Card Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
            <Crosshair className="w-4 h-4 text-emerald-400" />
            <span>
              {lang === "vi"
                ? "Dự Báo Tỉ Số Chung Cuộc Chính Xác (Dixon-Coles Bivariate)"
                : "Exact Final Scoreline Forecast (Calibrated Dixon-Coles)"}
            </span>
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            {lang === "vi"
              ? "Tích hợp tỉ số hiện tại + phân phối bàn thắng còn lại (ρ = -0.102 hiệu chỉnh từ StatsBomb)"
              : "Convolves live score with calibrated bivariate remaining-goals distribution (StatsBomb ρ = -0.102)"}
          </p>
        </div>

        {activeWhatIf && (
          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-500/15 border border-amber-500/35 text-[11px] font-bold text-amber-300">
            <Sparkles className="w-3 h-3" />
            <span>{lang === "vi" ? "Đang hiện kịch bản What-If" : "Showing What-If Forecast"}</span>
          </span>
        )}
      </div>

      {/* Top Row: #1 Most Likely Score + Projected Final Goals & xG + Top 5 Bars */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-stretch">
        {/* Left: Hero #1 Score + Projected Totals + Top 5 */}
        <div className="xl:col-span-5 flex flex-col justify-between gap-3">
          <div className="grid grid-cols-2 gap-2.5">
            {/* #1 Most Likely Final Score */}
            <div
              id="most-likely-final-score-box"
              className={`rounded-xl p-3.5 border ${bestOutcomeTone} flex flex-col justify-between`}
            >
              <span className="text-[11px] font-semibold uppercase tracking-wide opacity-90">
                {lang === "vi" ? "Tỉ Số Khả Dĩ #1" : "#1 Likely Final Score"}
              </span>
              <div className="mt-1 flex items-baseline justify-between gap-2 font-mono tabular-nums">
                <span className="text-2xl sm:text-3xl font-black text-white">
                  {best.score.replace("-", "–")}
                </span>
                <span className="text-sm font-extrabold">{formatPct(best.probability)}</span>
              </div>
              <span className="text-[11px] text-slate-400 mt-1">
                {best.home_goals > best.away_goals
                  ? `${match.home_short} ${lang === "vi" ? "thắng" : "win"}`
                  : best.home_goals < best.away_goals
                  ? `${match.away_short} ${lang === "vi" ? "thắng" : "win"}`
                  : lang === "vi"
                  ? "Hòa chung cuộc"
                  : "Full-time Draw"}
              </span>
            </div>

            {/* Projected Final Goals & Final xG */}
            <div className="rounded-xl p-3.5 surface-subtle flex flex-col justify-between space-y-2">
              <div>
                <div className="text-[11px] text-slate-400 flex items-center gap-1">
                  <TrendingUp className="w-3 h-3 text-emerald-400" />
                  <span>{lang === "vi" ? "Bàn thắng dự kiến (FT)" : "Projected FT Goals"}</span>
                </div>
                <div className="font-mono font-extrabold text-lg text-white tabular-nums mt-0.5">
                  <span className="text-emerald-400">{sp.projected_final_goals.home.toFixed(2)}</span>
                  <span className="text-slate-500 mx-1">–</span>
                  <span className="text-orange-400">{sp.projected_final_goals.away.toFixed(2)}</span>
                </div>
              </div>
              <div className="pt-1.5 border-t border-slate-800/80">
                <div className="text-[10px] text-slate-400">
                  {lang === "vi" ? "Tổng xG cả trận dự kiến" : "Projected Final xG"}
                </div>
                <div className="font-mono font-bold text-xs text-slate-200 tabular-nums">
                  {match.home_short} {sp.projected_final_xg.home.toFixed(2)} –{" "}
                  {sp.projected_final_xg.away.toFixed(2)} {match.away_short}
                </div>
              </div>
            </div>
          </div>

          {/* Top 5 Most Likely Scorelines */}
          <div className="rounded-xl p-3 surface-subtle space-y-2">
            <div className="text-[11px] font-bold text-slate-300 uppercase tracking-wide">
              {lang === "vi" ? "Top 5 Tỉ Số Chung Cuộc Dễ Xảy Ra Nhất" : "Top 5 Most Likely Final Scorelines"}
            </div>
            <div className="space-y-1.5">
              {sp.top_5_scores.slice(0, 5).map((sc, idx) => {
                const barPct = Math.max(4, (sc.probability / maxTopProb) * 100);
                const barCls =
                  sc.home_goals > sc.away_goals
                    ? "bg-emerald-500"
                    : sc.home_goals < sc.away_goals
                    ? "bg-orange-500"
                    : "bg-slate-400";
                return (
                  <div key={sc.score} className="grid grid-cols-12 items-center gap-2 text-xs font-mono tabular-nums">
                    <span className="col-span-3 font-bold text-white flex items-center gap-1.5">
                      <span className="text-[10px] text-slate-500">#{idx + 1}</span>
                      <span>{sc.score.replace("-", "–")}</span>
                    </span>
                    <div className="col-span-6 h-2 rounded-full bg-slate-900 overflow-hidden">
                      <div className={`h-full rounded-full ${barCls}`} style={{ width: `${barPct}%` }} />
                    </div>
                    <span className="col-span-3 text-right font-semibold text-slate-200">
                      {formatPct(sc.probability)}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* Right: Compact 0-5+ x 0-5+ Folded Scoreline Probability Grid */}
        <div className="xl:col-span-7 rounded-xl p-3.5 surface-subtle flex flex-col justify-between space-y-2.5 overflow-x-auto">
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="font-bold text-slate-200">
              {lang === "vi"
                ? `Lưới Xác Suất Tỉ Số 0–5+ (${match.home_short} hàng dọc × ${match.away_short} cột ngang)`
                : `0–5+ Scoreline Probability Grid (Rows: ${match.home_short} · Cols: ${match.away_short})`}
            </span>
            <span className="text-[11px] font-mono text-slate-400">Σ = 100.0%</span>
          </div>

          <table
            id="compact-scoreline-grid-6x6"
            className="w-full border-collapse text-center font-mono text-[11px] tabular-nums"
          >
            <thead>
              <tr>
                <th className="p-1 text-[10px] text-slate-500 font-semibold">
                  {match.home_short}\{match.away_short}
                </th>
                {labels.map((lbl) => (
                  <th key={`col-${lbl}`} className="p-1 text-orange-300 font-bold">
                    {lbl}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sp.score_grid_6x6.slice(0, 6).map((row, rIdx) => (
                <tr key={`row-${labels[rIdx]}`}>
                  <th className="p-1 text-emerald-300 font-bold text-center">{labels[rIdx]}</th>
                  {row.slice(0, 6).map((prob, cIdx) => {
                    const impossible =
                      (rIdx < 5 && rIdx < st.home_goals) || (cIdx < 5 && cIdx < st.away_goals);
                    const isBestCell =
                      Math.min(5, best.home_goals) === rIdx && Math.min(5, best.away_goals) === cIdx;
                    const alpha = Math.min(0.65, Math.max(0.06, prob * 2.6));
                    const bgStyle = impossible
                      ? undefined
                      : rIdx > cIdx
                      ? { backgroundColor: `rgba(16, 185, 129, ${alpha.toFixed(3)})` }
                      : rIdx < cIdx
                      ? { backgroundColor: `rgba(249, 115, 22, ${alpha.toFixed(3)})` }
                      : { backgroundColor: `rgba(148, 163, 184, ${alpha.toFixed(3)})` };

                    return (
                      <td
                        key={`cell-${rIdx}-${cIdx}`}
                        style={bgStyle}
                        className={`p-1.5 rounded border ${
                          impossible
                            ? "border-slate-900/60 bg-slate-950/60 text-slate-700"
                            : isBestCell
                            ? "border-emerald-300 ring-1 ring-emerald-300 text-white font-extrabold"
                            : "border-slate-900/70 text-slate-100"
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
