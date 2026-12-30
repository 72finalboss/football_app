"use client";

import React from "react";
import { motion } from "framer-motion";
import { CheckCircle2, Layers, ShieldCheck } from "lucide-react";
import { EASE_EDITORIAL } from "@/components/motion/MotionPrimitives";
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
  regularMinutes: number;
  isPinned: boolean;
  onPin: () => void;
}

function renderFormattedMarkdownBold(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={idx} className="text-[#F5F6F8] font-semibold">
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
  regularMinutes,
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
      accent: "text-[#D1D5DB]",
    },
    {
      label: awayTeam,
      base: result.baseline.probabilities.away_win,
      sim: result.counterfactual.probabilities.away_win,
      delta: result.deltas.away_win,
      accent: "text-amber-400",
    },
  ];

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.24, ease: EASE_EDITORIAL }}
      className={`rounded-xl p-4 border space-y-3 transition-colors ${
        isPinned
          ? "bg-white/[0.045] border-white/[0.2]"
          : "surface-subtle border-white/[0.07]"
      }`}
    >
      <div className="flex items-start justify-between gap-2 text-xs">
        <span className="font-medium text-[#F5F6F8] leading-snug">
          “{result.question}”
        </span>
        <span className="shrink-0 font-mono tabular-nums text-[11px] text-[#9CA3AF]">
          {formatMinuteDisplay(result.scenario.target_minute, regularMinutes)} ·{" "}
          {result.counterfactual.state.home_goals}–
          {result.counterfactual.state.away_goals}
        </span>
      </div>

      <p className="text-xs text-[#9CA3AF] leading-relaxed">
        {renderFormattedMarkdownBold(commentary)}
      </p>

      <div className="pt-2.5 hairline-t space-y-1.5 text-xs font-mono tabular-nums">
        {rows.map((r) => (
          <div key={r.label} className="grid grid-cols-12 items-center gap-1">
            <span className={`col-span-4 font-sans font-medium truncate ${r.accent}`}>
              {r.label}
            </span>
            <span className="col-span-5 text-right text-[#9CA3AF]">
              {formatPct(r.base)} →{" "}
              <strong className="text-[#F5F6F8] font-medium">{formatPct(r.sim)}</strong>
            </span>
            <span
              className={`col-span-3 text-right font-medium ${
                r.delta > 0.0005
                  ? "text-emerald-400"
                  : r.delta < -0.0005
                  ? "text-rose-400"
                  : "text-[#646B78]"
              }`}
            >
              {formatSignedDelta(r.delta)}
            </span>
          </div>
        ))}
      </div>

      {result.survival_probability !== null &&
        result.survival_probability !== undefined && (
          <div className="pt-2 hairline-t flex items-center justify-between gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 text-[#9CA3AF]">
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
              <span>{copy.survivalProbLabel}</span>
            </span>
            <span className="font-mono font-medium tabular-nums text-emerald-400">
              {formatPct(result.survival_probability)}
            </span>
          </div>
        )}

      <button
        type="button"
        onClick={onPin}
        className={`w-full py-2 px-3 rounded-full text-xs font-medium inline-flex items-center justify-center gap-1.5 transition ${
          isPinned ? "btn-editorial-primary" : "btn-editorial-ghost text-[#E5E7EB]"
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
    </motion.div>
  );
}
