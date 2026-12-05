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
  idPrefix = "desktop",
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
      {/* Target Minute Slider */}
      <div className="rounded-xl p-3 surface-subtle space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-slate-300 font-medium">{copy.targetMinute}</span>
          <span className="font-mono font-bold tabular-nums text-emerald-400 text-sm">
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

      {/* Hypothetical Score Steppers */}
      <div className="rounded-xl p-3 surface-subtle space-y-2.5">
        <div className="text-slate-300 font-medium">{copy.hypotheticalScore}</div>
        <div className="grid grid-cols-2 gap-2.5">
          {/* Home Goals */}
          <div className="rounded-lg bg-slate-950/70 p-2.5 border border-slate-800 flex items-center justify-between">
            <span className="font-semibold text-emerald-300 truncate mr-1">
              {match.home_short}
            </span>
            <div className="inline-flex items-center gap-2 font-mono tabular-nums">
              <button
                type="button"
                disabled={homeGoals <= match.state.home_goals}
                onClick={() => {
                  const next = Math.max(match.state.home_goals, homeGoals - 1);
                  setHomeGoals(next);
                  triggerSim({ hg: next });
                }}
                className="w-6 h-6 rounded bg-slate-800 flex items-center justify-center disabled:opacity-30 hover:bg-slate-700"
              >
                <Minus className="w-3 h-3" />
              </button>
              <span className="text-sm font-bold text-white w-4 text-center">
                {homeGoals}
              </span>
              <button
                type="button"
                onClick={() => {
                  const next = Math.min(10, homeGoals + 1);
                  setHomeGoals(next);
                  triggerSim({ hg: next });
                }}
                className="w-6 h-6 rounded bg-slate-800 flex items-center justify-center hover:bg-slate-700"
              >
                <Plus className="w-3 h-3" />
              </button>
            </div>
          </div>

          {/* Away Goals */}
          <div className="rounded-lg bg-slate-950/70 p-2.5 border border-slate-800 flex items-center justify-between">
            <span className="font-semibold text-orange-300 truncate mr-1">
              {match.away_short}
            </span>
            <div className="inline-flex items-center gap-2 font-mono tabular-nums">
              <button
                type="button"
                disabled={awayGoals <= match.state.away_goals}
                onClick={() => {
                  const next = Math.max(match.state.away_goals, awayGoals - 1);
                  setAwayGoals(next);
                  triggerSim({ ag: next });
                }}
                className="w-6 h-6 rounded bg-slate-800 flex items-center justify-center disabled:opacity-30 hover:bg-slate-700"
              >
                <Minus className="w-3 h-3" />
              </button>
              <span className="text-sm font-bold text-white w-4 text-center">
                {awayGoals}
              </span>
              <button
                type="button"
                onClick={() => {
                  const next = Math.min(10, awayGoals + 1);
                  setAwayGoals(next);
                  triggerSim({ ag: next });
                }}
                className="w-6 h-6 rounded bg-slate-800 flex items-center justify-center hover:bg-slate-700"
              >
                <Plus className="w-3 h-3" />
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Hypothetical Red Cards Steppers */}
      <div className="rounded-xl p-3 surface-subtle space-y-2.5">
        <div className="text-slate-300 font-medium">{copy.hypotheticalReds}</div>
        <div className="grid grid-cols-2 gap-2.5">
          <div className="rounded-lg bg-slate-950/70 p-2.5 border border-slate-800 flex items-center justify-between">
            <span className="text-slate-300">🟥 {match.home_short}</span>
            <div className="inline-flex items-center gap-2 font-mono tabular-nums">
              <button
                type="button"
                disabled={homeReds <= match.state.home_reds}
                onClick={() => {
                  const next = Math.max(match.state.home_reds, homeReds - 1);
                  setHomeReds(next);
                  triggerSim({ hr: next });
                }}
                className="w-6 h-6 rounded bg-slate-800 flex items-center justify-center disabled:opacity-30"
              >
                <Minus className="w-3 h-3" />
              </button>
              <span className="text-sm font-bold text-red-400 w-4 text-center">
                {homeReds}
              </span>
              <button
                type="button"
                onClick={() => {
                  const next = Math.min(4, homeReds + 1);
                  setHomeReds(next);
                  triggerSim({ hr: next });
                }}
                className="w-6 h-6 rounded bg-slate-800 flex items-center justify-center"
              >
                <Plus className="w-3 h-3" />
              </button>
            </div>
          </div>

          <div className="rounded-lg bg-slate-950/70 p-2.5 border border-slate-800 flex items-center justify-between">
            <span className="text-slate-300">🟥 {match.away_short}</span>
            <div className="inline-flex items-center gap-2 font-mono tabular-nums">
              <button
                type="button"
                disabled={awayReds <= match.state.away_reds}
                onClick={() => {
                  const next = Math.max(match.state.away_reds, awayReds - 1);
                  setAwayReds(next);
                  triggerSim({ ar: next });
                }}
                className="w-6 h-6 rounded bg-slate-800 flex items-center justify-center disabled:opacity-30"
              >
                <Minus className="w-3 h-3" />
              </button>
              <span className="text-sm font-bold text-red-400 w-4 text-center">
                {awayReds}
              </span>
              <button
                type="button"
                onClick={() => {
                  const next = Math.min(4, awayReds + 1);
                  setAwayReds(next);
                  triggerSim({ ar: next });
                }}
                className="w-6 h-6 rounded bg-slate-800 flex items-center justify-center"
              >
                <Plus className="w-3 h-3" />
              </button>
            </div>
          </div>
        </div>
      </div>

      <button
        type="button"
        id={`${idPrefix}-apply-slider-whatif-btn`}
        disabled={loading}
        onClick={() => triggerSim({})}
        className="w-full py-2.5 px-4 rounded-xl bg-emerald-500 text-slate-950 font-bold inline-flex items-center justify-center gap-2 hover:bg-emerald-400 transition disabled:opacity-50"
      >
        <Sliders className="w-4 h-4" />
        <span>{copy.applySliderBtn}</span>
      </button>
    </div>
  );
}
