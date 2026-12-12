"use client";

import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRightLeft, FileSpreadsheet } from "lucide-react";
import {
  AnimatedNumber,
  EASE_EDITORIAL,
  SPRING_SNAPPY,
} from "@/components/motion/MotionPrimitives";
import { postMatchRoster, postSimulateSwap } from "@/lib/apiClient";
import { formatPct, formatSignedDelta } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  CoachDecisionLabResponse,
  MatchAnalyticsResponse,
  MatchSummary,
  PlayerSwapRecommendation,
  TeamSide,
} from "@/types/match";

interface CoachTacticalLabPanelProps {
  match: MatchSummary;
  coachLab: CoachDecisionLabResponse;
  analytics: MatchAnalyticsResponse;
  focusSide: TeamSide;
  onChangeFocusSide: (side: TeamSide) => void;
  onRefresh?: () => Promise<void>;
}

export function CoachTacticalLabPanel({
  match,
  coachLab,
  analytics,
  focusSide,
  onChangeFocusSide,
  onRefresh,
}: CoachTacticalLabPanelProps) {
  const lang = useMatchStore((s) => s.lang);
  const showProMetrics = useMatchStore((s) => s.showProMetrics);
  const setCoachLab = useMatchStore((s) => s.setCoachLab);
  const chartRef = useRef<HTMLDivElement | null>(null);
  const chartInst = useRef<echarts.ECharts | null>(null);

  const onPitch = coachLab.on_pitch_roster ?? [];
  const bench = coachLab.bench_roster ?? [];
  const outfieldOnPitch = onPitch.filter((p) => p.position !== "GK");
  const outfieldBench = bench.filter((p) => p.position !== "GK");

  const [selectedOutId, setSelectedOutId] = useState<string>("");
  const [selectedInId, setSelectedInId] = useState<string>("");
  const [customSwapResult, setCustomSwapResult] =
    useState<PlayerSwapRecommendation | null>(null);
  const [swapBusy, setSwapBusy] = useState(false);

  const [rosterDrawerOpen, setRosterDrawerOpen] = useState(false);
  const [rosterCsvText, setRosterCsvText] = useState("");

  useEffect(() => {
    setSelectedOutId(outfieldOnPitch[0]?.player_id ?? "");
    setSelectedInId(outfieldBench[0]?.player_id ?? "");
    setCustomSwapResult(null);
  }, [focusSide, match.match_id, outfieldOnPitch.length, outfieldBench.length]);

  useEffect(() => {
    if (!chartRef.current || coachLab.pivot_curve.length === 0) return;
    if (!chartInst.current) {
      chartInst.current = echarts.init(chartRef.current);
    }
    const xs = coachLab.pivot_curve.map((p) => `${p.minute}'`);
    const isKo =
      coachLab.baseline_qualify_prob !== null &&
      coachLab.baseline_qualify_prob !== undefined;
    chartInst.current.setOption({
      backgroundColor: "transparent",
      animationDuration: 340,
      tooltip: {
        trigger: "axis",
        backgroundColor: "rgba(13, 15, 19, 0.96)",
        borderColor: "rgba(255, 255, 255, 0.12)",
        textStyle: { color: "#F5F6F8", fontSize: 11 },
        valueFormatter: (v: number) => `${(Number(v) * 100).toFixed(1)}%`,
      },
      legend: {
        top: 0,
        left: 0,
        icon: "circle",
        itemWidth: 7,
        itemHeight: 7,
        textStyle: { color: "#9CA3AF", fontSize: 11 },
      },
      grid: { top: 32, left: 40, right: 14, bottom: 24 },
      xAxis: {
        type: "category",
        data: xs,
        axisLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } },
        axisLabel: { color: "#646B78", fontSize: 10 },
      },
      yAxis: {
        type: "value",
        min: (v: { min: number }) => Math.max(0, Math.floor(v.min * 100 - 4) / 100),
        max: (v: { max: number }) => Math.min(1, Math.ceil(v.max * 100 + 4) / 100),
        axisLabel: {
          color: "#646B78",
          fontSize: 10,
          formatter: (val: number) => `${Math.round(val * 100)}%`,
        },
        splitLine: { lineStyle: { color: "rgba(255,255,255,0.05)" } },
      },
      series: [
        {
          name: lang === "vi" ? "Khối Thấp (5-4-1)" : "Low Block (5-4-1)",
          type: "line",
          smooth: true,
          symbol: "circle",
          symbolSize: 5,
          lineStyle: { width: 2, color: "#E5E7EB" },
          itemStyle: { color: "#E5E7EB" },
          data: coachLab.pivot_curve.map((p) => p.low_block_win),
        },
        {
          name: lang === "vi" ? "Cân Bằng (4-3-3)" : "Balanced (4-3-3)",
          type: "line",
          smooth: true,
          symbol: "none",
          lineStyle: { width: 1.5, type: "dashed", color: "rgba(255,255,255,0.35)" },
          itemStyle: { color: "#9CA3AF" },
          data: coachLab.pivot_curve.map((p) => p.balanced_win),
        },
        {
          name:
            lang === "vi"
              ? `Pressing Cao (${isKo ? "Đi tiếp" : "Thắng"})`
              : `High Press (${isKo ? "Qualify" : "Win"})`,
          type: "line",
          smooth: true,
          symbol: "circle",
          symbolSize: 5,
          lineStyle: { width: 2.2, color: "#10B981" },
          itemStyle: { color: "#10B981" },
          data: coachLab.pivot_curve.map((p) => p.high_press_win),
        },
      ],
    });
    const onResize = () => chartInst.current?.resize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [coachLab, lang]);

  useEffect(() => {
    return () => {
      chartInst.current?.dispose();
      chartInst.current = null;
    };
  }, []);

  const handleSimulatePair = async (applyToMatch: boolean) => {
    if (!selectedOutId || !selectedInId || swapBusy) return;
    setSwapBusy(true);
    try {
      const res = await postSimulateSwap(match.match_id, {
        side: focusSide,
        player_out_id: selectedOutId,
        player_in_id: selectedInId,
        apply_to_match: applyToMatch,
      });
      if (res) setCustomSwapResult(res);
      if (applyToMatch && onRefresh) await onRefresh();
    } finally {
      setSwapBusy(false);
    }
  };

  const handleApplyRecommendedSwap = async (sw: PlayerSwapRecommendation) => {
    if (swapBusy) return;
    setSwapBusy(true);
    try {
      await postSimulateSwap(match.match_id, {
        side: focusSide,
        player_out_id: sw.starter_out.player_id,
        player_in_id: sw.sub_in.player_id,
        apply_to_match: true,
      });
      if (onRefresh) await onRefresh();
    } finally {
      setSwapBusy(false);
    }
  };

  const handleSaveRosterCsv = async () => {
    if (!rosterCsvText.trim() || swapBusy) return;
    setSwapBusy(true);
    try {
      const updated = await postMatchRoster(match.match_id, {
        csv_text: rosterCsvText.trim(),
      });
      if (updated) {
        setCoachLab(updated);
        setRosterDrawerOpen(false);
      }
      if (onRefresh) await onRefresh();
    } finally {
      setSwapBusy(false);
    }
  };

  const gt = analytics.goal_threat;
  const isKo =
    coachLab.baseline_qualify_prob !== null &&
    coachLab.baseline_qualify_prob !== undefined;
  const realSwaps = coachLab.player_swaps ?? [];

  return (
    <div id="coach-tactical-lab-panel" className="space-y-7">
      {/* 1. Touchline Posture Optimizer */}
      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              StatsBomb 21,000+ Tactical Minutes
            </p>
            <h2 className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
              {lang === "vi" ? "Phòng quyết định chiến thuật HLV" : "Coach's Sideline Decision Lab"}
            </h2>
          </div>

          {/* Sliding Home / Away Bench Switcher */}
          <div className="inline-flex rounded-full p-0.5 bg-white/[0.03] border border-white/[0.08] text-xs">
            {(["home", "away"] as const).map((side) => {
              const active = focusSide === side;
              const short = side === "home" ? match.home_short : match.away_short;
              return (
                <button
                  key={side}
                  type="button"
                  id={`coach-side-${side}-btn`}
                  onClick={() => onChangeFocusSide(side)}
                  className={`relative z-10 px-3.5 py-1.5 rounded-full font-medium transition-colors ${
                    active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="coach-side-pill"
                      transition={SPRING_SNAPPY}
                      className="absolute inset-0 -z-10 rounded-full bg-[#F5F6F8]"
                    />
                  )}
                  {lang === "vi" ? `HLV ${short}` : `${short} Coach`}
                </button>
              );
            })}
          </div>
        </div>

        {/* Quiet Editorial Optimal Call Strip */}
        <div
          id="coach-recommended-banner"
          className="py-3.5 px-4 rounded-xl bg-white/[0.035] border-l-2 border-emerald-400 flex flex-wrap items-center justify-between gap-3"
        >
          <div className="text-xs sm:text-sm text-[#F5F6F8] font-medium leading-relaxed">
            {lang === "vi" ? coachLab.headline_call_vi : coachLab.headline_call_en}
          </div>
          {coachLab.optimal_lockdown_minute != null && (
            <span className="font-mono text-[11px] text-emerald-400 shrink-0">
              {lang === "vi"
                ? `Mốc khóa trận: ${coachLab.optimal_lockdown_minute}'`
                : `Optimal Pivot: ${coachLab.optimal_lockdown_minute}'`}
            </span>
          )}
        </div>

        {/* 4 Calibrated Tactical Postures — Hairline Grid */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
          {coachLab.postures.map((p) => {
            const primaryProb = isKo && p.qualify_prob != null ? p.qualify_prob : p.win_prob;
            const primaryDelta = isKo && p.qualify_delta != null ? p.qualify_delta : p.win_delta;
            return (
              <motion.div
                key={p.posture}
                id={`coach-posture-${p.posture}`}
                whileHover={{ y: -1 }}
                transition={SPRING_SNAPPY}
                className={`rounded-xl p-4 border space-y-3 transition-colors ${
                  p.is_recommended
                    ? "bg-white/[0.045] border-white/[0.22]"
                    : "bg-white/[0.015] border-white/[0.06]"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-semibold text-[#F5F6F8]">
                        {lang === "vi" ? p.label_vi : p.label_en}
                      </span>
                      <span className="font-mono text-[10px] text-[#646B78]">
                        {p.formation_hint}
                      </span>
                    </div>
                    {p.is_recommended && (
                      <div className="font-mono text-[10px] uppercase tracking-wider text-emerald-400">
                        {lang === "vi" ? "Khuyến nghị tối ưu" : "Optimal Call"}
                      </div>
                    )}
                  </div>
                  <div className="text-right font-mono tabular-nums">
                    <div className="text-lg font-medium text-[#F5F6F8]">
                      <AnimatedNumber value={primaryProb * 100} decimals={1} suffix="%" />
                    </div>
                    <div
                      className={`text-[11px] ${
                        primaryDelta > 0.001
                          ? "text-emerald-400"
                          : primaryDelta < -0.001
                          ? "text-rose-400"
                          : "text-[#646B78]"
                      }`}
                    >
                      {isKo ? (lang === "vi" ? "Đi tiếp " : "Qual ") : ""}
                      {formatSignedDelta(primaryDelta)}
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-2 pt-2.5 hairline-t text-[11px] font-mono tabular-nums">
                  <div>
                    <span className="text-[#646B78] block font-sans text-[10px]">
                      {lang === "vi" ? "Thắng 90'" : "Win 90'"}
                    </span>
                    <span className="text-[#E5E7EB]">{formatPct(p.win_prob)}</span>
                  </div>
                  <div>
                    <span className="text-[#646B78] block font-sans text-[10px]">
                      {lang === "vi" ? "Sạch lưới" : "Clean Sheet"}
                    </span>
                    <span className="text-[#D1D5DB]">{formatPct(p.clean_sheet_prob)}</span>
                  </div>
                  <div className="text-right">
                    <span className="text-[#646B78] block font-sans text-[10px]">
                      {lang === "vi" ? "Thủng 10'" : "Concede 10'"}
                    </span>
                    <span className="text-amber-400">{formatPct(p.concede_10m_prob)}</span>
                  </div>
                </div>

                <p className="text-[11px] text-[#9CA3AF] leading-relaxed">
                  {lang === "vi" ? p.rationale_vi : p.rationale_en}
                </p>
              </motion.div>
            );
          })}
        </div>
      </section>

      {/* 2. Real Starter Out -> Bench Player In Swap Engine */}
      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              {onPitch.length} Active · {bench.length} Fresh Bench · Per-90 + Fatigue
            </p>
            <h3 className="text-base font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
              {lang === "vi"
                ? `Thay người cầu thủ thực tế — ${coachLab.focus_team}`
                : `Real Starter → Bench Swap Engine — ${coachLab.focus_team}`}
            </h3>
          </div>

          <button
            type="button"
            id="toggle-coach-roster-csv-btn"
            onClick={() => setRosterDrawerOpen((p) => !p)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full btn-editorial-ghost text-xs font-medium"
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            <span>{lang === "vi" ? "Sửa CSV Đội hình" : "Edit Squad CSV"}</span>
          </button>
        </div>

        <AnimatePresence initial={false}>
          {rosterDrawerOpen && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
              className="overflow-hidden"
            >
              <div className="py-3.5 hairline-t hairline-b space-y-2.5 text-xs">
                <div className="text-[#9CA3AF]">
                  {lang === "vi"
                    ? "Dán CSV đội hình (team,name,position,is_starter[,xg_per90,xa_per90,penalty_conversion]) — bỏ trống số liệu để dùng mức trung bình theo vị trí đã hiệu chỉnh:"
                    : "Paste squad CSV (team,name,position,is_starter[,xg_per90,xa_per90,penalty_conversion]) — leave numbers out to use the calibrated position averages:"}
                </div>
                <textarea
                  rows={4}
                  value={rosterCsvText}
                  onChange={(e) => setRosterCsvText(e.target.value)}
                  placeholder="home,Lamine Yamal,FW,true"
                  className="w-full rounded-xl p-2.5 bg-[#090A0C] border border-white/[0.09] text-[#E5E7EB] font-mono text-[11px] focus:outline-none focus:border-white/30"
                />
                <button
                  type="button"
                  disabled={swapBusy || !rosterCsvText.trim()}
                  onClick={() => void handleSaveRosterCsv()}
                  className="px-4 py-1.5 rounded-full btn-editorial-primary disabled:opacity-40"
                >
                  {lang === "vi" ? "Áp dụng đội hình" : "Apply Squad Roster"}
                </button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Interactive Custom Pair Picker */}
        {outfieldOnPitch.length > 0 && outfieldBench.length > 0 && (
          <div id="custom-player-swap-simulator" className="py-4 hairline-t hairline-b space-y-3 text-xs">
            <div className="text-[11px] font-mono uppercase tracking-wider text-[#9CA3AF] flex items-center gap-1.5">
              <ArrowRightLeft className="w-3.5 h-3.5 text-emerald-400" />
              <span>
                {lang === "vi" ? "Mô phỏng cặp thay người tùy chọn" : "Interactive Pair Simulator"}
              </span>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5 items-end">
              <label className="sm:col-span-4 space-y-1">
                <span className="text-[11px] text-rose-400">
                  {lang === "vi" ? "Rút ra (Trên sân)" : "Starter Out"}
                </span>
                <select
                  id="swap-starter-out-select"
                  value={selectedOutId}
                  onChange={(e) => setSelectedOutId(e.target.value)}
                  className="w-full rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] focus:outline-none focus:border-white/30"
                >
                  {outfieldOnPitch.map((p) => (
                    <option key={p.player_id} value={p.player_id}>
                      {p.name} ({p.position} · {Math.round(p.minutes_played)}&apos;)
                    </option>
                  ))}
                </select>
              </label>

              <label className="sm:col-span-4 space-y-1">
                <span className="text-[11px] text-emerald-400">
                  {lang === "vi" ? "Tung vào (Dự bị)" : "Bench Sub In"}
                </span>
                <select
                  id="swap-bench-in-select"
                  value={selectedInId}
                  onChange={(e) => setSelectedInId(e.target.value)}
                  className="w-full rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] focus:outline-none focus:border-white/30"
                >
                  {outfieldBench.map((p) => (
                    <option key={p.player_id} value={p.player_id}>
                      {p.name} ({p.position} · {p.xg_per90.toFixed(2)} xG/90)
                    </option>
                  ))}
                </select>
              </label>

              <div className="sm:col-span-4 flex gap-2">
                <button
                  type="button"
                  id="simulate-custom-swap-btn"
                  disabled={swapBusy}
                  onClick={() => void handleSimulatePair(false)}
                  className="flex-1 py-2 px-3 rounded-full btn-editorial-ghost font-medium text-[#E5E7EB]"
                >
                  {lang === "vi" ? "Tính Δ%" : "Simulate"}
                </button>
                <button
                  type="button"
                  id="commit-custom-swap-btn"
                  disabled={swapBusy}
                  onClick={() => void handleSimulatePair(true)}
                  className="flex-1 py-2 px-3 rounded-full btn-editorial-primary"
                >
                  {lang === "vi" ? "Thay luôn" : "Apply Sub"}
                </button>
              </div>
            </div>

            <AnimatePresence initial={false}>
              {customSwapResult && (
                <motion.div
                  id="custom-swap-preview-box"
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
                  className="pt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]"
                >
                  <span className="text-[#D1D5DB]">
                    {lang === "vi" ? customSwapResult.rationale_vi : customSwapResult.rationale_en}
                  </span>
                  <span className="font-mono font-medium text-emerald-400">
                    {isKo && customSwapResult.qualify_delta != null
                      ? `Qual ${formatSignedDelta(customSwapResult.qualify_delta)}`
                      : `Win ${formatSignedDelta(customSwapResult.win_delta)}`}{" "}
                    · ΔFT {customSwapResult.projected_goals_delta >= 0 ? "+" : ""}
                    {customSwapResult.projected_goals_delta.toFixed(2)}G
                  </span>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        )}

        {/* Top 5 Ranked Real Swaps — Hairline List */}
        <div className="divide-y divide-white/[0.06]">
          {realSwaps.length > 0
            ? realSwaps.map((sw, idx) => {
                const delta = isKo && sw.qualify_delta != null ? sw.qualify_delta : sw.win_delta;
                return (
                  <div
                    key={sw.swap_id}
                    className="py-3.5 flex flex-wrap items-center justify-between gap-3 text-xs"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[10px] text-[#646B78]">0{idx + 1}</span>
                        <span className="font-semibold text-emerald-400">{sw.sub_in.name}</span>
                        <span className="text-[#646B78] text-[11px]">
                          {lang === "vi" ? "thay" : "for"}
                        </span>
                        <span className="font-medium text-[#E5E7EB]">{sw.starter_out.name}</span>
                        <span className="font-mono text-[10px] text-[#646B78]">
                          {sw.starter_out.position}→{sw.sub_in.position} · ATT{" "}
                          {sw.attack_delta_pct >= 0 ? "+" : ""}
                          {sw.attack_delta_pct.toFixed(0)}% · OPP{" "}
                          {sw.defense_delta_pct >= 0 ? "+" : ""}
                          {sw.defense_delta_pct.toFixed(0)}%
                        </span>
                      </div>
                      <p className="text-[11px] text-[#9CA3AF] mt-1 leading-relaxed">
                        {lang === "vi" ? sw.rationale_vi : sw.rationale_en}
                      </p>
                    </div>

                    <div className="flex items-center gap-3 font-mono tabular-nums shrink-0">
                      <span
                        className={`text-xs font-medium ${
                          delta >= 0.002
                            ? "text-emerald-400"
                            : delta <= -0.002
                            ? "text-rose-400"
                            : "text-[#9CA3AF]"
                        }`}
                      >
                        {formatSignedDelta(delta)}
                      </span>
                      <button
                        type="button"
                        disabled={swapBusy}
                        onClick={() => void handleApplyRecommendedSwap(sw)}
                        className="px-3 py-1 rounded-full btn-editorial-ghost text-[11px] font-sans font-medium"
                      >
                        {lang === "vi" ? "Thay" : "Sub"}
                      </button>
                    </div>
                  </div>
                );
              })
            : coachLab.substitutions.length === 0
            ? (
                <p className="py-3 text-xs text-[#9CA3AF]">
                  {lang === "vi"
                    ? "Nguồn dữ liệu không có đội hình cho trận này — dán CSV đội hình ở trên để mô phỏng thay người."
                    : "The data source has no line-up for this match — paste a squad CSV above to simulate substitutions."}
                </p>
              )
            : coachLab.substitutions.map((sub, idx) => (
                <div
                  key={sub.sub_key}
                  className="py-3 flex items-center justify-between gap-2 text-xs"
                >
                  <div>
                    <span className="font-mono text-[10px] text-[#646B78] mr-2">0{idx + 1}</span>
                    <span className="font-medium text-[#F5F6F8]">
                      {lang === "vi" ? sub.label_vi : sub.label_en}
                    </span>
                  </div>
                  <span className="font-mono font-medium text-emerald-400">
                    {formatSignedDelta(sub.win_delta)}
                  </span>
                </div>
              ))}
        </div>
      </section>

      {/* 3. Optimal Time-to-Pivot Curve */}
      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-3">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
            5-Minute Horizon Simulation
          </p>
          <h3 className="text-base font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
            {lang === "vi"
              ? "Đường cong thời điểm chuyển trạng thái"
              : "Optimal Tactical Pivot Timeline"}
          </h3>
        </div>
        <div ref={chartRef} className="w-full h-56" />
      </section>

      {/* 4. Immediate Risk Windows, Finishing Efficiency & 4 Tactical Pitch Zones */}
      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-6">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
            Threat Windows · Finishing · Pitch Zones
          </p>
          <h3 className="text-base font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
            {lang === "vi"
              ? "Chẩn đoán vùng nguy hiểm & hiệu suất dứt điểm"
              : "Threat Windows & Finishing Diagnostics"}
          </h3>
        </div>

        {/* 5-KPI Flat Hairline Bar */}
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-4 py-4 hairline-t hairline-b font-mono tabular-nums">
          {[
            { lbl: lang === "vi" ? "Bàn 5' tới" : "Goal Next 5'", val: gt.next_5m, cls: "text-[#F5F6F8]" },
            { lbl: lang === "vi" ? "Bàn 10' tới" : "Goal Next 10'", val: gt.next_10m, cls: "text-amber-400" },
            { lbl: lang === "vi" ? "Bàn 15' tới" : "Goal Next 15'", val: gt.next_15m, cls: "text-[#F5F6F8]" },
            { lbl: `${match.home_short} ${lang === "vi" ? "thủng 10'" : "Concede 10'"}`, val: gt.home_concede_10m, cls: "text-emerald-400" },
            { lbl: `${match.away_short} ${lang === "vi" ? "thủng 10'" : "Concede 10'"}`, val: gt.away_concede_10m, cls: "text-amber-400" },
          ].map((item) => (
            <div key={item.lbl}>
              <div className="text-[10px] font-sans text-[#646B78]">{item.lbl}</div>
              <div className={`text-lg font-medium mt-0.5 ${item.cls}`}>
                <AnimatedNumber value={item.val * 100} decimals={1} suffix="%" />
              </div>
            </div>
          ))}
        </div>

        {/* Finishing Efficiency Split (Pro Telemetry) */}
        {showProMetrics && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-6 text-xs">
            {[analytics.home_finishing, analytics.away_finishing].map((diag) => {
              const isHome = diag.team === "home";
              const name = isHome ? match.home_team : match.away_team;
              return (
                <div key={diag.team} className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className={`font-semibold ${isHome ? "text-emerald-400" : "text-amber-400"}`}>
                      {name}
                    </span>
                    <span
                      className={`font-mono font-medium ${
                        diag.finishing_delta >= 0.2
                          ? "text-emerald-400"
                          : diag.finishing_delta <= -0.4
                          ? "text-rose-400"
                          : "text-[#D1D5DB]"
                      }`}
                    >
                      G−xG {diag.finishing_delta >= 0 ? "+" : ""}
                      {diag.finishing_delta.toFixed(2)}
                    </span>
                  </div>
                  <div className="font-mono text-[11px] text-[#9CA3AF] tabular-nums">
                    {diag.goals}G / {diag.xg.toFixed(2)} xG · {diag.xg_per_shot.toFixed(2)} xG/sh · {diag.sot}{" "}
                    {lang === "vi" ? "trúng đích" : "on target"}
                  </div>
                  <div className="text-[11px] text-[#646B78] leading-relaxed">
                    {lang === "vi" ? diag.verdict_vi : diag.verdict_en}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* 4 Tactical Pitch Zones */}
        <div className="pt-4 hairline-t space-y-3">
          <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-[#646B78]">
            {lang === "vi" ? "Phân bổ xG theo 4 vùng sân" : "xG Distribution · 4 Pitch Zones"}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
            {analytics.pitch_zones.map((z) => (
              <div key={z.zone} className="space-y-1.5">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-medium text-[#E5E7EB]">
                    {lang === "vi" ? z.label_vi : z.label_en}
                  </span>
                </div>
                <div className="flex items-center justify-between font-mono text-[11px] tabular-nums">
                  <span className="text-emerald-400">
                    {match.home_short} {z.home_xg.toFixed(2)} ({z.home_shots}) · {z.home_share_pct}%
                  </span>
                  <span className="text-amber-400">
                    {match.away_short} {z.away_xg.toFixed(2)} ({z.away_shots}) · {z.away_share_pct}%
                  </span>
                </div>
                <div className="h-[3px] rounded-full bg-white/[0.06] overflow-hidden flex">
                  <motion.div
                    className="h-full bg-emerald-400"
                    animate={{ width: `${Math.min(100, z.home_share_pct)}%` }}
                    transition={SPRING_SNAPPY}
                  />
                  <motion.div
                    className="h-full bg-amber-400 ml-auto"
                    animate={{ width: `${Math.min(100, z.away_share_pct)}%` }}
                    transition={SPRING_SNAPPY}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
