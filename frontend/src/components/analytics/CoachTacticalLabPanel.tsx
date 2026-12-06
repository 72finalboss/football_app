"use client";

import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import {
  Activity,
  AlertTriangle,
  ArrowRightLeft,
  ArrowUpRight,
  Compass,
  FileSpreadsheet,
  Flame,
  Shield,
  Sparkles,
  Target,
  Users,
} from "lucide-react";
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
      animationDuration: 300,
      tooltip: {
        trigger: "axis",
        backgroundColor: "rgba(11,17,29,0.96)",
        borderColor: "rgba(148,163,184,0.25)",
        textStyle: { color: "#F1F5F9", fontSize: 12 },
        valueFormatter: (v: number) => `${(Number(v) * 100).toFixed(1)}%`,
      },
      legend: {
        top: 0,
        textStyle: { color: "#94A3B8", fontSize: 11 },
      },
      grid: { top: 32, left: 42, right: 16, bottom: 26 },
      xAxis: {
        type: "category",
        data: xs,
        axisLine: { lineStyle: { color: "#334155" } },
        axisLabel: { color: "#94A3B8", fontSize: 11 },
      },
      yAxis: {
        type: "value",
        min: (v: { min: number }) => Math.max(0, Math.floor(v.min * 100 - 4) / 100),
        max: (v: { max: number }) => Math.min(1, Math.ceil(v.max * 100 + 4) / 100),
        axisLabel: {
          color: "#94A3B8",
          fontSize: 11,
          formatter: (val: number) => `${Math.round(val * 100)}%`,
        },
        splitLine: { lineStyle: { color: "rgba(148,163,184,0.1)" } },
      },
      series: [
        {
          name: lang === "vi" ? "Khối Thấp (5-4-1)" : "Low Block (5-4-1)",
          type: "line",
          smooth: true,
          symbol: "circle",
          symbolSize: 5,
          lineStyle: { width: 2.5, color: "#38BDF8" },
          itemStyle: { color: "#38BDF8" },
          data: coachLab.pivot_curve.map((p) => p.low_block_win),
        },
        {
          name: lang === "vi" ? "Cân Bằng (4-3-3)" : "Balanced (4-3-3)",
          type: "line",
          smooth: true,
          symbol: "none",
          lineStyle: { width: 2, type: "dashed", color: "#94A3B8" },
          itemStyle: { color: "#94A3B8" },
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
          lineStyle: { width: 2.5, color: "#10B981" },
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
      if (res) {
        setCustomSwapResult(res);
      }
      if (applyToMatch && onRefresh) {
        await onRefresh();
      }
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
    <div id="coach-tactical-lab-panel" className="space-y-4">
      {/* 1. Touchline Coach Selector & StatsBomb-Calibrated Posture Recommendation */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
              <Compass className="w-4 h-4 text-emerald-400" />
              <span>
                {lang === "vi"
                  ? "Phòng Quyết Định Chiến Thuật HLV (StatsBomb Calibrated)"
                  : "Coach's Sideline Decision Lab (StatsBomb Calibrated)"}
              </span>
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {lang === "vi"
                ? "Hiệu chỉnh từ 21,000+ phút chiến thuật StatsBomb & chỉ số xG/90 + thể lực cầu thủ thực tế trên sân."
                : "Fitted on 21,000+ StatsBomb tactical minutes & real on-pitch player xG/90, xA/90 & fatigue decay."}
            </p>
          </div>

          <div className="inline-flex rounded-xl p-0.5 surface-subtle text-xs">
            <button
              type="button"
              id="coach-side-home-btn"
              onClick={() => onChangeFocusSide("home")}
              className={`px-3 py-1.5 rounded-lg font-bold transition ${
                focusSide === "home"
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {lang === "vi" ? `HLV ${match.home_short}` : `${match.home_short} Coach`}
            </button>
            <button
              type="button"
              id="coach-side-away-btn"
              onClick={() => onChangeFocusSide("away")}
              className={`px-3 py-1.5 rounded-lg font-bold transition ${
                focusSide === "away"
                  ? "bg-orange-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {lang === "vi" ? `HLV ${match.away_short}` : `${match.away_short} Coach`}
            </button>
          </div>
        </div>

        {/* Optimal Recommendation Banner */}
        <div
          id="coach-recommended-banner"
          className="rounded-xl p-3.5 bg-emerald-500/12 border border-emerald-500/35 flex flex-wrap items-center justify-between gap-3"
        >
          <div className="flex items-start gap-2.5">
            <Sparkles className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
            <div className="text-xs sm:text-sm font-semibold text-emerald-100 leading-relaxed">
              {lang === "vi" ? coachLab.headline_call_vi : coachLab.headline_call_en}
            </div>
          </div>
          {coachLab.optimal_lockdown_minute !== null &&
            coachLab.optimal_lockdown_minute !== undefined && (
              <span className="px-2.5 py-1 rounded-lg bg-sky-500/15 border border-sky-500/35 text-[11px] font-mono font-bold text-sky-300 shrink-0">
                {lang === "vi"
                  ? `Mốc khóa trận tối ưu: ${coachLab.optimal_lockdown_minute}'`
                  : `Optimal Low-Block Pivot: ${coachLab.optimal_lockdown_minute}'`}
              </span>
            )}
        </div>

        {/* 4 Calibrated Tactical Posture Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {coachLab.postures.map((p) => {
            const primaryProb = isKo && p.qualify_prob != null ? p.qualify_prob : p.win_prob;
            const primaryDelta = isKo && p.qualify_delta != null ? p.qualify_delta : p.win_delta;
            return (
              <div
                key={p.posture}
                id={`coach-posture-${p.posture}`}
                className={`rounded-xl p-3.5 border transition space-y-2 ${
                  p.is_recommended
                    ? "bg-emerald-500/10 border-emerald-500/45 shadow-sm"
                    : "surface-subtle border-slate-800"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-1.5">
                      <span className="text-xs font-bold text-white">
                        {lang === "vi" ? p.label_vi : p.label_en}
                      </span>
                      <span className="px-1.5 py-0.5 rounded bg-slate-800 text-[10px] font-mono text-slate-300">
                        {p.formation_hint}
                      </span>
                    </div>
                    {p.is_recommended && (
                      <span className="inline-block mt-1 px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 text-[10px] font-bold">
                        {lang === "vi" ? "★ KHUYẾN NGHỊ TỐI ƯU" : "★ OPTIMAL CALL"}
                      </span>
                    )}
                  </div>
                  <div className="text-right font-mono tabular-nums">
                    <div className="text-base font-extrabold text-white">
                      {formatPct(primaryProb)}
                    </div>
                    <div
                      className={`text-[11px] font-bold ${
                        primaryDelta > 0.001
                          ? "text-emerald-400"
                          : primaryDelta < -0.001
                          ? "text-rose-400"
                          : "text-slate-400"
                      }`}
                    >
                      {isKo ? (lang === "vi" ? "Đi tiếp " : "Qual ") : ""}
                      {formatSignedDelta(primaryDelta)}
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-1.5 text-[11px] font-mono tabular-nums pt-1 border-t border-slate-800/80">
                  <div>
                    <span className="text-slate-500 block font-sans">
                      {lang === "vi" ? "Thắng 90'" : "Win 90'"}
                    </span>
                    <span className="text-slate-200 font-semibold">{formatPct(p.win_prob)}</span>
                  </div>
                  <div>
                    <span className="text-slate-500 block font-sans">
                      {lang === "vi" ? "Giữ sạch lưới" : "Clean Sheet"}
                    </span>
                    <span className="text-sky-300 font-semibold">
                      {formatPct(p.clean_sheet_prob)}
                    </span>
                  </div>
                  <div className="text-right">
                    <span className="text-slate-500 block font-sans">
                      {lang === "vi" ? "Thủng 10'" : "Concede 10'"}
                    </span>
                    <span className="text-amber-300 font-semibold">
                      {formatPct(p.concede_10m_prob)}
                    </span>
                  </div>
                </div>

                <p className="text-[11px] text-slate-400 leading-snug">
                  {lang === "vi" ? p.rationale_vi : p.rationale_en}
                </p>
              </div>
            );
          })}
        </div>
      </section>

      {/* 2. Real Starter Out -> Bench Player In Roster Swap Simulator */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm sm:text-base font-bold text-white flex items-center gap-2">
              <Users className="w-4 h-4 text-sky-400" />
              <span>
                {lang === "vi"
                  ? `Thay Người Cầu Thủ Thực Tế (xG/90 · xA/90 · Thể Lực) — ${coachLab.focus_team}`
                  : `Real Starter → Bench Sub Swap Engine (Per-90 + Fatigue) — ${coachLab.focus_team}`}
              </span>
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              {lang === "vi"
                ? `Đang có ${onPitch.length} cầu thủ trên sân & ${bench.length} cầu thủ dự bị sẵn sàng vào sân.`
                : `${onPitch.length} active players on pitch · ${bench.length} fresh bench substitutes available.`}
            </p>
          </div>

          <button
            type="button"
            id="toggle-coach-roster-csv-btn"
            onClick={() => setRosterDrawerOpen((p) => !p)}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg surface-subtle text-xs text-sky-300 hover:text-sky-200 font-semibold"
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            <span>{lang === "vi" ? "Cập nhật CSV Đội hình" : "Edit Squad CSV"}</span>
          </button>
        </div>

        {rosterDrawerOpen && (
          <div className="rounded-xl p-3 surface-subtle space-y-2 text-xs">
            <div className="text-slate-300 font-semibold">
              {lang === "vi"
                ? "Dán CSV đội hình (team,name,position,is_starter,xg_per90,xa_per90,defensive_impact_per90,penalty_conversion):"
                : "Paste squad CSV (team,name,position,is_starter,xg_per90,xa_per90,defensive_impact_per90,penalty_conversion):"}
            </div>
            <textarea
              rows={4}
              value={rosterCsvText}
              onChange={(e) => setRosterCsvText(e.target.value)}
              placeholder="home,Lamine Yamal,FW,true,0.34,0.39,-0.01,0.82"
              className="w-full rounded-lg p-2 bg-slate-950 border border-slate-800 text-slate-200 font-mono text-[11px]"
            />
            <button
              type="button"
              disabled={swapBusy || !rosterCsvText.trim()}
              onClick={() => void handleSaveRosterCsv()}
              className="px-3.5 py-1.5 rounded-lg bg-emerald-500 text-slate-950 font-bold hover:bg-emerald-400"
            >
              {lang === "vi" ? "Áp dụng Đội hình Mới" : "Apply Squad Roster"}
            </button>
          </div>
        )}

        {/* Interactive Custom Pair Picker: Starter Out x Bench Sub In */}
        {outfieldOnPitch.length > 0 && outfieldBench.length > 0 && (
          <div
            id="custom-player-swap-simulator"
            className="rounded-xl p-3.5 bg-slate-950/75 border border-slate-800 space-y-3 text-xs"
          >
            <div className="font-bold text-sky-300 flex items-center gap-1.5">
              <ArrowRightLeft className="w-3.5 h-3.5" />
              <span>
                {lang === "vi"
                  ? "Mô phỏng cặp thay người tùy chọn (Rút cầu thủ trên sân → Tung cầu thủ dự bị)"
                  : "Interactive Pair Simulator (Select On-Pitch Starter Out → Bench Sub In)"}
              </span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-end">
              <label className="sm:col-span-4 space-y-1">
                <span className="text-[11px] text-rose-300 font-semibold">
                  {lang === "vi" ? "Rút ra (Trên sân)" : "Starter Out (On Pitch)"}
                </span>
                <select
                  id="swap-starter-out-select"
                  value={selectedOutId}
                  onChange={(e) => setSelectedOutId(e.target.value)}
                  className="w-full rounded-lg px-2.5 py-2 bg-slate-900 border border-slate-700 text-white"
                >
                  {outfieldOnPitch.map((p) => (
                    <option key={p.player_id} value={p.player_id}>
                      {p.name} ({p.position} · {Math.round(p.minutes_played)}&apos;)
                    </option>
                  ))}
                </select>
              </label>

              <label className="sm:col-span-4 space-y-1">
                <span className="text-[11px] text-emerald-300 font-semibold">
                  {lang === "vi" ? "Tung vào (Dự bị)" : "Bench Sub In (Fresh)"}
                </span>
                <select
                  id="swap-bench-in-select"
                  value={selectedInId}
                  onChange={(e) => setSelectedInId(e.target.value)}
                  className="w-full rounded-lg px-2.5 py-2 bg-slate-900 border border-slate-700 text-white"
                >
                  {outfieldBench.map((p) => (
                    <option key={p.player_id} value={p.player_id}>
                      {p.name} ({p.position} · {p.xg_per90.toFixed(2)} xG/90)
                    </option>
                  ))}
                </select>
              </label>

              <div className="sm:col-span-4 flex gap-1.5">
                <button
                  type="button"
                  id="simulate-custom-swap-btn"
                  disabled={swapBusy}
                  onClick={() => void handleSimulatePair(false)}
                  className="flex-1 py-2 px-2.5 rounded-lg bg-sky-500/20 border border-sky-500/40 text-sky-200 hover:bg-sky-500/30 font-bold transition"
                >
                  {lang === "vi" ? "Tính Δ%" : "Simulate"}
                </button>
                <button
                  type="button"
                  id="commit-custom-swap-btn"
                  disabled={swapBusy}
                  onClick={() => void handleSimulatePair(true)}
                  className="flex-1 py-2 px-2.5 rounded-lg bg-emerald-500 text-slate-950 hover:bg-emerald-400 font-bold transition"
                >
                  {lang === "vi" ? "Thay luôn" : "Apply Sub"}
                </button>
              </div>
            </div>

            {customSwapResult && (
              <div
                id="custom-swap-preview-box"
                className="rounded-lg p-2.5 bg-sky-500/10 border border-sky-500/30 flex flex-wrap items-center justify-between gap-2"
              >
                <div className="text-[11px] text-slate-200">
                  {lang === "vi" ? customSwapResult.rationale_vi : customSwapResult.rationale_en}
                </div>
                <div className="font-mono font-extrabold text-emerald-300 text-xs">
                  {isKo && customSwapResult.qualify_delta != null
                    ? `Qual ${formatSignedDelta(customSwapResult.qualify_delta)}`
                    : `Win ${formatSignedDelta(customSwapResult.win_delta)}`}{" "}
                  · ΔFT {customSwapResult.projected_goals_delta >= 0 ? "+" : ""}
                  {customSwapResult.projected_goals_delta.toFixed(2)}G
                </div>
              </div>
            )}
          </div>
        )}

        {/* Top 5 Ranked Real Player-for-Player Swaps */}
        <div className="space-y-2">
          {realSwaps.length > 0
            ? realSwaps.map((sw, idx) => {
                const delta = isKo && sw.qualify_delta != null ? sw.qualify_delta : sw.win_delta;
                return (
                  <div
                    key={sw.swap_id}
                    className="rounded-xl px-3.5 py-3 surface-subtle flex flex-wrap items-center justify-between gap-2.5 text-xs"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[11px] text-slate-500">#{idx + 1}</span>
                        <span className="font-bold text-emerald-300">{sw.sub_in.name}</span>
                        <span className="text-slate-500 text-[11px]">
                          {lang === "vi" ? "thay" : "for"}
                        </span>
                        <span className="font-semibold text-rose-300">{sw.starter_out.name}</span>
                        <span className="px-1.5 py-0.5 rounded bg-slate-800/90 font-mono text-[10px] text-slate-300">
                          {sw.starter_out.position}→{sw.sub_in.position} · ATT{" "}
                          {sw.attack_delta_pct >= 0 ? "+" : ""}
                          {sw.attack_delta_pct.toFixed(0)}% · OPP{" "}
                          {sw.defense_delta_pct >= 0 ? "+" : ""}
                          {sw.defense_delta_pct.toFixed(0)}%
                        </span>
                      </div>
                      <p className="text-[11px] text-slate-400 mt-1">
                        {lang === "vi" ? sw.rationale_vi : sw.rationale_en}
                      </p>
                    </div>

                    <div className="flex items-center gap-2 font-mono tabular-nums shrink-0">
                      <span
                        className={`px-2 py-1 rounded-lg font-bold ${
                          delta >= 0.002
                            ? "bg-emerald-500/15 text-emerald-300"
                            : delta <= -0.002
                            ? "bg-rose-500/15 text-rose-300"
                            : "bg-slate-800 text-slate-300"
                        }`}
                      >
                        {formatSignedDelta(delta)}
                      </span>
                      <button
                        type="button"
                        disabled={swapBusy}
                        onClick={() => void handleApplyRecommendedSwap(sw)}
                        className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-emerald-500 hover:text-slate-950 font-sans font-bold text-[11px] text-slate-200 transition"
                      >
                        {lang === "vi" ? "Thay" : "Sub"}
                      </button>
                    </div>
                  </div>
                );
              })
            : coachLab.substitutions.map((sub, idx) => (
                <div
                  key={sub.sub_key}
                  className="rounded-xl px-3.5 py-2.5 surface-subtle flex items-center justify-between gap-2 text-xs"
                >
                  <div>
                    <span className="font-mono text-slate-500 mr-2">#{idx + 1}</span>
                    <span className="font-bold text-white">
                      {lang === "vi" ? sub.label_vi : sub.label_en}
                    </span>
                  </div>
                  <span className="font-mono font-bold text-emerald-300">
                    {formatSignedDelta(sub.win_delta)}
                  </span>
                </div>
              ))}
        </div>
      </section>

      {/* 3. Optimal Time-to-Pivot Curve (ECharts) */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-3">
        <div>
          <h3 className="text-sm sm:text-base font-bold text-white flex items-center gap-2">
            <Activity className="w-4 h-4 text-emerald-400" />
            <span>
              {lang === "vi"
                ? "Đường Cong Thời Điểm Chuyển Trạng Thái (Optimal Pivot Timeline)"
                : "Optimal Tactical Pivot Timeline (Low Block vs High Press)"}
            </span>
          </h3>
          <p className="text-xs text-slate-400 mt-0.5">
            {lang === "vi"
              ? "So sánh hiệu quả Khối Thấp vs Pressing Cao theo từng mốc 5 phút từ hiện tại đến phút 90'."
              : "Compares Low Block vs Balanced vs High Press effectiveness every 5 minutes from now to full time."}
          </p>
        </div>
        <div ref={chartRef} className="w-full h-56" />
      </section>

      {/* 4. Immediate Conceding Risk (5'/10'/15') & Pitch Zone xG Breakdown */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
        <h3 className="text-sm sm:text-base font-bold text-white flex items-center gap-2">
          <Target className="w-4 h-4 text-amber-400" />
          <span>
            {lang === "vi"
              ? "Chẩn Đoán Vùng Nguy Hiểm & Hiệu Suất Dứt Điểm (Pitch Zones & Finishing)"
              : "Pitch Zone Threat & Finishing Efficiency Diagnostics"}
          </span>
        </h3>

        <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 text-xs">
          <div className="rounded-xl p-2.5 surface-subtle">
            <div className="text-[11px] text-slate-400 flex items-center gap-1">
              <Flame className="w-3 h-3 text-amber-400" />
              <span>{lang === "vi" ? "Bàn 5' tới" : "Goal Next 5'"}</span>
            </div>
            <div className="font-mono font-extrabold text-base text-white mt-0.5">
              {formatPct(gt.next_5m)}
            </div>
          </div>
          <div className="rounded-xl p-2.5 surface-subtle">
            <div className="text-[11px] text-slate-400">
              {lang === "vi" ? "Bàn 10' tới" : "Goal Next 10'"}
            </div>
            <div className="font-mono font-extrabold text-base text-amber-300 mt-0.5">
              {formatPct(gt.next_10m)}
            </div>
          </div>
          <div className="rounded-xl p-2.5 surface-subtle">
            <div className="text-[11px] text-slate-400">
              {lang === "vi" ? "Bàn 15' tới" : "Goal Next 15'"}
            </div>
            <div className="font-mono font-extrabold text-base text-white mt-0.5">
              {formatPct(gt.next_15m)}
            </div>
          </div>
          <div className="rounded-xl p-2.5 surface-subtle border border-emerald-500/20">
            <div className="text-[11px] text-emerald-300 flex items-center gap-1">
              <AlertTriangle className="w-3 h-3" />
              <span>
                {match.home_short} {lang === "vi" ? "thủng 10'" : "Concede 10'"}
              </span>
            </div>
            <div className="font-mono font-extrabold text-base text-emerald-200 mt-0.5">
              {formatPct(gt.home_concede_10m)}
            </div>
          </div>
          <div className="rounded-xl p-2.5 surface-subtle border border-orange-500/20">
            <div className="text-[11px] text-orange-300 flex items-center gap-1">
              <Shield className="w-3 h-3" />
              <span>
                {match.away_short} {lang === "vi" ? "thủng 10'" : "Concede 10'"}
              </span>
            </div>
            <div className="font-mono font-extrabold text-base text-orange-200 mt-0.5">
              {formatPct(gt.away_concede_10m)}
            </div>
          </div>
        </div>

        {/* Finishing Efficiency Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          {[analytics.home_finishing, analytics.away_finishing].map((diag) => {
            const isHome = diag.team === "home";
            const name = isHome ? match.home_team : match.away_team;
            return (
              <div
                key={diag.team}
                className={`rounded-xl p-3 surface-subtle border space-y-1.5 ${
                  isHome ? "border-emerald-500/25" : "border-orange-500/25"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className={`font-bold ${isHome ? "text-emerald-300" : "text-orange-300"}`}>
                    {name}
                  </span>
                  <span
                    className={`font-mono font-bold px-2 py-0.5 rounded ${
                      diag.finishing_delta >= 0.2
                        ? "bg-emerald-500/15 text-emerald-300"
                        : diag.finishing_delta <= -0.4
                        ? "bg-rose-500/15 text-rose-300"
                        : "bg-slate-800 text-slate-300"
                    }`}
                  >
                    G−xG {diag.finishing_delta >= 0 ? "+" : ""}
                    {diag.finishing_delta.toFixed(2)}
                  </span>
                </div>
                <div className="flex items-center gap-3 font-mono text-[11px] text-slate-300 tabular-nums">
                  <span>
                    {diag.goals}G / {diag.xg.toFixed(2)} xG
                  </span>
                  <span>·</span>
                  <span>{diag.xg_per_shot.toFixed(2)} xG/shot</span>
                  <span>·</span>
                  <span>
                    {diag.big_chances} {lang === "vi" ? "cơ hội lớn" : "big chances"}
                  </span>
                </div>
                <div className="text-[11px] text-slate-400">
                  {lang === "vi" ? diag.verdict_vi : diag.verdict_en}
                </div>
              </div>
            );
          })}
        </div>

        {/* 4 Pitch Zones Breakdown */}
        <div className="space-y-2">
          <div className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
            <ArrowUpRight className="w-3.5 h-3.5 text-emerald-400" />
            <span>
              {lang === "vi"
                ? "Phân bổ xG theo 4 khu vực dứt điểm trên sân"
                : "xG Distribution Across 4 Tactical Pitch Zones"}
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
            {analytics.pitch_zones.map((z) => (
              <div key={z.zone} className="rounded-xl p-2.5 surface-subtle space-y-1.5">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-semibold text-slate-200">
                    {lang === "vi" ? z.label_vi : z.label_en}
                  </span>
                </div>
                <div className="flex items-center justify-between font-mono text-[11px] tabular-nums">
                  <span className="text-emerald-300">
                    {match.home_short}: {z.home_xg.toFixed(2)} xG ({z.home_shots}) · {z.home_share_pct}%
                  </span>
                  <span className="text-orange-300">
                    {match.away_short}: {z.away_xg.toFixed(2)} xG ({z.away_shots}) · {z.away_share_pct}%
                  </span>
                </div>
                <div className="h-1.5 rounded-full bg-slate-900 overflow-hidden flex">
                  <div
                    className="h-full bg-emerald-500"
                    style={{ width: `${Math.min(100, z.home_share_pct)}%` }}
                  />
                  <div
                    className="h-full bg-orange-500 ml-auto"
                    style={{ width: `${Math.min(100, z.away_share_pct)}%` }}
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
