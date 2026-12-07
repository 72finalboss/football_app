"use client";

import React, { useEffect, useState } from "react";
import { Minus, Plus, Sliders } from "lucide-react";
import { t } from "@/lib/i18n";
import { formatMinuteDisplay } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchSummary, WhatIfQueryRequest } from "@/types/match";

interface InteractiveScenarioSlidersProps {
  match: MatchSummary;
  loading: boolean;
  onSimulate: (overrides: Omit<WhatIfQueryRequest, "lang">) => Promise<unknown>;
  idPrefix?: string;
}

export function InteractiveScenarioSliders({
  match,
  loading,
  onSimulate,
  idPrefix = "drawer",
}: InteractiveScenarioSlidersProps) {
  const lang = useMatchStore((s) => s.lang);
  const copy = t(lang);

  const maxMin = match.total_minutes + match.added_time;
  const [targetMin, setTargetMin] = useState<number>(
    Math.min(maxMin, Math.round(match.current_minute + 10))
  );
  const [homeGoals, setHomeGoals] = useState<number>(match.state.home_goals);
  const [awayGoals, setAwayGoals] = useState<number>(match.state.away_goals);
  const [homeReds, setHomeReds] = useState<number>(match.state.home_reds);
  const [awayReds, setAwayReds] = useState<number>(match.state.away_reds);

  useEffect(() => {
    setHomeGoals((prev) => Math.max(prev, match.state.home_goals));
    setAwayGoals((prev) => Math.max(prev, match.state.away_goals));
    setHomeReds((prev) => Math.max(prev, match.state.home_reds));
    setAwayReds((prev) => Math.max(prev, match.state.away_reds));
  }, [
    match.state.home_goals,
    match.state.away_goals,
    match.state.home_reds,
    match.state.away_reds,
  ]);

  const triggerSim = (next: {
    m?: number;
    hg?: number;
    ag?: number;
    hr?: number;
    ar?: number;
  }) => {
    const m = next.m ?? targetMin;
    const hg = next.hg ?? homeGoals;
    const ag = next.ag ?? awayGoals;
    const hr = next.hr ?? homeReds;
    const ar = next.ar ?? awayReds;
    void onSimulate({
      override_minute: m,
      override_home_goals: hg,
      override_away_goals: ag,
      override_home_reds: hr,
      override_away_reds: ar,
    });
  };

  return (
    <div className="space-y-4 text-xs">
      <div className="py-3 hairline-t hairline-b space-y-2.5">
        <div className="flex items-center justify-between">
          <span className="text-[#9CA3AF]">{copy.targetMinute}</span>
          <span className="font-mono font-medium tabular-nums text-[#F5F6F8] text-sm">
            {formatMinuteDisplay(targetMin, match.total_minutes)}
          </span>
        </div>
        <input
          type="range"
          id={`${idPrefix}-whatif-slider-minute`}
          min={Math.round(match.current_minute)}
          max={maxMin}
          step={1}
          value={targetMin}
          onChange={(e) => {
            const m = Number(e.target.value);
            setTargetMin(m);
            triggerSim({ m });
          }}
          className="pitch-slider w-full"
        />
      </div>

      {/* Hypothetical Goals (Direct Number Input + Steppers) */}
      <div className="space-y-2.5">
        <div className="text-[10px] font-mono uppercase tracking-wider text-[#646B78]">
          {copy.hypotheticalScore}
        </div>
        <div className="grid grid-cols-2 gap-2.5">
          {[
            {
              key: "home",
              short: match.home_short,
              tone: "text-emerald-400",
              val: homeGoals,
              min: match.state.home_goals,
              set: (v: number) => {
                const next = Math.max(match.state.home_goals, Math.min(10, v));
                setHomeGoals(next);
                triggerSim({ hg: next });
              },
            },
            {
              key: "away",
              short: match.away_short,
              tone: "text-amber-400",
              val: awayGoals,
              min: match.state.away_goals,
              set: (v: number) => {
                const next = Math.max(match.state.away_goals, Math.min(10, v));
                setAwayGoals(next);
                triggerSim({ ag: next });
              },
            },
          ].map((s) => (
            <div
              key={`goals-${s.key}`}
              className="rounded-xl px-3 py-2.5 surface-subtle flex items-center justify-between gap-1.5"
            >
              <span className={`font-medium truncate ${s.tone}`}>{s.short}</span>
              <div className="inline-flex items-center gap-1.5 font-mono tabular-nums">
                <button
                  type="button"
                  disabled={s.val <= s.min}
                  onClick={() => s.set(s.val - 1)}
                  className="w-6 h-6 rounded-full btn-editorial-ghost flex items-center justify-center disabled:opacity-25"
                >
                  <Minus className="w-3 h-3" />
                </button>
                <input
                  type="number"
                  id={`${idPrefix}-whatif-${s.key}-goals-input`}
                  min={s.min}
                  max={10}
                  value={s.val}
                  onChange={(e) => s.set(Number(e.target.value) || s.min)}
                  className="w-9 text-center py-0.5 rounded-md bg-[#090A0C] border border-white/[0.1] text-sm font-medium text-[#F5F6F8] focus:outline-none focus:border-white/30"
                />
                <button
                  type="button"
                  onClick={() => s.set(s.val + 1)}
                  className="w-6 h-6 rounded-full btn-editorial-ghost flex items-center justify-center"
                >
                  <Plus className="w-3 h-3" />
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Hypothetical Red Cards (Direct Editable Number Input + Steppers) */}
      <div className="space-y-2.5">
        <div className="text-[10px] font-mono uppercase tracking-wider text-[#646B78]">
          {copy.hypotheticalReds} (0–4)
        </div>
        <div className="grid grid-cols-2 gap-2.5">
          {[
            {
              key: "home",
              short: match.home_short,
              val: homeReds,
              min: match.state.home_reds,
              set: (v: number) => {
                const next = Math.max(match.state.home_reds, Math.min(4, v));
                setHomeReds(next);
                triggerSim({ hr: next });
              },
            },
            {
              key: "away",
              short: match.away_short,
              val: awayReds,
              min: match.state.away_reds,
              set: (v: number) => {
                const next = Math.max(match.state.away_reds, Math.min(4, v));
                setAwayReds(next);
                triggerSim({ ar: next });
              },
            },
          ].map((r) => (
            <div
              key={`reds-${r.key}`}
              className="rounded-xl px-3 py-2.5 surface-subtle flex items-center justify-between gap-1.5"
            >
              <span className="inline-flex items-center gap-1.5 text-[#D1D5DB]">
                <span className="w-1.5 h-2.5 rounded-[1px] bg-rose-500 inline-block" />
                <span>{r.short}</span>
              </span>
              <div className="inline-flex items-center gap-1.5 font-mono tabular-nums">
                <button
                  type="button"
                  disabled={r.val <= r.min}
                  onClick={() => r.set(r.val - 1)}
                  className="w-6 h-6 rounded-full btn-editorial-ghost flex items-center justify-center disabled:opacity-25"
                >
                  <Minus className="w-3 h-3" />
                </button>
                <input
                  type="number"
                  id={`${idPrefix}-whatif-${r.key}-reds-input`}
                  min={r.min}
                  max={4}
                  value={r.val}
                  onChange={(e) => r.set(Number(e.target.value) || r.min)}
                  className="w-9 text-center py-0.5 rounded-md bg-[#090A0C] border border-white/[0.1] text-sm font-medium text-rose-400 focus:outline-none focus:border-rose-400/50"
                />
                <button
                  type="button"
                  onClick={() => r.set(r.val + 1)}
                  className="w-6 h-6 rounded-full btn-editorial-ghost flex items-center justify-center"
                >
                  <Plus className="w-3 h-3" />
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      <button
        type="button"
        id={`${idPrefix}-apply-slider-whatif-btn`}
        disabled={loading}
        onClick={() => triggerSim({})}
        className="w-full py-2.5 px-4 rounded-full btn-editorial-primary inline-flex items-center justify-center gap-2 disabled:opacity-45"
      >
        <Sliders className="w-3.5 h-3.5" />
        <span>{copy.applySliderBtn}</span>
      </button>
    </div>
  );
}
