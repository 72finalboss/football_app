"use client";

import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Minus, MousePointerClick, Plus, RefreshCw } from "lucide-react";
import {
  AnimatedNumber,
  EASE_EDITORIAL,
  SPRING_SNAPPY,
} from "@/components/motion/MotionPrimitives";
import { isLocalMatchId, logPitchShot, previewShotXg, updateLiveStats } from "@/lib/apiClient";
import { CALIBRATED, eventMinuteLabel } from "@/lib/offline/engine";
import { formatSignedDelta } from "@/lib/probabilityFormatters";
import { xgKnown } from "@/lib/xg";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  LiveTacticalStats,
  MatchAnalyticsResponse,
  MatchSummary,
  ShotEvent,
  ShotOutcome,
  TeamSide,
} from "@/types/match";

interface TacticalShotMapPanelProps {
  match: MatchSummary;
  analytics: MatchAnalyticsResponse;
  onStatsUpdated: () => Promise<void>;
}

export function TacticalShotMapPanel({
  match,
  analytics,
  onStatsUpdated,
}: TacticalShotMapPanelProps) {
  const lang = useMatchStore((s) => s.lang);
  const showProMetrics = useMatchStore((s) => s.showProMetrics);
  const setFullState = useMatchStore((s) => s.setFullState);
  const setScrubbedMinute = useMatchStore((s) => s.setScrubbedMinute);
  // shots and statistics are changed only on a match played on this device (a server match is read-only)
  const editable = isLocalMatchId(match.match_id);

  const [selectedShotId, setSelectedShotId] = useState<string | null>(null);
  const [draftStats, setDraftStats] = useState<LiveTacticalStats>(analytics.live_stats);
  const [saving, setSaving] = useState(false);

  const [tapLoggerEnabled, setTapLoggerEnabled] = useState(false);
  const [tapCoord, setTapCoord] = useState<{ x: number; y: number }>({ x: 89.5, y: 50.0 });
  const [shotSide, setShotSide] = useState<TeamSide>("home");
  const [shooterName, setShooterName] = useState("");
  const [shotOutcome, setShotOutcome] = useState<ShotOutcome>("saved");
  const [isHeader, setIsHeader] = useState(false);
  const [isSetPiece, setIsSetPiece] = useState(false);
  const [isPenalty, setIsPenalty] = useState(false);
  const [underPressure, setUnderPressure] = useState(false);

  useEffect(() => {
    setDraftStats(analytics.live_stats);
  }, [analytics.live_stats]);

  const sideRoster = analytics.roster.filter(
    (p) => p.team === shotSide && p.is_on_pitch && p.position !== "GK"
  );

  const sideRosterKey = sideRoster.map((p) => p.name).join("|");

  // a shooter picked for the other side (or substituted off) must not be logged for this side
  useEffect(() => {
    setShooterName((prev) => (sideRoster.some((p) => p.name === prev) ? prev : sideRoster[0]?.name ?? ""));
  }, [shotSide, sideRosterKey]);

  const liveGeo = previewShotXg(tapCoord.x, tapCoord.y, shotSide, {
    isHeader,
    isSetPiece,
    isPenalty,
    underPressure,
  });

  const handlePitchSvgClick = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!tapLoggerEnabled) return;
    const svg = e.currentTarget;
    const rect = svg.getBoundingClientRect();
    const vx = ((e.clientX - rect.left) / rect.width) * 600;
    const vy = ((e.clientY - rect.top) / rect.height) * 340;
    const nx = Math.max(0.5, Math.min(99.5, ((vx - 20) / 560) * 100));
    const ny = Math.max(0.5, Math.min(99.5, ((vy - 16) / 308) * 100));
    setTapCoord({ x: Number(nx.toFixed(1)), y: Number(ny.toFixed(1)) });
  };

  const handleCommitTappedShot = async () => {
    if (saving) return;
    setSaving(true);
    setScrubbedMinute(null);
    try {
      const updated = logPitchShot(match.match_id, {
        minute: match.current_minute,
        team: shotSide,
        player: shooterName.trim() || (shotSide === "home" ? match.home_team : match.away_team),
        x: tapCoord.x,
        y: tapCoord.y,
        outcome: shotOutcome,
        is_header: isHeader,
        is_set_piece: isSetPiece,
        is_penalty: isPenalty,
        under_pressure: underPressure,
      });
      if (updated) setFullState(updated);
      await onStatsUpdated();
    } finally {
      setSaving(false);
    }
  };

  const applyLiveStats = async (next: LiveTacticalStats) => {
    setDraftStats(next);
    setSaving(true);
    try {
      const updated = updateLiveStats(match.match_id, next);
      if (updated) setFullState(updated);
      await onStatsUpdated();
    } finally {
      setSaving(false);
    }
  };

  const adjustStat = (
    key: keyof LiveTacticalStats,
    delta: number,
    minVal = 0,
    maxVal = 100
  ) => {
    const cur = Number(draftStats[key]);
    const nextVal = Number(Math.max(minVal, Math.min(maxVal, cur + delta)).toFixed(2));
    const next: LiveTacticalStats = { ...draftStats, [key]: nextVal };
    if (key === "home_possession") {
      next.away_possession = Number((100 - nextVal).toFixed(1));
    }
    void applyLiveStats(next);
  };

  const { bayesian, shots, wpa_leaderboard, mvp } = analytics;
  // gone from the match (VAR undo, Reset): no longer shown
  const selectedShot: ShotEvent | undefined = shots.find((sh) => sh.id === selectedShotId);

  return (
    <div className="space-y-7">
      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              StatsBomb Shot Telemetry · Logistic Geometry (ROC-AUC{" "}
              {CALIBRATED.shot_xg_logistic.out_of_sample_roc_auc.toFixed(3)} · PR-AUC{" "}
              {CALIBRATED.shot_xg_logistic.out_of_sample_pr_auc.toFixed(3)})
            </p>
            <h2 className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
              {lang === "vi"
                ? "Bản đồ dứt điểm xG & Chạm sân ghi nhận cú sút"
                : "Interactive Pitch xG Shot-Map & Tap-on-Pitch Logger"}
            </h2>
          </div>

          {editable && (
          <button
            type="button"
            id="toggle-tap-shot-logger-btn"
            onClick={() => setTapLoggerEnabled((p) => !p)}
            className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-medium transition ${
              tapLoggerEnabled ? "btn-editorial-primary" : "btn-editorial-ghost text-[#E5E7EB]"
            }`}
          >
            <MousePointerClick className="w-3.5 h-3.5" />
            <span>
              {tapLoggerEnabled
                ? lang === "vi"
                  ? "Đang bật Chạm sân"
                  : "Tap-on-Pitch Active"
                : lang === "vi"
                ? "Chạm sân tính xG"
                : "Tap-on-Pitch Logger"}
            </span>
          </button>
          )}
        </div>

        <div className="w-full overflow-x-auto">
          <svg
            id="pitch-xg-shotmap-svg"
            viewBox="0 0 600 340"
            onClick={handlePitchSvgClick}
            className={`w-full h-auto min-w-[320px] rounded-xl border border-white/[0.08] bg-[#0B0D11] transition ${
              tapLoggerEnabled ? "cursor-crosshair border-white/25" : ""
            }`}
          >
            {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((k) => (
              <rect
                key={k}
                x={20 + k * 56}
                y={16}
                width={56}
                height={308}
                fill={k % 2 === 0 ? "rgba(255,255,255,0.014)" : "transparent"}
              />
            ))}
            <rect x={20} y={16} width={560} height={308} fill="none" stroke="rgba(255,255,255,0.16)" strokeWidth="1.2" />
            <line x1={300} y1={16} x2={300} y2={324} stroke="rgba(255,255,255,0.14)" strokeWidth="1" />
            <circle cx={300} cy={170} r={44} fill="none" stroke="rgba(255,255,255,0.14)" strokeWidth="1" />
            <circle cx={300} cy={170} r={2} fill="rgba(255,255,255,0.28)" />
            <rect x={20} y={84} width={92} height={172} fill="none" stroke="rgba(255,255,255,0.14)" strokeWidth="1" />
            <rect x={20} y={128} width={32} height={84} fill="none" stroke="rgba(255,255,255,0.12)" strokeWidth="1" />
            <rect x={488} y={84} width={92} height={172} fill="none" stroke="rgba(255,255,255,0.14)" strokeWidth="1" />
            <rect x={548} y={128} width={32} height={84} fill="none" stroke="rgba(255,255,255,0.12)" strokeWidth="1" />

            <text x={36} y={36} fontSize="10" fill="#F59E0B" opacity="0.65" fontFamily="JetBrains Mono, monospace">
              ← {match.away_short}
            </text>
            <text x={564} y={36} textAnchor="end" fontSize="10" fill="#10B981" opacity="0.65" fontFamily="JetBrains Mono, monospace">
              {match.home_short} →
            </text>

            {shots.map((sh) => {
              const cx = 20 + (sh.x / 100) * 560;
              const cy = 16 + (sh.y / 100) * 308;
              const r = Math.max(5.5, Math.min(18, 4.5 + Math.sqrt(sh.xg) * 16));
              const color = sh.team === "home" ? "#10B981" : "#F59E0B";
              const isGoal = sh.outcome === "goal";
              const isSel = selectedShot?.id === sh.id;
              return (
                <g
                  key={sh.id}
                  onClick={(ev) => {
                    ev.stopPropagation();
                    setSelectedShotId(sh.id);
                  }}
                  className="cursor-pointer"
                >
                  {isGoal && <circle cx={cx} cy={cy} r={r + 4} fill={color} opacity={0.2} />}
                  <circle
                    cx={cx}
                    cy={cy}
                    r={r}
                    fill={isGoal ? color : "rgba(9,10,12,0.75)"}
                    stroke={isSel ? "#F5F6F8" : color}
                    strokeWidth={isSel ? 2.2 : isGoal ? 1.8 : 1.4}
                  />
                  {isGoal && (
                    <text
                      x={cx}
                      y={cy + 3.5}
                      textAnchor="middle"
                      fontSize="9"
                      fill="#090A0C"
                      fontWeight="700"
                    >
                      G
                    </text>
                  )}
                </g>
              );
            })}

            {tapLoggerEnabled && (
              <g>
                <circle
                  cx={20 + (tapCoord.x / 100) * 560}
                  cy={16 + (tapCoord.y / 100) * 308}
                  r={12}
                  fill="rgba(245,246,248,0.12)"
                  stroke="#F5F6F8"
                  strokeDasharray="3 2"
                  strokeWidth={1.6}
                />
                <circle
                  cx={20 + (tapCoord.x / 100) * 560}
                  cy={16 + (tapCoord.y / 100) * 308}
                  r={3}
                  fill="#10B981"
                />
              </g>
            )}
          </svg>
        </div>

        {/* Tap-on-pitch logger controls */}
        <AnimatePresence initial={false}>
          {tapLoggerEnabled && (
            <motion.div
              id="tap-shot-logger-controls"
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
              className="overflow-hidden"
            >
              <div className="py-4 hairline-t hairline-b space-y-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2 font-mono">
                  <span className="text-[#9CA3AF]">
                    ({tapCoord.x.toFixed(1)}, {tapCoord.y.toFixed(1)}) · {Number(liveGeo.distance_m.toFixed(1))}m ·{" "}
                    {liveGeo.goal_angle_deg}°
                  </span>
                  <span className="text-emerald-400 font-medium">
                    Geometric xG = <AnimatedNumber value={liveGeo.xg} decimals={3} />
                  </span>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  <select
                    value={shotSide}
                    onChange={(e) => {
                      const next = e.target.value as TeamSide;
                      setShotSide(next);
                      setTapCoord({ x: next === "home" ? 89.5 : 10.5, y: 50 });
                    }}
                    className="rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8]"
                  >
                    <option value="home">{match.home_team}</option>
                    <option value="away">{match.away_team}</option>
                  </select>

                  <input
                    type="text"
                    value={shooterName}
                    onChange={(e) => setShooterName(e.target.value)}
                    list="active-roster-shooters"
                    placeholder={lang === "vi" ? "Cầu thủ sút..." : "Shooter..."}
                    className="rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78]"
                  />
                  <datalist id="active-roster-shooters">
                    {sideRoster.map((p) => (
                      <option key={p.player_id} value={p.name} />
                    ))}
                  </datalist>

                  <select
                    id="tap-shot-outcome-select"
                    value={shotOutcome}
                    onChange={(e) => setShotOutcome(e.target.value as ShotOutcome)}
                    className="rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8]"
                  >
                    <option value="saved">{lang === "vi" ? "Cản phá (SoT)" : "Saved (SoT)"}</option>
                    <option value="goal">{lang === "vi" ? "Bàn thắng" : "Goal"}</option>
                    <option value="blocked">{lang === "vi" ? "Bị chắn" : "Blocked"}</option>
                    <option value="off_target">{lang === "vi" ? "Ra ngoài" : "Off Target"}</option>
                  </select>

                  <button
                    type="button"
                    id="commit-tap-shot-btn"
                    disabled={saving}
                    onClick={() => void handleCommitTappedShot()}
                    className="rounded-full px-4 py-2 btn-editorial-primary disabled:opacity-40"
                  >
                    {lang === "vi" ? "Ghi cú sút" : "Log Shot"}
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-4 text-[11px] text-[#9CA3AF]">
                  {[
                    { lbl: lang === "vi" ? "Đánh đầu" : "Header", chk: isHeader, set: setIsHeader },
                    { lbl: lang === "vi" ? "Cố định" : "Set Piece", chk: isSetPiece, set: setIsSetPiece },
                    { lbl: lang === "vi" ? "Bị áp sát" : "Under Pressure", chk: underPressure, set: setUnderPressure },
                    { lbl: "Penalty (11m)", chk: isPenalty, set: setIsPenalty },
                  ].map((opt) => (
                    <label key={opt.lbl} className="inline-flex items-center gap-1.5 cursor-pointer hover:text-white">
                      <input
                        type="checkbox"
                        checked={opt.chk}
                        onChange={(e) => opt.set(e.target.checked)}
                        className="accent-emerald-500"
                      />
                      <span>{opt.lbl}</span>
                    </label>
                  ))}
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Selected Shot Inspector */}
        <AnimatePresence initial={false}>
          {selectedShot && (
            <motion.div
              key={selectedShot.id}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.18, ease: EASE_EDITORIAL }}
              className="pt-3 hairline-t flex flex-wrap items-center justify-between gap-2 text-xs"
            >
              <div className="font-medium text-[#F5F6F8]">
                {eventMinuteLabel(selectedShot.id, selectedShot.minute, match.total_minutes)} · {selectedShot.player}{" "}
                <span className="text-[#646B78]">
                  ({selectedShot.team === "home" ? match.home_short : match.away_short})
                </span>
              </div>
              <div className="font-mono tabular-nums text-[#9CA3AF] flex flex-wrap items-center gap-3">
                <span>
                  xG <strong className="text-emerald-400 font-medium">{selectedShot.xg.toFixed(2)}</strong>
                </span>
                {selectedShot.wpa_swing !== undefined && selectedShot.wpa_swing !== 0 && (
                  <span>
                    WPA{" "}
                    <strong className={selectedShot.wpa_swing >= 0 ? "text-emerald-400" : "text-rose-400"}>
                      {formatSignedDelta(selectedShot.wpa_swing)}
                    </strong>
                  </span>
                )}
                <span className="uppercase text-[10px] text-[#646B78]">
                  {selectedShot.outcome} · {selectedShot.xg_source}
                </span>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </section>

      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              Gamma-Poisson Posterior Shrinkage
            </p>
            <h2 className="text-base font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
              {lang === "vi" ? "Cập nhật Bayesian trực tiếp" : "Empirical-Bayes Live Stats"}
            </h2>
            <p className="text-xs text-[#9CA3AF] mt-1">
              {lang === "vi" ? bayesian.signal_summary_vi : bayesian.signal_summary_en}
            </p>
          </div>
          {saving && (
            <span className="inline-flex items-center gap-1.5 text-[11px] font-mono text-emerald-400">
              <RefreshCw className="w-3 h-3 animate-spin" />
              Syncing
            </span>
          )}
        </div>

        {/* Posterior summary (pro metrics only) */}
        {showProMetrics && (
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 py-4 hairline-t hairline-b text-xs font-mono tabular-nums">
            <div>
              <div className="text-[#646B78] font-sans text-[10px] uppercase tracking-wider">
                {match.home_short} λ Prior → Posterior
              </div>
              <div className="text-sm font-medium text-emerald-400 mt-1">
                {bayesian.lambda_home_prior.toFixed(2)} → {bayesian.lambda_home_posterior.toFixed(2)}{" "}
                <span className="text-xs text-[#9CA3AF]">(×{bayesian.multiplier_home.toFixed(2)})</span>
              </div>
            </div>
            <div>
              <div className="text-[#646B78] font-sans text-[10px] uppercase tracking-wider">
                {lang === "vi" ? "Trọng số trực tiếp" : "Live Evidence Weight"}
              </div>
              <div className="text-sm font-medium text-[#F5F6F8] mt-1">
                {(bayesian.live_weight * 100).toFixed(1)}%
              </div>
            </div>
            <div>
              <div className="text-[#646B78] font-sans text-[10px] uppercase tracking-wider">
                {match.away_short} λ Prior → Posterior
              </div>
              <div className="text-sm font-medium text-amber-400 mt-1">
                {bayesian.lambda_away_prior.toFixed(2)} → {bayesian.lambda_away_posterior.toFixed(2)}{" "}
                <span className="text-xs text-[#9CA3AF]">(×{bayesian.multiplier_away.toFixed(2)})</span>
              </div>
            </div>
          </div>
        )}

        {/* Stat adjuster rows */}
        <div className="space-y-3.5 text-xs">
          {[
            { label: lang === "vi" ? "Bàn thắng kỳ vọng (xG)" : "Live Expected Goals (xG)", hKey: "home_xg" as const, aKey: "away_xg" as const, step: 0.25, max: 10, fmt: (v: number) => (xgKnown(draftStats, match.state) ? v.toFixed(2) : "—") },
            { label: lang === "vi" ? "Sút trúng đích" : "Shots on Target", hKey: "home_sot" as const, aKey: "away_sot" as const, step: 1, max: 30, fmt: (v: number) => String(Math.round(v)) },
            { label: lang === "vi" ? "Tổng số cú sút" : "Total Shots", hKey: "home_shots" as const, aKey: "away_shots" as const, step: 1, max: 40, fmt: (v: number) => String(Math.round(v)) },
            { label: lang === "vi" ? "Kiểm soát bóng" : "Possession", hKey: "home_possession" as const, aKey: "away_possession" as const, step: 1, max: 100, fmt: (v: number) => `${Math.round(v)}%` },
          ].map((row) => {
            const hVal = Number(draftStats[row.hKey]);
            const aVal = Number(draftStats[row.aKey]);
            // nothing on either side (or no xG from the feed): an empty bar
            const sum = hVal + aVal;
            const hPct = sum > 0 ? (hVal / sum) * 100 : 0;
            const aPct = sum > 0 ? 100 - hPct : 0;
            return (
              <div key={row.hKey} className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="inline-flex items-center gap-1.5 font-mono tabular-nums">
                    {editable && (
<button
                      type="button"
                      id={`dec-${row.hKey}`}
                      onClick={() => adjustStat(row.hKey, -row.step, 0, row.max)}
                      className="w-5 h-5 rounded-full btn-editorial-ghost flex items-center justify-center"
                    >
                      <Minus className="w-2.5 h-2.5" />
                    </button>
)}
                    <span className="font-medium text-emerald-400 w-10 text-center">
                      {row.fmt(hVal)}
                    </span>
                    {editable && (
<button
                      type="button"
                      id={`inc-${row.hKey}`}
                      onClick={() => adjustStat(row.hKey, row.step, 0, row.max)}
                      className="w-5 h-5 rounded-full btn-editorial-ghost flex items-center justify-center"
                    >
                      <Plus className="w-2.5 h-2.5" />
                    </button>
)}
                  </div>

                  <span className="text-[#9CA3AF] text-center">{row.label}</span>

                  <div className="inline-flex items-center gap-1.5 font-mono tabular-nums">
                    {editable && (
<button
                      type="button"
                      onClick={() =>
                        adjustStat(
                          row.hKey === "home_possession" ? "home_possession" : row.aKey,
                          row.hKey === "home_possession" ? row.step : -row.step,
                          0,
                          row.max
                        )
                      }
                      className="w-5 h-5 rounded-full btn-editorial-ghost flex items-center justify-center"
                    >
                      <Minus className="w-2.5 h-2.5" />
                    </button>
)}
                    <span className="font-medium text-amber-400 w-10 text-center">
                      {row.fmt(aVal)}
                    </span>
                    {editable && (
<button
                      type="button"
                      onClick={() =>
                        adjustStat(
                          row.hKey === "home_possession" ? "home_possession" : row.aKey,
                          row.hKey === "home_possession" ? -row.step : row.step,
                          0,
                          row.max
                        )
                      }
                      className="w-5 h-5 rounded-full btn-editorial-ghost flex items-center justify-center"
                    >
                      <Plus className="w-2.5 h-2.5" />
                    </button>
)}
                  </div>
                </div>
                <div className="w-full h-[3px] rounded-full bg-white/[0.06] overflow-hidden flex gap-[2px]">
                  <motion.div className="h-full bg-emerald-400" animate={{ width: `${hPct}%` }} transition={SPRING_SNAPPY} />
                  <motion.div className="h-full bg-amber-400" animate={{ width: `${aPct}%` }} transition={SPRING_SNAPPY} />
                </div>
              </div>
            );
          })}
        </div>
      </section>

      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              Exact Counterfactual Win-Probability Added
            </p>
            <h2 className="text-base font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
              {lang === "vi" ? "Bảng xếp hạng WPA cầu thủ" : "Player WPA Leaderboard"}
            </h2>
          </div>
          {mvp && (
            <span className="font-mono text-xs text-emerald-400">
              MVP {mvp.player} ({formatSignedDelta(mvp.total_wpa)})
            </span>
          )}
        </div>

        <div className="divide-y divide-white/[0.06] text-xs">
          {wpa_leaderboard.length === 0 ? (
            <p className="py-4 text-[#646B78]">
              {lang === "vi"
                ? "Chưa có sự kiện dứt điểm hoặc bàn thắng nào được ghi nhận."
                : "No shots or key events recorded yet."}
            </p>
          ) : (
            wpa_leaderboard.map((p, idx) => (
              <div
                key={`${p.player}-${p.team}`}
                className="py-3 flex flex-wrap items-center justify-between gap-2"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <span className="font-mono text-[10px] text-[#646B78] w-4">0{idx + 1}</span>
                  <span
                    className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                      p.team === "home" ? "bg-emerald-400" : "bg-amber-400"
                    }`}
                  />
                  <div className="min-w-0">
                    <div className="font-medium text-[#F5F6F8] truncate">{p.player}</div>
                    <div className="text-[11px] text-[#646B78] truncate">
                      {lang === "vi" ? p.peak_moment_vi : p.peak_moment_en}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-4 font-mono tabular-nums shrink-0">
                  <span className="text-[#9CA3AF] text-[11px]">
                    {[
                      p.goals > 0 && `${p.goals}G`,
                      p.red_cards > 0 && `${p.red_cards}RC`,
                      // a player's shots are only known when the feed lists single shots
                      analytics.shots.length > 0 && `${p.shots}sh · ${p.xg.toFixed(2)} xG`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                  <span
                    className={`font-medium ${
                      p.total_wpa >= 0 ? "text-emerald-400" : "text-rose-400"
                    }`}
                  >
                    {formatSignedDelta(p.total_wpa)} WPA
                  </span>
                </div>
              </div>
            ))
          )}
        </div>
      </section>
    </div>
  );
}
