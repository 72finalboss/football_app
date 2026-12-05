"use client";

import React, { useState } from "react";
import { GitBranch, Play, Plus, Trash2 } from "lucide-react";
import { postChainedWhatIf } from "@/lib/apiClient";
import { formatMinuteDisplay, formatPct, formatSignedDelta } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  ChainedScenarioStep,
  ChainStepEventType,
  MatchSummary,
} from "@/types/match";

interface ChainedWhatIfBuilderProps {
  match: MatchSummary;
  idPrefix?: string;
}

export function ChainedWhatIfBuilder({
  match,
  idPrefix = "desktop",
}: ChainedWhatIfBuilderProps) {
  const lang = useMatchStore((s) => s.lang);
  const chainedWhatIf = useMatchStore((s) => s.chainedWhatIf);
  const applyChainedWhatIfToCharts = useMatchStore((s) => s.applyChainedWhatIfToCharts);

  const maxMin = match.total_minutes + match.added_time;
  const baseMin = Math.round(match.current_minute);

  const [steps, setSteps] = useState<ChainedScenarioStep[]>([
    { minute: Math.min(maxMin, baseMin + 5), event_type: "away_goal" },
    { minute: Math.min(maxMin, baseMin + 12), event_type: "home_red" },
  ]);
  const [loading, setLoading] = useState(false);

  const addStep = () => {
    if (steps.length >= 4) return;
    const lastMin = steps[steps.length - 1]?.minute ?? baseMin;
    setSteps([
      ...steps,
      { minute: Math.min(maxMin, lastMin + 6), event_type: "hold" },
    ]);
  };

  const updateStep = (idx: number, patch: Partial<ChainedScenarioStep>) => {
    setSteps((prev) => prev.map((s, i) => (i === idx ? { ...s, ...patch } : s)));
  };

  const removeStep = (idx: number) => {
    if (steps.length <= 1) return;
    setSteps((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleRunChain = async () => {
    setLoading(true);
    try {
      const res = await postChainedWhatIf(match, steps, lang);
      applyChainedWhatIfToCharts(res);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-3 text-xs">
      <div className="rounded-xl p-3 surface-subtle space-y-2.5">
        <div className="flex items-center justify-between">
          <span className="font-semibold text-slate-200 flex items-center gap-1.5">
            <GitBranch className="w-3.5 h-3.5 text-emerald-400" />
            <span>
              {lang === "vi"
                ? "Ghép chuỗi 2–4 biến cố tương lai"
                : "Compose 2–4 Sequential Events"}
            </span>
          </span>
          {steps.length < 4 && (
            <button
              type="button"
              onClick={addStep}
              className="inline-flex items-center gap-1 px-2 py-1 rounded bg-slate-800 text-emerald-300 hover:bg-slate-700 font-semibold"
            >
              <Plus className="w-3 h-3" />
              <span>{lang === "vi" ? "Thêm bước" : "Add Step"}</span>
            </button>
          )}
        </div>

        <div className="space-y-2">
          {steps.map((st, idx) => (
            <div key={idx} className="flex items-center gap-1.5">
              <span className="font-mono text-slate-500 w-4">#{idx + 1}</span>
              <input
                type="number"
                min={baseMin}
                max={maxMin}
                value={st.minute}
                onChange={(e) =>
                  updateStep(idx, {
                    minute: Math.min(maxMin, Math.max(baseMin, Number(e.target.value) || baseMin)),
                  })
                }
                className="w-14 rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 font-mono text-white text-center"
              />
              <select
                value={st.event_type}
                onChange={(e) =>
                  updateStep(idx, { event_type: e.target.value as ChainStepEventType })
                }
                className="flex-1 min-w-0 rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white"
              >
                <option value="home_goal">⚽ {match.home_short} {lang === "vi" ? "ghi bàn" : "Scores"}</option>
                <option value="away_goal">⚽ {match.away_short} {lang === "vi" ? "ghi bàn" : "Scores"}</option>
                <option value="home_red">🟥 {match.home_short} {lang === "vi" ? "thẻ đỏ" : "Red Card"}</option>
                <option value="away_red">🟥 {match.away_short} {lang === "vi" ? "thẻ đỏ" : "Red Card"}</option>
                <option value="hold">🛡️ {lang === "vi" ? "Giữ nguyên tỉ số" : "Hold Score"}</option>
              </select>
              {steps.length > 1 && (
                <button
                  type="button"
                  onClick={() => removeStep(idx)}
                  className="p-1.5 rounded-lg text-slate-400 hover:text-red-400"
                  aria-label="Remove step"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          ))}
        </div>
      </div>

      <button
        type="button"
        id={`${idPrefix}-run-chain-whatif-btn`}
        disabled={loading}
        onClick={() => void handleRunChain()}
        className="w-full py-2.5 px-4 rounded-xl bg-emerald-500 text-slate-950 font-bold inline-flex items-center justify-center gap-1.5 hover:bg-emerald-400 transition disabled:opacity-50"
      >
        <Play className="w-3.5 h-3.5" />
        <span>
          {lang === "vi"
            ? "Chạy Thác Đảo Chiều & Ghost Ribbon"
            : "Run Causal Waterfall & Ghost Ribbon"}
        </span>
      </button>

      {/* Cascading Probability Waterfall Results */}
      {chainedWhatIf && (
        <div className="rounded-xl p-3 bg-slate-900/95 border border-emerald-500/40 space-y-2.5">
          <div className="flex items-center justify-between font-mono text-[11px]">
            <span className="font-sans font-bold text-emerald-300">
              {lang === "vi" ? "Thác Biến Thiên Xác Suất" : "Probability Waterfall"}
            </span>
            <span className="text-slate-400">
              {lang === "vi" ? "Xác suất giữ nhịp:" : "Path hold:"}{" "}
              <strong className="text-white">
                {formatPct(chainedWhatIf.joint_hold_likelihood)}
              </strong>
            </span>
          </div>

          <div className="space-y-1.5">
            {chainedWhatIf.steps.map((st) => (
              <div
                key={st.step_index}
                className="rounded-lg p-2 bg-slate-950/80 border border-slate-800 space-y-1"
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-white">
                    {formatMinuteDisplay(st.minute)} · {lang === "vi" ? st.label_vi : st.label_en}
                  </span>
                  <span className="font-mono text-slate-400">{st.score_after}</span>
                </div>
                <div className="grid grid-cols-3 font-mono tabular-nums text-[11px]">
                  <span className="text-emerald-400">
                    {match.home_short} {formatPct(st.probabilities_after.home_win)} (
                    {formatSignedDelta(st.step_deltas.home_win)})
                  </span>
                  <span className="text-center text-slate-300">
                    X {formatPct(st.probabilities_after.draw)}
                  </span>
                  <span className="text-right text-orange-400">
                    {match.away_short} {formatPct(st.probabilities_after.away_win)} (
                    {formatSignedDelta(st.step_deltas.away_win)})
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
