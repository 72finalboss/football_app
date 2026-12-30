"use client";

import React, { useState } from "react";
import { motion } from "framer-motion";
import { Play, Plus, Trash2 } from "lucide-react";
import { EASE_EDITORIAL } from "@/components/motion/MotionPrimitives";
import { runChainedWhatIf } from "@/lib/apiClient";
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

/** A step while it is edited: its minute as typed. */
interface DraftStep {
  minute: string;
  event_type: ChainStepEventType;
}

export function ChainedWhatIfBuilder({
  match,
  idPrefix = "drawer",
}: ChainedWhatIfBuilderProps) {
  const lang = useMatchStore((s) => s.lang);
  const chainedWhatIf = useMatchStore((s) => s.chainedWhatIf);
  const applyChainedWhatIfToCharts = useMatchStore((s) => s.applyChainedWhatIfToCharts);

  const maxMin = match.total_minutes + match.added_time;
  const baseMin = Math.round(match.current_minute);

  const [steps, setSteps] = useState<DraftStep[]>([
    { minute: String(Math.min(maxMin, baseMin + 5)), event_type: "away_goal" },
    { minute: String(Math.min(maxMin, baseMin + 12)), event_type: "home_red" },
  ]);

  /** The minute a typed text stands for: within what is left of the match, now when it is not a number. */
  const minuteOf = (text: string) => {
    const n = Math.round(Number(text));
    return text.trim() && Number.isFinite(n) ? Math.min(maxMin, Math.max(baseMin, n)) : baseMin;
  };
  const [loading, setLoading] = useState(false);

  const addStep = () => {
    if (steps.length >= 4) return;
    const lastMin = minuteOf(steps[steps.length - 1].minute);
    setSteps([
      ...steps,
      { minute: String(Math.min(maxMin, lastMin + 6)), event_type: "hold" },
    ]);
  };

  const updateStep = (idx: number, patch: Partial<DraftStep>) => {
    setSteps((prev) => prev.map((s, i) => (i === idx ? { ...s, ...patch } : s)));
  };

  const removeStep = (idx: number) => {
    if (steps.length <= 1) return;
    setSteps((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleRunChain = async () => {
    const settled: ChainedScenarioStep[] = steps.map((s) => ({ ...s, minute: minuteOf(s.minute) }));
    setSteps(settled.map((s) => ({ ...s, minute: String(s.minute) })));
    setLoading(true);
    try {
      const res = await runChainedWhatIf(match, settled, lang);
      applyChainedWhatIfToCharts(res);
    } catch (err) {
      console.warn("Chained What-If simulation failed.", err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4 text-xs">
      <div className="py-3 hairline-t hairline-b space-y-2.5">
        <div className="flex items-center justify-between">
          <span className="text-[10px] font-mono uppercase tracking-wider text-[#9CA3AF]">
            {lang === "vi" ? "Ghép chuỗi 2–4 biến cố" : "Compose 2–4 Sequential Events"}
          </span>
          {steps.length < 4 && (
            <button
              type="button"
              onClick={addStep}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full btn-editorial-ghost text-[11px]"
            >
              <Plus className="w-3 h-3" />
              <span>{lang === "vi" ? "Thêm bước" : "Add Step"}</span>
            </button>
          )}
        </div>

        <div className="space-y-2">
          {steps.map((st, idx) => (
            <div key={idx} className="flex items-center gap-2">
              <span className="font-mono text-[10px] text-[#646B78] w-4">0{idx + 1}</span>
              <input
                type="number"
                min={baseMin}
                max={maxMin}
                value={st.minute}
                onChange={(e) => updateStep(idx, { minute: e.target.value })}
                onBlur={() => updateStep(idx, { minute: String(minuteOf(st.minute)) })}
                className="w-14 rounded-xl px-2 py-1.5 bg-[#090A0C] border border-white/[0.1] font-mono text-[#F5F6F8] text-center"
              />
              <select
                value={st.event_type}
                onChange={(e) =>
                  updateStep(idx, { event_type: e.target.value as ChainStepEventType })
                }
                className="flex-1 min-w-0 rounded-xl px-2.5 py-1.5 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8]"
              >
                <option value="home_goal">{match.home_short} {lang === "vi" ? "ghi bàn" : "Scores"}</option>
                <option value="away_goal">{match.away_short} {lang === "vi" ? "ghi bàn" : "Scores"}</option>
                <option value="home_red">{match.home_short} {lang === "vi" ? "thẻ đỏ" : "Red Card"}</option>
                <option value="away_red">{match.away_short} {lang === "vi" ? "thẻ đỏ" : "Red Card"}</option>
                <option value="hold">{lang === "vi" ? "Giữ nguyên tỉ số" : "Hold Score"}</option>
              </select>
              {steps.length > 1 && (
                <button
                  type="button"
                  onClick={() => removeStep(idx)}
                  className="p-1.5 rounded-full text-[#646B78] hover:text-rose-400 transition"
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
        className="w-full py-2.5 px-4 rounded-full btn-editorial-primary inline-flex items-center justify-center gap-1.5 disabled:opacity-45"
      >
        <Play className="w-3.5 h-3.5" />
        <span>
          {lang === "vi"
            ? "Chạy thác đảo chiều & Ghost Ribbon"
            : "Run Causal Waterfall & Ghost Ribbon"}
        </span>
      </button>

      {chainedWhatIf && (
        <motion.div
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
          className="pt-3 hairline-t space-y-2.5"
        >
          <div className="flex items-center justify-between font-mono text-[11px]">
            <span className="font-sans font-medium text-[#F5F6F8]">
              {lang === "vi" ? "Thác biến thiên xác suất" : "Probability Waterfall"}
            </span>
            <span className="text-[#9CA3AF]">
              {lang === "vi" ? "Giữ nhịp" : "Hold"}{" "}
              <strong className="text-emerald-400 font-medium">
                {formatPct(chainedWhatIf.joint_hold_likelihood)}
              </strong>
            </span>
          </div>

          <div className="divide-y divide-white/[0.06]">
            {chainedWhatIf.steps.map((st) => (
              <div key={st.step_index} className="py-2.5 space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[#F5F6F8]">
                    {formatMinuteDisplay(st.minute, match.total_minutes)} · {lang === "vi" ? st.label_vi : st.label_en}
                  </span>
                  <span className="font-mono text-[#9CA3AF]">{st.score_after}</span>
                </div>
                <div className="grid grid-cols-3 font-mono tabular-nums text-[11px]">
                  <span className="text-emerald-400">
                    {match.home_short} {formatPct(st.probabilities_after.home_win)} (
                    {formatSignedDelta(st.step_deltas.home_win)})
                  </span>
                  <span className="text-center text-[#9CA3AF]">
                    X {formatPct(st.probabilities_after.draw)}
                  </span>
                  <span className="text-right text-amber-400">
                    {match.away_short} {formatPct(st.probabilities_after.away_win)} (
                    {formatSignedDelta(st.step_deltas.away_win)})
                  </span>
                </div>
              </div>
            ))}
          </div>
        </motion.div>
      )}
    </div>
  );
}
