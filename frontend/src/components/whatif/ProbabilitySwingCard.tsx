"use client";

import React from "react";
import { CheckCircle2, Layers, ShieldCheck } from "lucide-react";
import { t } from "@/lib/i18n";
import {
  formatMinuteDisplay,
  formatPct,
  formatSignedDelta,
} from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { WhatIfSimulationResponse } from "@/types/match";

interface ProbabilitySwingCardProps {
  result: WhatIfSimulationResponse;
  homeTeam: string;
  awayTeam: string;
  isPinned: boolean;
  onPin: () => void;
}

function renderFormattedMarkdownBold(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={idx} className="text-white font-semibold">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

export function ProbabilitySwingCard({
  result,
  homeTeam,
  awayTeam,
  isPinned,
  onPin,
}: ProbabilitySwingCardProps) {
  const lang = useMatchStore((s) => s.lang);
  const copy = t(lang);

  const commentary = lang === "vi" ? result.answer_vi : result.answer_en;
  const rows = [
    {
      label: homeTeam,
      base: result.baseline.probabilities.home_win,
      sim: result.counterfactual.probabilities.home_win,
      delta: result.deltas.home_win,
      accent: "text-emerald-400",
    },
    {
      label: copy.draw,
      base: result.baseline.probabilities.draw,
      sim: result.counterfactual.probabilities.draw,
      delta: result.deltas.draw,
      accent: "text-slate-200",
    },
    {
      label: awayTeam,
      base: result.baseline.probabilities.away_win,
      sim: result.counterfactual.probabilities.away_win,
      delta: result.deltas.away_win,
      accent: "text-orange-400",
    },
  ];

  return (
    <div
      className={`rounded-xl p-3.5 border space-y-3 transition ${
        isPinned
          ? "bg-slate-900/95 border-emerald-500/45"
          : "surface-subtle border-slate-800"
      }`}
    >
      {/* Question Header */}
      <div className="flex items-start justify-between gap-2 text-xs">
        <span className="font-medium text-emerald-300 leading-snug">
          “{result.question}”
        </span>
        <span className="shrink-0 px-2 py-0.5 rounded bg-slate-800 font-mono tabular-nums text-[11px] text-slate-300">
          {formatMinuteDisplay(result.scenario.target_minute)} ·{" "}
          {result.counterfactual.state.home_goals}–
          {result.counterfactual.state.away_goals}
        </span>
      </div>

      {/* Analyst Natural-Language Commentary */}
      <p className="text-xs text-slate-300 leading-relaxed">
        {renderFormattedMarkdownBold(commentary)}
      </p>

      {/* Baseline -> Counterfactual Swing Table */}
      <div className="rounded-lg bg-slate-950/75 border border-slate-800/90 p-2.5 space-y-1.5 text-xs font-mono tabular-nums">
        {rows.map((r) => (
          <div
            key={r.label}
            className="grid grid-cols-12 items-center gap-1"
          >
            <span className={`col-span-4 font-sans font-medium truncate ${r.accent}`}>
              {r.label}
            </span>
            <span className="col-span-5 text-right text-slate-300">
              {formatPct(r.base)} →{" "}
              <strong className="text-white">{formatPct(r.sim)}</strong>
            </span>
            <span
              className={`col-span-3 text-right font-bold ${
                r.delta > 0.0005
                  ? "text-emerald-400"
                  : r.delta < -0.0005
                  ? "text-red-400"
                  : "text-slate-400"
              }`}
            >
              {formatSignedDelta(r.delta)}
            </span>
          </div>
        ))}
      </div>

      {/* Conditional Hold-Score Survival Pill */}
      {result.survival_probability !== null &&
        result.survival_probability !== undefined && (
          <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-emerald-500/10 border border-emerald-500/25 text-xs">
            <span className="inline-flex items-center gap-1.5 text-slate-300">
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
              <span>{copy.survivalProbLabel}</span>
            </span>
            <span className="font-mono font-bold tabular-nums text-emerald-300">
              {formatPct(result.survival_probability)}
            </span>
          </div>
        )}

      {/* Pin / Apply to 11x11 Heatmap & Ghost Ribbon Action */}
      <button
        type="button"
        onClick={onPin}
        className={`w-full py-1.5 px-3 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1.5 transition ${
          isPinned
            ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
            : "bg-slate-800 text-slate-200 hover:bg-slate-700"
        }`}
      >
        {isPinned ? (
          <>
            <CheckCircle2 className="w-3.5 h-3.5" />
            <span>{copy.applyToCharts}</span>
          </>
        ) : (
          <>
            <Layers className="w-3.5 h-3.5" />
            <span>{copy.pinToCharts}</span>
          </>
        )}
      </button>
    </div>
  );
}
