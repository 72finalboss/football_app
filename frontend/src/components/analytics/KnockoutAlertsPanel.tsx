"use client";

import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Bell, BellRing, Plus, Trash2 } from "lucide-react";
import {
  AnimatedNumber,
  EASE_EDITORIAL,
  SPRING_SNAPPY,
} from "@/components/motion/MotionPrimitives";
import { deleteAlertRule, isLocalMatchId, postAlertRule, updateKnockoutConfig } from "@/lib/apiClient";
import { formatMinuteDisplay, formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  AlertMetric,
  AlertRuleResponse,
  KnockoutQualificationResult,
  MatchSummary,
} from "@/types/match";

interface KnockoutAlertsPanelProps {
  match: MatchSummary;
  knockout: KnockoutQualificationResult;
  alerts: AlertRuleResponse[];
  onRefresh: () => Promise<void>;
}

const METRIC_LABELS: Record<AlertMetric, { vi: string; en: string }> = {
  home_win_prob: { vi: "Xác suất Chủ thắng", en: "Home Win Prob" },
  draw_prob: { vi: "Xác suất Hòa", en: "Draw Prob" },
  away_win_prob: { vi: "Xác suất Khách thắng", en: "Away Win Prob" },
  goal_next_10m: { vi: "Nguy cơ có bàn 10' tới", en: "Goal Threat Next 10'" },
  home_concede_10m: { vi: "Chủ thủng lưới 10' tới", en: "Home Concede Risk 10'" },
  away_concede_10m: { vi: "Khách thủng lưới 10' tới", en: "Away Concede Risk 10'" },
  extra_time_prob: { vi: "Khả năng đá Hiệp phụ", en: "Extra Time Probability" },
};

