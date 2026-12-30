"use client";

import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRightLeft, FileSpreadsheet } from "lucide-react";
import {
  AnimatedNumber,
  EASE_EDITORIAL,
  SPRING_SNAPPY,
} from "@/components/motion/MotionPrimitives";
import { isLocalMatchId, simulateSwap, updateMatchRoster } from "@/lib/apiClient";
import { positionText } from "@/lib/offline/coach";
import { formatPct, formatSignedDelta } from "@/lib/probabilityFormatters";
import { xgKnown } from "@/lib/xg";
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
  // substitutions are made and line-ups changed only on a match played on this device (a server match is read-only:
  // its swaps can still be previewed)
  const editable = isLocalMatchId(match.match_id);

  const onPitch = coachLab.on_pitch_roster;
  const bench = coachLab.bench_roster;
  const outfieldOnPitch = onPitch.filter((p) => p.position !== "GK");
  // those whose position the source gives first; the others ("?") can still be picked by hand
  const outfieldBench = bench
    .filter((p) => p.position !== "GK")
    .sort((a, b) => Number(b.position_known !== false) - Number(a.position_known !== false));
  const isKo =
    coachLab.baseline_qualify_prob !== null &&
    coachLab.baseline_qualify_prob !== undefined;

  const [selectedOutId, setSelectedOutId] = useState<string>("");
  const [selectedInId, setSelectedInId] = useState<string>("");
  const [customSwapResult, setCustomSwapResult] =
    useState<PlayerSwapRecommendation | null>(null);
  const [swapBusy, setSwapBusy] = useState(false);

  const [rosterDrawerOpen, setRosterDrawerOpen] = useState(false);
  const [rosterCsvText, setRosterCsvText] = useState("");
  const [rosterCsvError, setRosterCsvError] = useState(false);
  const setScrubbedMinute = useMatchStore((s) => s.setScrubbedMinute);

  useEffect(() => {
    setSelectedOutId(outfieldOnPitch[0]?.player_id ?? "");
    setSelectedInId(outfieldBench[0]?.player_id ?? "");
    setCustomSwapResult(null);
  }, [focusSide, match.match_id, outfieldOnPitch.length, outfieldBench.length]);

  const handleSimulatePair = async (applyToMatch: boolean) => {
    if (!selectedOutId || !selectedInId || swapBusy) return;
    setSwapBusy(true);
    if (applyToMatch) setScrubbedMinute(null);
    try {
      const res = await simulateSwap(match.match_id, {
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
    setScrubbedMinute(null);
    try {
      await simulateSwap(match.match_id, {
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
      const updated = updateMatchRoster(match.match_id, {
        csv_text: rosterCsvText.trim(),
      });
      setRosterCsvError(!updated);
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
  const realSwaps = coachLab.player_swaps;
  const hasXg = xgKnown(match.live_stats, match.state);

  return (
    <div id="coach-tactical-lab-panel" className="space-y-7">
      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              Line-up From the Feed · Per-90 + Fatigue
            </p>
            <h2 className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
              {lang === "vi" ? "Phòng quyết định chiến thuật HLV" : "Coach's Sideline Decision Lab"}
            </h2>
          </div>

          {/* Home / away focus switcher */}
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

        {/* Headline call */}
        <div
          id="coach-recommended-banner"
          className="py-3.5 px-4 rounded-xl bg-white/[0.035] border-l-2 border-emerald-400 flex flex-wrap items-center justify-between gap-3"
        >
          <div className="text-xs sm:text-sm text-[#F5F6F8] font-medium leading-relaxed">
            {lang === "vi" ? coachLab.headline_call_vi : coachLab.headline_call_en}
          </div>
          <span id="coach-baseline" className="font-mono tabular-nums text-[11px] text-[#9CA3AF] shrink-0">
            {isKo && coachLab.baseline_qualify_prob != null
              ? `${lang === "vi" ? "Đi tiếp" : "Qualify"} ${formatPct(coachLab.baseline_qualify_prob)}`
              : lang === "vi"
              ? `Thắng ${formatPct(coachLab.baseline_win_prob)} · Hòa ${formatPct(coachLab.baseline_draw_prob)} · Thua ${formatPct(coachLab.baseline_loss_prob)}`
              : `Win ${formatPct(coachLab.baseline_win_prob)} · Draw ${formatPct(coachLab.baseline_draw_prob)} · Loss ${formatPct(coachLab.baseline_loss_prob)}`}
          </span>
        </div>
      </section>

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

          {editable && (
          <button
            type="button"
            id="toggle-coach-roster-csv-btn"
            onClick={() => setRosterDrawerOpen((p) => !p)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full btn-editorial-ghost text-xs font-medium"
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            <span>{lang === "vi" ? "Sửa CSV Đội hình" : "Edit Squad CSV"}</span>
          </button>
          )}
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
                {rosterCsvError && (
                  <p className="text-rose-300">
                    {lang === "vi"
                      ? "Không đọc được cầu thủ nào: mỗi dòng cần ít nhất đội và tên, cách nhau bằng dấu phẩy."
                      : "No player could be read: each line needs at least a team and a name, separated by a comma."}
                  </p>
                )}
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

        {/* Custom swap pair picker */}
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
                      {p.name} ({positionText(p)} · {Math.round(p.minutes_played)}&apos;)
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
                      {p.name} ({positionText(p)} · {p.xg_per90.toFixed(2)} xG/90)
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
                {editable && (
                <button
                  type="button"
                  id="commit-custom-swap-btn"
                  disabled={swapBusy}
                  onClick={() => void handleSimulatePair(true)}
                  className="flex-1 py-2 px-3 rounded-full btn-editorial-primary"
                >
                  {lang === "vi" ? "Thay luôn" : "Apply Sub"}
                </button>
                )}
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

        {/* Ranked swaps, falling back to generic substitutions */}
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
                          {positionText(sw.starter_out)}→{sw.sub_in.position} · ATT{" "}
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
                      {editable && (
                      <button
                        type="button"
                        disabled={swapBusy}
                        onClick={() => void handleApplyRecommendedSwap(sw)}
                        className="px-3 py-1 rounded-full btn-editorial-ghost text-[11px] font-sans font-medium"
                      >
                        {lang === "vi" ? "Thay" : "Sub"}
                      </button>
                      )}
                    </div>
                  </div>
                );
              })
            : coachLab.substitutions.length === 0
            ? (
                <p className="py-3 text-xs text-[#9CA3AF]">
                  {onPitch.length > 0
                    ? lang === "vi"
                      ? coachLab.headline_call_vi
                      : coachLab.headline_call_en
                    : lang === "vi"
                    ? editable
                      ? "Nguồn dữ liệu không có đội hình cho trận này — dán CSV đội hình ở trên để mô phỏng thay người."
                      : "Nguồn dữ liệu không có đội hình cho trận này — mở trận trong Sandbox để dán CSV đội hình."
                    : editable
                    ? "The data source has no line-up for this match — paste a squad CSV above to simulate substitutions."
                    : "The data source has no line-up for this match — open it in a sandbox to paste a squad CSV."}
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

        {/* Goal threat KPIs */}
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

        {/* Finishing efficiency (pro metrics only) */}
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
                        !hasXg
                          ? "text-[#D1D5DB]"
                          : diag.finishing_delta >= 0.2
                          ? "text-emerald-400"
                          : diag.finishing_delta <= -0.4
                          ? "text-rose-400"
                          : "text-[#D1D5DB]"
                      }`}
                    >
                      G−xG {hasXg ? `${diag.finishing_delta >= 0 ? "+" : ""}${diag.finishing_delta.toFixed(2)}` : "—"}
                    </span>
                  </div>
                  <div className="font-mono text-[11px] text-[#9CA3AF] tabular-nums">
                    {diag.goals}G / {hasXg ? `${diag.xg.toFixed(2)} xG · ${diag.xg_per_shot.toFixed(2)} xG/sh` : "— xG"} · {diag.sot}{" "}
                    {lang === "vi" ? "trúng đích" : "on target"}
                  </div>
                  <div className="text-[11px] text-[#646B78] leading-relaxed">
                    {!hasXg
                      ? lang === "vi" ? "Nguồn dữ liệu này không có xG" : "This feed has no xG"
                      : lang === "vi" ? diag.verdict_vi : diag.verdict_en}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Pitch zones */}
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
                    {match.home_short} {hasXg ? `${z.home_xg.toFixed(2)} (${z.home_shots}) · ${z.home_share_pct}%` : "—"}
                  </span>
                  <span className="text-amber-400">
                    {match.away_short} {hasXg ? `${z.away_xg.toFixed(2)} (${z.away_shots}) · ${z.away_share_pct}%` : "—"}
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
