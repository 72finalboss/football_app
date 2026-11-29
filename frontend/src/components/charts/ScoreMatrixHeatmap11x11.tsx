"use client";

import React, { useMemo, useState } from "react";
import { Lock } from "lucide-react";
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

  const effectiveMode =
    activeWhatIf === null && heatmapMode !== "live" ? "live" : heatmapMode;

  const activeQuery =
    effectiveMode === "whatif" && activeWhatIf
      ? activeWhatIf.counterfactual
      : baseQuery;

  const matrix =
    effectiveMode === "delta" && activeWhatIf
      ? activeWhatIf.delta_matrix_11x11
      : activeQuery.score_matrix_11x11;

  const activeState = activeQuery.state;

  // Determine 6x6 Focus Zoom window starting from current goals (clamped to 0..5)
  const rowIndices = useMemo(() => {
    if (heatmapZoom === "11x11") {
      return Array.from({ length: 11 }, (_, i) => i);
    }
    const startRow = Math.min(5, Math.max(0, activeState.home_goals));
    return Array.from({ length: 6 }, (_, k) => startRow + k);
  }, [heatmapZoom, activeState.home_goals]);

  const colIndices = useMemo(() => {
    if (heatmapZoom === "11x11") {
      return Array.from({ length: 11 }, (_, j) => j);
    }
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
    <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
      {/* Header & Controls */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base sm:text-lg font-bold text-white">
            {copy.heatmapTitle}
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">{copy.heatmapSubtitle}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {/* Matrix Mode Switcher (Live / What-If / Delta) */}
          {activeWhatIf && (
            <div className="inline-flex rounded-lg p-0.5 surface-subtle">
              <button
                type="button"
                id="heatmap-mode-live-btn"
                onClick={() => setHeatmapMode("live")}
                className={`px-2.5 py-1 rounded-md font-semibold transition ${
                  effectiveMode === "live"
                    ? "bg-slate-700 text-white"
                    : "text-slate-400 hover:text-white"
                }`}
              >
                {copy.modeLiveMatrix}
              </button>
              <button
                type="button"
                id="heatmap-mode-whatif-btn"
                onClick={() => setHeatmapMode("whatif")}
                className={`px-2.5 py-1 rounded-md font-semibold transition ${
                  effectiveMode === "whatif"
                    ? "bg-emerald-500 text-slate-950"
                    : "text-slate-400 hover:text-white"
                }`}
              >
                {copy.modeWhatIfMatrix}
              </button>
              <button
                type="button"
                id="heatmap-mode-delta-btn"
                onClick={() => setHeatmapMode("delta")}
                className={`px-2.5 py-1 rounded-md font-semibold transition ${
                  effectiveMode === "delta"
                    ? "bg-amber-500 text-slate-950"
                    : "text-slate-400 hover:text-white"
                }`}
              >
                {copy.modeDeltaMatrix}
              </button>
            </div>
          )}

          {/* 11x11 vs 6x6 Focus Zoom Toggle */}
          <div className="inline-flex rounded-lg p-0.5 surface-subtle">
            <button
              type="button"
              id="heatmap-zoom-11x11-btn"
              onClick={() => setHeatmapZoom("11x11")}
              className={`px-2.5 py-1 rounded-md font-semibold transition ${
                heatmapZoom === "11x11"
                  ? "bg-slate-700 text-white"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {copy.viewFull11}
            </button>
            <button
              type="button"
              id="heatmap-zoom-6x6-btn"
              onClick={() => setHeatmapZoom("6x6")}
              className={`px-2.5 py-1 rounded-md font-semibold transition ${
                heatmapZoom === "6x6"
                  ? "bg-slate-700 text-white"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {copy.viewCompact6}
            </button>
          </div>
        </div>
      </div>

      {/* Top 3 Exact Score Badges */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="text-slate-400 font-medium">{copy.topExactScores}:</span>
        {activeQuery.top_exact_scores.slice(0, 4).map((sc, idx) => {
          const zoneColor =
            sc.home_goals > sc.away_goals
              ? "text-emerald-300 border-emerald-500/35 bg-emerald-500/10"
              : sc.home_goals === sc.away_goals
              ? "text-amber-300 border-amber-500/35 bg-amber-500/10"
              : "text-orange-300 border-orange-500/35 bg-orange-500/10";
          return (
            <button
              key={sc.score}
              type="button"
              onClick={() => setSelectedCell([sc.home_goals, sc.away_goals])}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border font-mono tabular-nums transition ${zoneColor}`}
            >
              <span className="font-bold opacity-80">#{idx + 1}</span>
              <span className="font-bold text-white">{sc.score}</span>
              <span>{formatPct(sc.probability)}</span>
            </button>
          );
        })}
      </div>

      {/* 11x11 (or 6x6) Matrix Grid */}
      <div className="w-full overflow-x-auto pb-1">
        <div
          id="score-matrix-heatmap-grid"
          className={heatmapZoom === "11x11" ? "min-w-[620px]" : "min-w-[320px]"}
        >
          {/* Column Header: Away Goals */}
          <div
            className="grid gap-1 mb-1"
            style={{
              gridTemplateColumns: `46px repeat(${colIndices.length}, minmax(0, 1fr))`,
            }}
          >
            <div className="text-[10px] font-mono text-slate-500 flex items-center justify-center">
              H \ A
            </div>
            {colIndices.map((j) => (
              <div
                key={`col-h-${j}`}
                className="text-center text-xs font-mono font-semibold text-orange-300/90 py-1 rounded bg-orange-500/10"
              >
                {j === 10 ? "10+" : j}
              </div>
            ))}
          </div>

          {/* Matrix Rows: Home Goals */}
          <div className="space-y-1">
            {rowIndices.map((i) => (
              <div
                key={`row-${i}`}
                className="grid gap-1"
                style={{
                  gridTemplateColumns: `46px repeat(${colIndices.length}, minmax(0, 1fr))`,
                }}
              >
                {/* Row Header */}
                <div className="flex items-center justify-center text-xs font-mono font-semibold text-emerald-300/90 rounded bg-emerald-500/10">
                  {i === 10 ? "10+" : i}
                </div>

                {colIndices.map((j) => {
                  const val = matrix[i]?.[j] ?? 0;
                  const isImpossible =
                    effectiveMode !== "delta" &&
                    (i < activeState.home_goals || j < activeState.away_goals);
                  const rank =
                    effectiveMode !== "delta" ? rankMap.get(`${i}-${j}`) : undefined;
                  const isSelected =
                    selectedCell?.[0] === i && selectedCell?.[1] === j;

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
                        borderColor: isSelected ? "#F8FAFC" : colors.borderColor,
                      }}
                      className={`relative h-10 sm:h-11 rounded-md border text-[11px] font-mono tabular-nums flex flex-col items-center justify-center transition hover:brightness-125 ${
                        isImpossible ? "cell-impossible" : ""
                      }`}
                      title={`${match.home_short} ${i === 10 ? "10+" : i} - ${
                        j === 10 ? "10+" : j
                      } ${match.away_short}: ${cellDisplay}`}
                    >
                      {rank && (
                        <span className="absolute top-0.5 right-1 text-[9px] font-bold text-amber-300 leading-none">
                          #{rank}
                        </span>
                      )}
                      {isImpossible ? (
                        <Lock className="w-3 h-3 opacity-30" />
                      ) : (
                        <span className="font-semibold leading-tight">
                          {cellDisplay}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Selected Cell Readout Footer */}
      {inspected && (
        <div className="rounded-xl px-3.5 py-2.5 surface-subtle flex flex-wrap items-center justify-between gap-2 text-xs font-mono tabular-nums">
          <div className="text-slate-200">
            <span className="font-bold text-white">
              {match.home_team} {inspected.scoreStr} {match.away_team}
            </span>
            {inspected.isImp && (
              <span className="ml-2 text-slate-400 font-sans">
                — {copy.impossibleCell}
              </span>
            )}
          </div>
          {!inspected.isImp && (
            <div className="flex items-center gap-3">
              <span>
                P ={" "}
                <strong className="text-emerald-300">
                  {formatPct(inspected.prob, 2)}
                </strong>
              </span>
              {inspected.delta !== null && (
                <span>
                  Δ What-If ={" "}
                  <strong
                    className={
                      inspected.delta >= 0 ? "text-emerald-400" : "text-red-400"
                    }
                  >
                    {formatSignedDelta(inspected.delta, 2)}
                  </strong>
                </span>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