export function KnockoutAlertsPanel({
  match,
  knockout,
  alerts,
  onRefresh,
}: KnockoutAlertsPanelProps) {
  const lang = useMatchStore((s) => s.lang);
  const setFullState = useMatchStore((s) => s.setFullState);
  // the knockout set-up is changed only on a match played on this device (a server match is read-only)
  const editable = isLocalMatchId(match.match_id);

  const [koEnabled, setKoEnabled] = useState(match.knockout.enabled);
  const [isTwoLeg, setIsTwoLeg] = useState(match.knockout.is_two_leg);
  const [leg1H, setLeg1H] = useState(match.knockout.first_leg_home_goals);
  const [leg1A, setLeg1A] = useState(match.knockout.first_leg_away_goals);

  // the match's own set-up changed (Reset): the form shows it again
  const { enabled, is_two_leg, first_leg_home_goals, first_leg_away_goals } = match.knockout;
  useEffect(() => {
    setKoEnabled(enabled);
    setIsTwoLeg(is_two_leg);
    setLeg1H(first_leg_home_goals);
    setLeg1A(first_leg_away_goals);
  }, [enabled, is_two_leg, first_leg_home_goals, first_leg_away_goals]);

  const [metric, setMetric] = useState<AlertMetric>("home_win_prob");
  const [operator, setOperator] = useState<"lt" | "gt">("gt");
  const [thresholdPct, setThresholdPct] = useState("65");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const handleSaveKnockout = async () => {
    setBusy(true);
    try {
      const updated = updateKnockoutConfig(match.match_id, {
        enabled: koEnabled,
        is_two_leg: isTwoLeg,
        first_leg_home_goals: Math.max(0, leg1H),
        first_leg_away_goals: Math.max(0, leg1A),
        home_penalty_skill: match.knockout.home_penalty_skill,
      });
      if (updated) setFullState(updated);
      await onRefresh();
    } finally {
      setBusy(false);
    }
  };

  const handleCreateAlert = async (e: React.FormEvent) => {
    e.preventDefault();
    const num = Math.max(1, Math.min(99, Number(thresholdPct) || 50)) / 100;
    setBusy(true);
    try {
      // kept and checked on this device: nobody else's rules fire for this viewer, nor this viewer's for anyone
      postAlertRule({
        match_id: match.match_id,
        metric,
        operator,
        threshold: num,
        note,
      });
      setNote("");
      await onRefresh();
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteAlert = async (id: number) => {
    deleteAlertRule(id);
    await onRefresh();
  };

  const sd = knockout.shootout_detail;

  return (
    <div className="space-y-7">
      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              90&apos; · Extra Time 30&apos; · 5-Taker Poisson-Binomial &amp; Sudden-Death Markov
            </p>
            <h2 className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
              {lang === "vi"
                ? "Mô hình loại trực tiếp & Luân lưu 5 lượt"
                : "Knockout Qualification & 5-Taker Shootout"}
            </h2>
          </div>

          {editable && (
          <label className="inline-flex items-center gap-2 text-xs font-medium text-[#D1D5DB] cursor-pointer">
            <input
              type="checkbox"
              id="toggle-knockout-enabled"
              checked={koEnabled}
              onChange={(e) => setKoEnabled(e.target.checked)}
              className="accent-emerald-500 w-3.5 h-3.5"
            />
            <span>{lang === "vi" ? "Bật Knockout" : "Enable Knockout"}</span>
          </label>
          )}
        </div>

        {/* Knockout config bar */}
        {editable && (
        <div className="py-3 hairline-t hairline-b flex flex-wrap items-center gap-4 text-xs">
          <label className="inline-flex items-center gap-2 text-[#9CA3AF] cursor-pointer">
            <input
              type="checkbox"
              checked={isTwoLeg}
              disabled={!koEnabled}
              onChange={(e) => setIsTwoLeg(e.target.checked)}
              className="accent-emerald-500"
            />
            <span>{lang === "vi" ? "Thể thức 2 lượt (Aggregate)" : "2-Leg Tie (Aggregate)"}</span>
          </label>

          {koEnabled && isTwoLeg && (
            <div className="flex items-center gap-3">
              <label className="inline-flex items-center gap-1.5">
                <span className="text-emerald-400 text-[11px]">{match.home_short} L1</span>
                <input
                  type="number"
                  min={0}
                  max={10}
                  value={leg1H}
                  onChange={(e) => setLeg1H(Math.max(0, Number(e.target.value) || 0))}
                  className="w-14 rounded-lg px-2 py-1 bg-[#090A0C] border border-white/[0.1] font-mono text-[#F5F6F8] text-center"
                />
              </label>
              <label className="inline-flex items-center gap-1.5">
                <span className="text-amber-400 text-[11px]">{match.away_short} L1</span>
                <input
                  type="number"
                  min={0}
                  max={10}
                  value={leg1A}
                  onChange={(e) => setLeg1A(Math.max(0, Number(e.target.value) || 0))}
                  className="w-14 rounded-lg px-2 py-1 bg-[#090A0C] border border-white/[0.1] font-mono text-[#F5F6F8] text-center"
                />
              </label>
            </div>
          )}

          <button
            type="button"
            id="save-knockout-config-btn"
            disabled={busy}
            onClick={() => void handleSaveKnockout()}
            className="px-4 py-1.5 rounded-full btn-editorial-primary ml-auto disabled:opacity-40"
          >
            {lang === "vi" ? "Áp dụng" : "Apply"}
          </button>
        </div>
        )}

        {knockout.enabled && (
          <div className="space-y-6">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 font-mono tabular-nums">
              <div>
                <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
                  {match.home_team} {lang === "vi" ? "đi tiếp" : "to Qualify"}
                </div>
                <div className="text-2xl font-light text-emerald-400 mt-1">
                  <AnimatedNumber value={knockout.home_qualify_prob * 100} decimals={1} suffix="%" />
                </div>
              </div>
              <div>
                <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
                  {match.away_team} {lang === "vi" ? "đi tiếp" : "to Qualify"}
                </div>
                <div className="text-2xl font-light text-amber-400 mt-1">
                  <AnimatedNumber value={knockout.away_qualify_prob * 100} decimals={1} suffix="%" />
                </div>
              </div>
              <div>
                <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
                  {lang === "vi" ? "Hiệp phụ (30')" : "Extra Time (30')"}
                </div>
                <div className="text-2xl font-light text-[#F5F6F8] mt-1">
                  <AnimatedNumber value={knockout.extra_time_prob * 100} decimals={1} suffix="%" />
                </div>
              </div>
              <div>
                <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
                  {lang === "vi" ? "Luân lưu (Pens)" : "Penalty Shootout"}
                </div>
                <div className="text-2xl font-light text-[#D1D5DB] mt-1">
                  <AnimatedNumber value={knockout.penalties_prob * 100} decimals={1} suffix="%" />
                </div>
              </div>
            </div>

            {/* Qualification by stage: 90', extra time, penalties */}
            <div className="py-3.5 hairline-t hairline-b grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs font-mono tabular-nums">
              <div>
                <span className="text-[#646B78] font-sans text-[11px] block">
                  {lang === "vi" ? "Định đoạt trong 90'" : "Settled in 90'"}
                </span>
                <span className="text-[#F5F6F8] mt-0.5 block">
                  {match.home_short} {formatPct(knockout.home_qualify_90)} · {match.away_short}{" "}
                  {formatPct(knockout.away_qualify_90)}
                </span>
              </div>
              <div>
                <span className="text-[#646B78] font-sans text-[11px] block">
                  {lang === "vi" ? "Thắng trong Hiệp phụ" : "Won in Extra Time"}
                </span>
                <span className="text-amber-400 mt-0.5 block">
                  {match.home_short} {formatPct(knockout.home_qualify_et)} · {match.away_short}{" "}
                  {formatPct(knockout.away_qualify_et)}
                </span>
              </div>
              <div>
                <span className="text-[#646B78] font-sans text-[11px] block">
                  {lang === "vi" ? "Thắng Luân lưu" : "Won on Penalties"}
                </span>
                <span className="text-emerald-400 mt-0.5 block">
                  {match.home_short} {formatPct(knockout.home_qualify_pens)} · {match.away_short}{" "}
                  {formatPct(knockout.away_qualify_pens)}
                </span>
              </div>
            </div>

            {/* Penalty shootout lineups */}
            {sd && sd.home_takers.length > 0 && (
              <div id="five-taker-shootout-card" className="space-y-4 text-xs">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-[#9CA3AF]">
                    {lang === "vi"
                      ? "Đội hình 5 người sút luân lưu & xác suất Markov"
                      : "Active 5-Taker Penalty Lineup & Sudden-Death Forecast"}
                  </span>
                  <span className="font-mono text-[11px] text-[#9CA3AF]">
                    {match.home_short}{" "}
                    <strong className="text-emerald-400 font-medium">
                      {formatPct(sd.home_shootout_win_prob)}
                    </strong>{" "}
                    vs {match.away_short}{" "}
                    <strong className="text-amber-400 font-medium">
                      {formatPct(sd.away_shootout_win_prob)}
                    </strong>{" "}
                    · SD {formatPct(sd.sudden_death_prob, 0)}
                  </span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
                  {[
                    {
                      team: match.home_team,
                      gk: sd.home_gk_name,
                      savePct: sd.home_gk_save_pct,
                      takers: sd.home_takers,
                      tone: "text-emerald-400",
                      bar: "bg-emerald-400",
                    },
                    {
                      team: match.away_team,
                      gk: sd.away_gk_name,
                      savePct: sd.away_gk_save_pct,
                      takers: sd.away_takers,
                      tone: "text-amber-400",
                      bar: "bg-amber-400",
                    },
                  ].map((col) => (
                    <div key={col.team} className="space-y-2.5">
                      <div className="flex items-center justify-between text-[11px] pb-2 hairline-b">
                        <span className={`font-semibold ${col.tone}`}>{col.team}</span>
                        <span className="font-mono text-[#646B78]">
                          GK {col.gk} ({(col.savePct * 100).toFixed(0)}% save)
                        </span>
                      </div>
                      <div className="space-y-2">
                        {col.takers.map((tk) => (
                          <div key={`${col.team}-${tk.order}`} className="space-y-1">
                            <div className="flex items-center justify-between text-[11px] font-mono tabular-nums">
                              <span className="text-[#E5E7EB] font-sans truncate">
                                <span className="font-mono text-[#646B78] mr-2">0{tk.order}</span>
                                {tk.player}
                              </span>
                              <span className={col.tone}>
                                {(tk.effective_conversion * 100).toFixed(1)}%
                              </span>
                            </div>
                            <div className="w-full h-[2px] rounded-full bg-white/[0.06] overflow-hidden">
                              <motion.div
                                className={`h-full ${col.bar}`}
                                initial={{ width: 0 }}
                                animate={{ width: `${Math.min(100, tk.effective_conversion * 100)}%` }}
                                transition={SPRING_SNAPPY}
                              />
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-5">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
            Sideline &amp; Broadcast Triggers
          </p>
          <h2 className="text-base font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
            {lang === "vi" ? "Cảnh báo chiến thuật trực tiếp" : "Live Tactical Threshold Alerts"}
          </h2>
        </div>

        <form onSubmit={(e) => void handleCreateAlert(e)} className="grid grid-cols-1 sm:grid-cols-12 gap-2 text-xs">
          <select
            id="alert-metric-select"
            value={metric}
            onChange={(e) => setMetric(e.target.value as AlertMetric)}
            className="sm:col-span-4 rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8]"
          >
            {(Object.keys(METRIC_LABELS) as AlertMetric[]).map((k) => (
              <option key={k} value={k}>
                {lang === "vi" ? METRIC_LABELS[k].vi : METRIC_LABELS[k].en}
              </option>
            ))}
          </select>

          <select
            id="alert-operator-select"
            value={operator}
            onChange={(e) => setOperator(e.target.value as "lt" | "gt")}
            className="sm:col-span-2 rounded-xl px-2.5 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] font-mono"
          >
            <option value="gt">&ge; (%)</option>
            <option value="lt">&le; (%)</option>
          </select>

          <input
            type="number"
            id="alert-threshold-input"
            required
            min={1}
            max={99}
            value={thresholdPct}
            onChange={(e) => setThresholdPct(e.target.value)}
            className="sm:col-span-2 rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] font-mono"
          />

          <input
            type="text"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder={lang === "vi" ? "Ghi chú..." : "Note..."}
            className="sm:col-span-2 rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78]"
          />

          <button
            type="submit"
            id="create-alert-rule-btn"
            disabled={busy}
            className="sm:col-span-2 rounded-full px-3 py-2 btn-editorial-primary inline-flex items-center justify-center gap-1"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{lang === "vi" ? "Tạo" : "Add"}</span>
          </button>
        </form>

        <div className="divide-y divide-white/[0.06] text-xs">
          <AnimatePresence initial={false}>
            {alerts.length === 0 ? (
              <div className="py-4 text-[#646B78]">
                {lang === "vi"
                  ? "Chưa có cảnh báo nào — đặt ngưỡng xác suất hoặc nguy cơ thủng lưới phía trên."
                  : "No active threshold alerts yet — add a rule above."}
              </div>
            ) : (
              alerts.map((al) => (
                <motion.div
                  key={al.id}
                  id={`alert-rule-${al.id}`}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
                  className="py-3 flex items-center justify-between gap-3"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    {al.triggered ? (
                      <BellRing className="w-4 h-4 text-amber-400 shrink-0" />
                    ) : (
                      <Bell className="w-4 h-4 text-[#646B78] shrink-0" />
                    )}
                    <div className="min-w-0">
                      <div className="font-medium text-[#F5F6F8]">
                        {lang === "vi" ? METRIC_LABELS[al.metric].vi : METRIC_LABELS[al.metric].en}{" "}
                        <span className="font-mono text-[#9CA3AF]">
                          {al.operator === "gt" ? "≥" : "≤"} {Math.round(al.threshold * 100)}%
                        </span>
                        {al.note ? <span className="text-[#646B78] font-normal"> · {al.note}</span> : null}
                      </div>
                      <div className="text-[11px] font-mono text-[#646B78] mt-0.5">
                        {lang === "vi" ? "Hiện tại" : "Current"}{" "}
                        <strong className="text-[#D1D5DB] font-medium">
                          {al.current_value != null ? formatPct(al.current_value) : "—"}
                        </strong>
                        {al.triggered && al.triggered_minute != null && (
                          <span className="ml-2 text-amber-400">
                            · TRIGGERED @ {formatMinuteDisplay(al.triggered_minute, match.total_minutes)}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleDeleteAlert(al.id)}
                    className="p-1.5 rounded-full text-[#646B78] hover:text-rose-400 hover:bg-white/[0.05] transition"
                    aria-label="Delete alert"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </motion.div>
              ))
            )}
          </AnimatePresence>
        </div>
      </section>
    </div>
  );
}
