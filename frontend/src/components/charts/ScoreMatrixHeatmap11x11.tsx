"use client";

import React, { useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Lock } from "lucide-react";
import { EASE_EDITORIAL, SPRING_SNAPPY } from "@/components/motion/MotionPrimitives";
import { t } from "@/lib/i18n";
import {
  formatPct,
  formatSignedDelta,
  getDeltaCellColors,
  getScoreCellColors,
} from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchFullStateResponse } from "@/types/match";

interface ScoreMatrixHeatmap11x11Props {
  data: MatchFullStateResponse;
}

export function ScoreMatrixHeatmap11x11({ data }: ScoreMatrixHeatmap11x11Props) {
  const lang = useMatchStore((s) => s.lang);
  const scrubbedQuery = useMatchStore((s) => s.scrubbedQuery);
  const activeWhatIf = useMatchStore((s) => s.activeWhatIf);
  const heatmapZoom = useMatchStore((s) => s.heatmapZoom);
  const setHeatmapZoom = useMatchStore((s) => s.setHeatmapZoom);
  const heatmapMode = useMatchStore((s) => s.heatmapMode);
  const setHeatmapMode = useMatchStore((s) => s.setHeatmapMode);

  const [selectedCell, setSelectedCell] = useState<[number, number] | null>(null);

  const copy = t(lang);
  const { match, current_query } = data;
  const baseQuery = scrubbedQuery ?? current_query;
  const effectiveMode = activeWhatIf === null && heatmapMode !== "live" ? "live" : heatmapMode;
  const activeQuery =
    effectiveMode === "whatif" && activeWhatIf ? activeWhatIf.counterfactual : baseQuery;
  const matrix =
    effectiveMode === "delta" && activeWhatIf
      ? activeWhatIf.delta_matrix_11x11
      : activeQuery.score_matrix_11x11;
  const activeState = activeQuery.state;

  const rowIndices = useMemo(() => {
    if (heatmapZoom === "11x11") return Array.from({ length: 11 }, (_, i) => i);
    const startRow = Math.min(5, Math.max(0, activeState.home_goals));
    return Array.from({ length: 6 }, (_, k) => startRow + k);
  }, [heatmapZoom, activeState.home_goals]);

  const colIndices = useMemo(() => {
    if (heatmapZoom === "11x11") return Array.from({ length: 11 }, (_, j) => j);
    const startCol = Math.min(5, Math.max(0, activeState.away_goals));
    return Array.from({ length: 6 }, (_, k) => startCol + k);
  }, [heatmapZoom, activeState.away_goals]);

  const { maxVal, maxAbsDelta, rankMap } = useMemo(() => {
    let mVal = 0.001;
    let mDelta = 0.001;
    for (let i = 0; i < 11; i++) {
      for (let j = 0; j < 11; j++) {
        mVal = Math.max(mVal, activeQuery.score_matrix_11x11[i][j]);
        if (activeWhatIf) {
          mDelta = Math.max(mDelta, Math.abs(activeWhatIf.delta_matrix_11x11[i][j]));
        }
      }
    }
    const ranks = new Map<string, number>();
    activeQuery.top_exact_scores.slice(0, 3).forEach((item, idx) => {
      ranks.set(`${item.home_goals}-${item.away_goals}`, idx + 1);
    });
    return { maxVal: mVal, maxAbsDelta: mDelta, rankMap: ranks };
  }, [activeQuery, activeWhatIf]);

  const inspected = useMemo(() => {
    if (!selectedCell) return null;
    const [r, c] = selectedCell;
    const isImp =
      effectiveMode !== "delta" &&
      (r < activeState.home_goals || c < activeState.away_goals);
    const scoreStr = `${r === 10 ? "10+" : r}–${c === 10 ? "10+" : c}`;
    const prob = activeQuery.score_matrix_11x11[r]?.[c] ?? 0;
    const delta = activeWhatIf?.delta_matrix_11x11[r]?.[c] ?? null;
    return { r, c, scoreStr, isImp, prob, delta };
  }, [selectedCell, effectiveMode, activeState, activeQuery, activeWhatIf]);

  return (
    <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
            Full Joint Distribution · 0–10+
          </p>
          <h2 className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
            {copy.heatmapTitle}
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {activeWhatIf && (
            <div className="inline-flex rounded-full p-0.5 bg-white/[0.03] border border-white/[0.08]">
              {(
                [
                  { id: "live", domId: "heatmap-mode-live-btn", lbl: copy.modeLiveMatrix },
                  { id: "whatif", domId: "heatmap-mode-whatif-btn", lbl: copy.modeWhatIfMatrix },
                  { id: "delta", domId: "heatmap-mode-delta-btn", lbl: copy.modeDeltaMatrix },
                ] as const
              ).map((m) => {
                const active = effectiveMode === m.id;
                return (
                  <button
                    key={m.id}
                    type="button"
                    id={m.domId}
                    onClick={() => setHeatmapMode(m.id)}
                    className={`relative z-10 px-3 py-1 rounded-full text-[11px] font-medium transition-colors ${
                      active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId="heatmap-mode-pill"
                        transition={SPRING_SNAPPY}
                        className="absolute inset-0 -z-10 rounded-full bg-[#F5F6F8]"
                      />
                    )}
                    {m.lbl}
                  </button>
                );
              })}
            </div>
          )}

          <div className="inline-flex rounded-full p-0.5 bg-white/[0.03] border border-white/[0.08]">
            {(
              [
                { id: "11x11", domId: "heatmap-zoom-11x11-btn", lbl: copy.viewFull11 },
                { id: "6x6", domId: "heatmap-zoom-6x6-btn", lbl: copy.viewCompact6 },
              ] as const
            ).map((z) => {
              const active = heatmapZoom === z.id;
              return (
                <button
                  key={z.id}
                  type="button"
                  id={z.domId}
                  onClick={() => setHeatmapZoom(z.id)}
                  className={`relative z-10 px-3 py-1 rounded-full text-[11px] font-medium transition-colors ${
                    active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="heatmap-zoom-pill"
                      transition={SPRING_SNAPPY}
                      className="absolute inset-0 -z-10 rounded-full bg-[#F5F6F8]"
                    />
                  )}
                  {z.lbl}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Minimalist Top Scoreline Quick Selectors */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="text-[11px] text-[#646B78] font-mono uppercase tracking-wider mr-1">
          {copy.topExactScores}
        </span>
        {activeQuery.top_exact_scores.slice(0, 4).map((sc, idx) => {
          const accent =
            sc.home_goals > sc.away_goals
              ? "text-emerald-400"
              : sc.home_goals === sc.away_goals
              ? "text-[#D1D5DB]"
              : "text-amber-400";
          return (
            <button
              key={sc.score}
              type="button"
              onClick={() => setSelectedCell([sc.home_goals, sc.away_goals])}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full btn-editorial-ghost font-mono text-[11px] tabular-nums"
            >
              <span className="text-[#646B78]">#{idx + 1}</span>
              <span className="text-[#F5F6F8] font-medium">{sc.score.replace("-", "–")}</span>
              <span className={accent}>{formatPct(sc.probability)}</span>
            </button>
          );
        })}
      </div>

      {/* Matrix Grid */}
      <div className="w-full overflow-x-auto pb-1">
        <div
          id="score-matrix-heatmap-grid"
          className={heatmapZoom === "11x11" ? "min-w-[620px]" : "min-w-[320px]"}
        >
          <div
            className="grid gap-1 mb-1"
            style={{
              gridTemplateColumns: `44px repeat(${colIndices.length}, minmax(0, 1fr))`,
            }}
          >
            <div className="text-[10px] font-mono text-[#646B78] flex items-center justify-center">
              H\A
            </div>
            {colIndices.map((j) => (
              <div
                key={`col-h-${j}`}
                className="text-center text-[11px] font-mono font-medium text-amber-400/80 py-1"
              >
                {j === 10 ? "10+" : j}
              </div>
            ))}
          </div>

          <div className="space-y-1">
            {rowIndices.map((i) => (
              <div
                key={`row-${i}`}
                className="grid gap-1"
                style={{
                  gridTemplateColumns: `44px repeat(${colIndices.length}, minmax(0, 1fr))`,
                }}
              >
                <div className="flex items-center justify-center text-[11px] font-mono font-medium text-emerald-400/80">
                  {i === 10 ? "10+" : i}
                </div>

                {colIndices.map((j) => {
                  const val = matrix[i]?.[j] ?? 0;
                  const isImpossible =
                    effectiveMode !== "delta" &&
                    (i < activeState.home_goals || j < activeState.away_goals);
                  const rank = effectiveMode !== "delta" ? rankMap.get(`${i}-${j}`) : undefined;
                  const isSelected = selectedCell?.[0] === i && selectedCell?.[1] === j;

                  const colors =
                    effectiveMode === "delta"
                      ? getDeltaCellColors(val, maxAbsDelta)
                      : getScoreCellColors(i, j, val, maxVal, isImpossible);

                  const cellDisplay =
                    effectiveMode === "delta"
                      ? Math.abs(val) < 0.0008
                        ? "·"
                        : `${val > 0 ? "+" : ""}${(val * 100).toFixed(1)}%`
                      : isImpossible
                      ? "—"
                      : val < 0.001
                      ? "<0.1%"
                      : `${(val * 100).toFixed(1)}%`;

                  return (
                    <button
                      key={`cell-${i}-${j}`}
                      type="button"
                      onClick={() => setSelectedCell([i, j])}
                      style={{
                        backgroundColor: colors.backgroundColor,
                        color: colors.textColor,
                        borderColor: isSelected ? "#F5F6F8" : "rgba(255,255,255,0.045)",
                      }}
                      className={`relative h-10 sm:h-11 rounded-lg border text-[11px] font-mono tabular-nums flex flex-col items-center justify-center transition-all duration-150 hover:scale-[1.04] hover:z-10 ${
                        isImpossible ? "cell-impossible" : ""
                      }`}
                      title={`${match.home_short} ${i === 10 ? "10+" : i} - ${
                        j === 10 ? "10+" : j
                      } ${match.away_short}: ${cellDisplay}`}
                    >
                      {rank && (
                        <span className="absolute top-0.5 right-1 text-[9px] font-medium text-[#F5F6F8]/80 leading-none">
                          #{rank}
                        </span>
                      )}
                      {isImpossible ? (
                        <Lock className="w-2.5 h-2.5 opacity-25" />
                      ) : (
                        <span className="font-medium leading-tight">{cellDisplay}</span>
                      )}
                    </button>
                  );
                })}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Animated Selected Cell Inspector */}
      <AnimatePresence initial={false}>
        {inspected && (
          <motion.div
            key={`${inspected.r}-${inspected.c}`}
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -2 }}
            transition={{ duration: 0.18, ease: EASE_EDITORIAL }}
            className="pt-3 hairline-t flex flex-wrap items-center justify-between gap-2 text-xs font-mono tabular-nums"
          >
            <div className="text-[#D1D5DB]">
              <span className="font-medium text-[#F5F6F8]">
                {match.home_team} {inspected.scoreStr} {match.away_team}
              </span>
              {inspected.isImp && (
                <span className="ml-2 text-[#646B78] font-sans">— {copy.impossibleCell}</span>
              )}
            </div>
            {!inspected.isImp && (
              <div className="flex items-center gap-4">
                <span className="text-[#9CA3AF]">
                  P{" "}
                  <strong className="text-emerald-400 font-medium">
                    {formatPct(inspected.prob, 2)}
                  </strong>
                </span>
                {inspected.delta !== null && (
                  <span className="text-[#9CA3AF]">
                    Δ What-If{" "}
                    <strong
                      className={inspected.delta >= 0 ? "text-emerald-400" : "text-rose-400"}
                    >
                      {formatSignedDelta(inspected.delta, 2)}
                    </strong>
                  </span>
                )}
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}
