"use client";

import React, { useState } from "react";
import { Bell, BellRing, Plus, Shield, Trash2, Trophy } from "lucide-react";
import { deleteAlertRule, postAlertRule, postKnockoutConfig } from "@/lib/apiClient";
import { formatPct } from "@/lib/probabilityFormatters";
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
  goal_next_10m: { vi: "Nguy cơ có bàn trong 10' tới", en: "Goal Threat Next 10'" },
  home_concede_10m: { vi: "Nguy cơ Chủ thủng lưới 10' tới", en: "Home Conceding Risk 10'" },
  away_concede_10m: { vi: "Nguy cơ Khách thủng lưới 10' tới", en: "Away Conceding Risk 10'" },
  extra_time_prob: { vi: "Khả năng phải đá Hiệp phụ", en: "Extra Time Probability" },
};

export function KnockoutAlertsPanel({
  match,
  knockout,
  alerts,
  onRefresh,
}: KnockoutAlertsPanelProps) {
  const lang = useMatchStore((s) => s.lang);
  const setFullState = useMatchStore((s) => s.setFullState);

  const [koEnabled, setKoEnabled] = useState(match.knockout.enabled);
  const [isTwoLeg, setIsTwoLeg] = useState(match.knockout.is_two_leg);
  const [leg1H, setLeg1H] = useState(match.knockout.first_leg_home_goals);
  const [leg1A, setLeg1A] = useState(match.knockout.first_leg_away_goals);

  const [metric, setMetric] = useState<AlertMetric>("home_win_prob");
  const [operator, setOperator] = useState<"lt" | "gt">("gt");
  const [thresholdPct, setThresholdPct] = useState("65");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const handleSaveKnockout = async () => {
    setBusy(true);
    try {
      const updated = await postKnockoutConfig(match.match_id, {
        enabled: koEnabled,
        is_two_leg: isTwoLeg,
        first_leg_home_goals: Math.max(0, leg1H),
        first_leg_away_goals: Math.max(0, leg1A),
        home_penalty_skill: match.knockout.home_penalty_skill || 0.515,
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
      await postAlertRule({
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
    await deleteAlertRule(id);
    await onRefresh();
  };

  const sd = knockout.shootout_detail;

  return (
    <div className="space-y-4">
      {/* 1. Knockout / 2-Leg Aggregate + Extra Time + 5-Taker Markov Penalties Engine */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
              <Trophy className="w-4 h-4 text-amber-400" />
              <span>
                {lang === "vi"
                  ? "Mô Hình Loại Trực Tiếp & Luân Lưu 5 Lượt Markov (90' · ET 30' · 5-Taker Pens)"
                  : "Knockout Qualification & 5-Taker Markov Shootout Engine"}
              </span>
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {lang === "vi"
                ? "Tính xác suất đi tiếp qua 90', Hiệp phụ 30' và quy hoạch động Poisson-Binomial 5 cầu thủ sút luân lưu + % cản phá GK."
                : "Computes exact advancement across 90', Extra Time 30', and 5-Taker Poisson-Binomial + GK Save% + Sudden-Death Markov Shootout."}
            </p>
          </div>
          <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              id="toggle-knockout-enabled"
              checked={koEnabled}
              onChange={(e) => setKoEnabled(e.target.checked)}
              className="accent-emerald-500 w-4 h-4"
            />
            <span>{lang === "vi" ? "Bật Knockout" : "Enable Knockout"}</span>
          </label>
        </div>

        <div className="rounded-xl p-3 surface-subtle flex flex-wrap items-end gap-3 text-xs">
          <label className="inline-flex items-center gap-1.5 text-slate-300 cursor-pointer py-1.5">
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
            <>
              <label className="space-y-1">
                <span className="text-emerald-300 block">
                  {lang === "vi" ? `Lượt đi ${match.home_short}` : `1st Leg ${match.home_short}`}
                </span>
                <input
                  type="number"
                  min={0}
                  max={10}
                  value={leg1H}
                  onChange={(e) => setLeg1H(Math.max(0, Number(e.target.value) || 0))}
                  className="w-16 rounded-lg px-2 py-1 bg-slate-950 border border-slate-800 font-mono text-white"
                />
              </label>
              <label className="space-y-1">
                <span className="text-orange-300 block">
                  {lang === "vi" ? `Lượt đi ${match.away_short}` : `1st Leg ${match.away_short}`}
                </span>
                <input
                  type="number"
                  min={0}
                  max={10}
                  value={leg1A}
                  onChange={(e) => setLeg1A(Math.max(0, Number(e.target.value) || 0))}
                  className="w-16 rounded-lg px-2 py-1 bg-slate-950 border border-slate-800 font-mono text-white"
                />
              </label>
            </>
          )}

          <button
            type="button"
            id="save-knockout-config-btn"
            disabled={busy}
            onClick={() => void handleSaveKnockout()}
            className="px-3.5 py-1.5 rounded-lg bg-emerald-500 text-slate-950 font-bold hover:bg-emerald-400 transition ml-auto"
          >
            {lang === "vi" ? "Áp dụng Knockout" : "Apply Knockout"}
          </button>
        </div>

        {knockout.enabled && (
          <div className="space-y-3.5">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-center font-mono tabular-nums">
              <div className="rounded-xl p-3 bg-emerald-500/10 border border-emerald-500/30">
                <div className="text-[11px] font-sans text-slate-300">
                  {match.home_team} {lang === "vi" ? "đi tiếp" : "to Qualify"}
                </div>
                <div className="text-xl font-extrabold text-emerald-400 mt-0.5">
                  {formatPct(knockout.home_qualify_prob)}
                </div>
              </div>
              <div className="rounded-xl p-3 bg-orange-500/10 border border-orange-500/30">
                <div className="text-[11px] font-sans text-slate-300">
                  {match.away_team} {lang === "vi" ? "đi tiếp" : "to Qualify"}
                </div>
                <div className="text-xl font-extrabold text-orange-400 mt-0.5">
                  {formatPct(knockout.away_qualify_prob)}
                </div>
              </div>
              <div className="rounded-xl p-3 surface-subtle">
                <div className="text-[11px] font-sans text-slate-400">
                  {lang === "vi" ? "Vào Hiệp Phụ (ET 30')" : "Extra Time (30')"}
                </div>
                <div className="text-xl font-extrabold text-amber-300 mt-0.5">
                  {formatPct(knockout.extra_time_prob)}
                </div>
              </div>
              <div className="rounded-xl p-3 surface-subtle">
                <div className="text-[11px] font-sans text-slate-400">
                  {lang === "vi" ? "Đá Luân Lưu (Pens)" : "Penalty Shootout"}
                </div>
                <div className="text-xl font-extrabold text-sky-300 mt-0.5">
                  {formatPct(knockout.penalties_prob)}
                </div>
              </div>
            </div>

            <div className="rounded-xl p-3 surface-subtle grid grid-cols-3 gap-2 text-xs font-mono tabular-nums">
              <div>
                <div className="text-slate-400 font-sans text-[11px]">
                  {lang === "vi" ? "Định đoạt trong 90'" : "Settled in 90'"}
                </div>
                <div className="text-white mt-0.5">
                  {match.home_short} {formatPct(knockout.home_qualify_90)} · {match.away_short}{" "}
                  {formatPct(knockout.away_qualify_90)}
                </div>
              </div>
              <div>
                <div className="text-slate-400 font-sans text-[11px]">
                  {lang === "vi" ? "Thắng trong Hiệp phụ" : "Won in Extra Time"}
                </div>
                <div className="text-amber-300 mt-0.5">
                  {match.home_short} {formatPct(knockout.home_qualify_et)} · {match.away_short}{" "}
                  {formatPct(knockout.away_qualify_et)}
                </div>
              </div>
              <div>
                <div className="text-slate-400 font-sans text-[11px]">
                  {lang === "vi" ? "Thắng Luân lưu" : "Won on Penalties"}
                </div>
                <div className="text-sky-300 mt-0.5">
                  {match.home_short} {formatPct(knockout.home_qualify_pens)} · {match.away_short}{" "}
                  {formatPct(knockout.away_qualify_pens)}
                </div>
              </div>
            </div>

            {/* 5-Taker Markov Penalty Shootout Lineup & Goalkeeper Save% Table */}
            {sd && sd.home_takers.length > 0 && (
              <div
                id="five-taker-shootout-card"
                className="rounded-xl p-3.5 bg-slate-950/75 border border-slate-800 space-y-3 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-bold text-sky-300 flex items-center gap-1.5">
                    <Shield className="w-3.5 h-3.5" />
                    <span>
                      {lang === "vi"
                        ? "Danh Sách 5 Cầu Thủ Sút Luân Lưu Trên Sân & Xác Suất Markov"
                        : "Active 5-Taker Penalty Lineup & Sudden-Death Markov Forecast"}
                    </span>
                  </div>
                  <span className="font-mono text-[11px] text-slate-300">
                    Shootout Win:{" "}
                    <strong className="text-emerald-400">
                      {match.home_short} {formatPct(sd.home_shootout_win_prob)}
                    </strong>{" "}
                    vs{" "}
                    <strong className="text-orange-400">
                      {match.away_short} {formatPct(sd.away_shootout_win_prob)}
                    </strong>{" "}
                    · SD {formatPct(sd.sudden_death_prob, 0)}
                  </span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {/* Home 5 Takers */}
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-[11px] text-slate-400 pb-1 border-b border-slate-800">
                      <span className="font-bold text-emerald-300">{match.home_team}</span>
                      <span className="font-mono">
                        GK {sd.home_gk_name} (Save {(sd.home_gk_save_pct * 100).toFixed(0)}%)
                      </span>
                    </div>
                    {sd.home_takers.map((tk) => (
                      <div
                        key={`h-${tk.order}`}
                        className="flex items-center justify-between font-mono text-[11px]"
                      >
                        <span className="text-slate-200 font-sans">
                          <span className="font-mono text-slate-500 mr-1.5">#{tk.order}</span>
                          {tk.player}
                        </span>
                        <span className="text-emerald-300 font-semibold">
                          {(tk.effective_conversion * 100).toFixed(1)}%
                        </span>
                      </div>
                    ))}
                  </div>

                  {/* Away 5 Takers */}
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-[11px] text-slate-400 pb-1 border-b border-slate-800">
                      <span className="font-bold text-orange-300">{match.away_team}</span>
                      <span className="font-mono">
                        GK {sd.away_gk_name} (Save {(sd.away_gk_save_pct * 100).toFixed(0)}%)
                      </span>
                    </div>
                    {sd.away_takers.map((tk) => (
                      <div
                        key={`a-${tk.order}`}
                        className="flex items-center justify-between font-mono text-[11px]"
                      >
                        <span className="text-slate-200 font-sans">
                          <span className="font-mono text-slate-500 mr-1.5">#{tk.order}</span>
                          {tk.player}
                        </span>
                        <span className="text-orange-300 font-semibold">
                          {(tk.effective_conversion * 100).toFixed(1)}%
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* 2. Coach & Caster Live Tactical Threshold Alerts */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
        <div>
          <h2 className="text-base font-bold text-white flex items-center gap-2">
            <Bell className="w-4 h-4 text-emerald-400" />
            <span>
              {lang === "vi"
                ? "Cảnh Báo Chiến Thuật & Phát Sóng Trực Tiếp (Coach / Caster Alerts)"
                : "Live Coach & Broadcast Tactical Alerts"}
            </span>
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            {lang === "vi"
              ? "Tự động kích hoạt cảnh báo khi xác suất thắng, nguy cơ thủng lưới 10' tới hoặc khả năng đá Hiệp phụ vượt ngưỡng."
              : "Trigger live sideline or broadcast cues the instant win probability, 10' conceding risk, or Extra Time probability crosses your threshold."}
          </p>
        </div>

        <form onSubmit={(e) => void handleCreateAlert(e)} className="grid grid-cols-1 sm:grid-cols-12 gap-2 text-xs">
          <select
            id="alert-metric-select"
            value={metric}
            onChange={(e) => setMetric(e.target.value as AlertMetric)}
            className="sm:col-span-4 rounded-xl px-3 py-2 bg-slate-950 border border-slate-800 text-white"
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
            className="sm:col-span-2 rounded-xl px-2.5 py-2 bg-slate-950 border border-slate-800 text-white font-mono"
          >
            <option value="gt">&ge; (%)</option>
            <option value="lt">&le; (%)</option>
          </select>

          <input
            type="number"
            id="alert-threshold-input"
            min={1}
            max={99}
            value={thresholdPct}
            onChange={(e) => setThresholdPct(e.target.value)}
            className="sm:col-span-2 rounded-xl px-3 py-2 bg-slate-950 border border-slate-800 text-white font-mono"
          />

          <input
            type="text"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder={lang === "vi" ? "Ghi chú..." : "Note..."}
            className="sm:col-span-2 rounded-xl px-3 py-2 bg-slate-950 border border-slate-800 text-white"
          />

          <button
            type="submit"
            id="create-alert-rule-btn"
            disabled={busy}
            className="sm:col-span-2 rounded-xl px-3 py-2 bg-emerald-500 text-slate-950 font-bold inline-flex items-center justify-center gap-1 hover:bg-emerald-400 transition"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{lang === "vi" ? "Tạo" : "Add"}</span>
          </button>
        </form>

        <div className="space-y-2 text-xs">
          {alerts.length === 0 ? (
            <div className="rounded-xl p-3 surface-subtle text-slate-400">
              {lang === "vi"
                ? "Chưa có cảnh báo nào cho trận này — hãy thử đặt ngưỡng (VD: Chủ thắng ≥ 60%)."
                : "No alert rules active for this match yet — add a threshold rule above."}
            </div>
          ) : (
            alerts.map((al) => (
              <div
                key={al.id}
                className={`rounded-xl px-3.5 py-2.5 border flex items-center justify-between gap-2 ${
                  al.triggered
                    ? "bg-amber-500/15 border-amber-500/45 text-amber-100"
                    : "surface-subtle text-slate-300"
                }`}
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  {al.triggered ? (
                    <BellRing className="w-4 h-4 text-amber-400 shrink-0" />
                  ) : (
                    <Bell className="w-4 h-4 text-slate-500 shrink-0" />
                  )}
                  <div className="min-w-0">
                    <div className="font-semibold">
                      {lang === "vi" ? METRIC_LABELS[al.metric].vi : METRIC_LABELS[al.metric].en}{" "}
                      <span className="font-mono">
                        {al.operator === "gt" ? "≥" : "≤"} {Math.round(al.threshold * 100)}%
                      </span>
                      {al.note ? <span className="text-slate-400 font-normal"> · {al.note}</span> : null}
                    </div>
                    <div className="text-[11px] font-mono text-slate-400">
                      {lang === "vi" ? "Hiện tại" : "Current"}:{" "}
                      <strong className="text-white">
                        {al.current_value !== null && al.current_value !== undefined
                          ? formatPct(al.current_value)
                          : "—"}
                      </strong>
                      {al.triggered && al.triggered_minute !== null && (
                        <span className="ml-2 text-amber-300 font-sans font-semibold">
                          • TRIGGERED @ {Math.round(al.triggered_minute ?? 0)}&apos;
                        </span>
                      )}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void handleDeleteAlert(al.id)}
                  className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-red-400"
                  aria-label="Delete alert"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))
          )}
        </div>
      </section>
    </div>
  );
}
