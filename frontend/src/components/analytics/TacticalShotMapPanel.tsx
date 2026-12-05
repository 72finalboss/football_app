"use client";

import React, { useEffect, useState } from "react";
import { Award, Crosshair, Minus, Plus, RefreshCw, Zap } from "lucide-react";
import { postLiveTacticalStats } from "@/lib/apiClient";
import { formatMinuteDisplay, formatSignedDelta } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  LiveTacticalStats,
  MatchAnalyticsResponse,
  MatchSummary,
  ShotEvent,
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
  const setFullState = useMatchStore((s) => s.setFullState);

  const [selectedShot, setSelectedShot] = useState<ShotEvent | null>(null);
  const [draftStats, setDraftStats] = useState<LiveTacticalStats>(analytics.live_stats);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setDraftStats(analytics.live_stats);
  }, [analytics.live_stats]);

  const applyLiveStats = async (next: LiveTacticalStats) => {
    setDraftStats(next);
    setSaving(true);
    try {
      const updated = await postLiveTacticalStats(match.match_id, next);
      if (updated) {
        setFullState(updated);
      }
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

  return (
    <div className="space-y-4">
      {/* 1. Interactive SVG Football Pitch xG Shot-Map */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
              <Crosshair className="w-4 h-4 text-emerald-400" />
              <span>
                {lang === "vi"
                  ? "Bản Đồ Dứt Điểm xG Trực Tiếp (Pitch Shot-Map)"
                  : "Interactive Pitch xG Shot-Map"}
              </span>
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {lang === "vi"
                ? `${match.home_team} tấn công sang phải → · ${match.away_team} tấn công sang trái ← · Kích thước vòng tròn tỉ lệ thuận với xG`
                : `${match.home_team} attacks right → · ${match.away_team} attacks left ← · Circle radius scales with shot xG`}
            </p>
          </div>
          <div className="flex items-center gap-3 text-[11px] font-mono">
            <span className="inline-flex items-center gap-1 text-emerald-400">
              <span className="w-2.5 h-2.5 rounded-full bg-emerald-400 inline-block" />
              Goal ({match.home_short})
            </span>
            <span className="inline-flex items-center gap-1 text-orange-400">
              <span className="w-2.5 h-2.5 rounded-full bg-orange-400 inline-block" />
              Goal ({match.away_short})
            </span>
            <span className="inline-flex items-center gap-1 text-slate-400">
              <span className="w-2.5 h-2.5 rounded-full border border-slate-300 inline-block" />
              Saved / Miss
            </span>
          </div>
        </div>

        <div className="w-full overflow-x-auto">
          <svg
            id="pitch-xg-shotmap-svg"
            viewBox="0 0 600 340"
            className="w-full h-auto min-w-[320px] rounded-xl border border-slate-800 bg-[#0A1622]"
          >
            {/* Subtle Pitch Stripes */}
            {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((k) => (
              <rect
                key={k}
                x={20 + k * 56}
                y={16}
                width={56}
                height={308}
                fill={k % 2 === 0 ? "rgba(16,185,129,0.035)" : "transparent"}
              />
            ))}
            {/* Outer Pitch Boundary */}
            <rect
              x={20}
              y={16}
              width={560}
              height={308}
              fill="none"
              stroke="rgba(148,163,184,0.28)"
              strokeWidth="1.5"
            />
            {/* Halfway Line & Center Circle */}
            <line x1={300} y1={16} x2={300} y2={324} stroke="rgba(148,163,184,0.25)" strokeWidth="1.2" />
            <circle cx={300} cy={170} r={44} fill="none" stroke="rgba(148,163,184,0.25)" strokeWidth="1.2" />
            <circle cx={300} cy={170} r={2.5} fill="rgba(148,163,184,0.4)" />
            {/* Left Penalty Box (Home defends / Away attacks) */}
            <rect x={20} y={84} width={92} height={172} fill="none" stroke="rgba(148,163,184,0.25)" strokeWidth="1.2" />
            <rect x={20} y={128} width={32} height={84} fill="none" stroke="rgba(148,163,184,0.22)" strokeWidth="1.1" />
            {/* Right Penalty Box (Away defends / Home attacks) */}
            <rect x={488} y={84} width={92} height={172} fill="none" stroke="rgba(148,163,184,0.25)" strokeWidth="1.2" />
            <rect x={548} y={128} width={32} height={84} fill="none" stroke="rgba(148,163,184,0.22)" strokeWidth="1.1" />

            {/* Team Attack Direction Watermarks */}
            <text x={42} y={36} fontSize="11" fill="#F97316" opacity="0.65" fontWeight="700">
              ← {match.away_short} ATTACK
            </text>
            <text x={558} y={36} textAnchor="end" fontSize="11" fill="#10B981" opacity="0.65" fontWeight="700">
              {match.home_short} ATTACK →
            </text>

            {/* Plotted Shots */}
            {shots.map((sh) => {
              const cx = 20 + (sh.x / 100) * 560;
              const cy = 16 + (sh.y / 100) * 308;
              const r = Math.max(5.5, Math.min(18, 4.5 + Math.sqrt(sh.xg) * 16));
              const color = sh.team === "home" ? "#10B981" : "#F97316";
              const isGoal = sh.outcome === "goal";
              const isSel = selectedShot?.id === sh.id;
              return (
                <g
                  key={sh.id}
                  onClick={() => setSelectedShot(sh)}
                  className="cursor-pointer"
                >
                  {isGoal && (
                    <circle cx={cx} cy={cy} r={r + 4} fill={color} opacity={0.22} />
                  )}
                  <circle
                    cx={cx}
                    cy={cy}
                    r={r}
                    fill={isGoal ? color : "rgba(15,23,42,0.7)"}
                    stroke={isSel ? "#FFFFFF" : color}
                    strokeWidth={isSel ? 2.5 : isGoal ? 2 : 1.7}
                  />
                  {isGoal && (
                    <text
                      x={cx}
                      y={cy + 3.5}
                      textAnchor="middle"
                      fontSize="9"
                      fill="#070B12"
                      fontWeight="800"
                    >
                      G
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        </div>

        {selectedShot && (
          <div className="rounded-xl px-3.5 py-2.5 surface-subtle flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="font-semibold text-white">
              {formatMinuteDisplay(selectedShot.minute)} · {selectedShot.player} (
              {selectedShot.team === "home" ? match.home_short : match.away_short})
            </div>
            <div className="font-mono tabular-nums text-slate-300 flex items-center gap-3">
              <span>
                xG: <strong className="text-emerald-400">{selectedShot.xg.toFixed(2)}</strong>
              </span>
              <span className="uppercase px-2 py-0.5 rounded bg-slate-800 text-[10px]">
                {selectedShot.outcome}
              </span>
            </div>
          </div>
        )}
      </section>

      {/* 2. Empirical-Bayes Live Tactical Stats Updater */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Zap className="w-4 h-4 text-amber-400" />
              <span>
                {lang === "vi"
                  ? "Cập Nhật Bayesian Theo Chỉ Số Trực Tiếp (Live Telemetry)"
                  : "Empirical-Bayes Live Stats Engine"}
              </span>
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {lang === "vi" ? bayesian.signal_summary_vi : bayesian.signal_summary_en}
            </p>
          </div>
          {saving && (
            <span className="inline-flex items-center gap-1 text-xs text-emerald-400">
              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
              Syncing...
            </span>
          )}
        </div>

        {/* Prior -> Posterior Lambda Shift Banner */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs font-mono tabular-nums">
          <div className="rounded-xl p-3 surface-subtle">
            <div className="text-slate-400 font-sans text-[11px]">
              {match.home_short} λ Prior → Posterior
            </div>
            <div className="text-sm font-bold text-emerald-400 mt-0.5">
              {bayesian.lambda_home_prior.toFixed(2)} → {bayesian.lambda_home_posterior.toFixed(2)}{" "}
              <span className="text-xs text-slate-300">
                (×{bayesian.multiplier_home.toFixed(2)})
              </span>
            </div>
          </div>
          <div className="rounded-xl p-3 surface-subtle">
            <div className="text-slate-400 font-sans text-[11px]">
              {lang === "vi" ? "Trọng số dữ liệu trực tiếp" : "Live Evidence Weight"}
            </div>
            <div className="text-sm font-bold text-amber-300 mt-0.5">
              {(bayesian.live_weight * 100).toFixed(1)}%{" "}
              <span className="text-xs text-slate-400 font-sans">Bayes shrinkage</span>
            </div>
          </div>
          <div className="rounded-xl p-3 surface-subtle">
            <div className="text-slate-400 font-sans text-[11px]">
              {match.away_short} λ Prior → Posterior
            </div>
            <div className="text-sm font-bold text-orange-400 mt-0.5">
              {bayesian.lambda_away_prior.toFixed(2)} → {bayesian.lambda_away_posterior.toFixed(2)}{" "}
              <span className="text-xs text-slate-300">
                (×{bayesian.multiplier_away.toFixed(2)})
              </span>
            </div>
          </div>
        </div>

        {/* Interactive Live Stats Comparison Bars + Live Adjusters */}
        <div className="space-y-3 text-xs">
          {[
            {
              label: lang === "vi" ? "Bàn thắng kỳ vọng (Live xG)" : "Live Expected Goals (xG)",
              hKey: "home_xg" as const,
              aKey: "away_xg" as const,
              step: 0.25,
              max: 10,
              fmt: (v: number) => v.toFixed(2),
            },
            {
              label: lang === "vi" ? "Sút trúng đích (Shots on Target)" : "Shots on Target",
              hKey: "home_sot" as const,
              aKey: "away_sot" as const,
              step: 1,
              max: 30,
              fmt: (v: number) => String(Math.round(v)),
            },
            {
              label: lang === "vi" ? "Cơ hội rõ rệt (Big Chances)" : "Big Chances",
              hKey: "home_big_chances" as const,
              aKey: "away_big_chances" as const,
              step: 1,
              max: 15,
              fmt: (v: number) => String(Math.round(v)),
            },
            {
              label: lang === "vi" ? "Kiểm soát bóng (%)" : "Possession (%)",
              hKey: "home_possession" as const,
              aKey: "away_possession" as const,
              step: 3,
              max: 90,
              fmt: (v: number) => `${Math.round(v)}%`,
            },
            {
              label: lang === "vi" ? "Tấn công nguy hiểm" : "Dangerous Attacks",
              hKey: "home_dangerous_attacks" as const,
              aKey: "away_dangerous_attacks" as const,
              step: 5,
              max: 200,
              fmt: (v: number) => String(Math.round(v)),
            },
          ].map((row) => {
            const hVal = Number(draftStats[row.hKey]);
            const aVal = Number(draftStats[row.aKey]);
            const sum = Math.max(0.01, hVal + aVal);
            const hPct = (hVal / sum) * 100;
            return (
              <div key={row.hKey} className="space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <div className="inline-flex items-center gap-1.5 font-mono tabular-nums">
                    <button
                      type="button"
                      id={`dec-${row.hKey}`}
                      onClick={() => adjustStat(row.hKey, -row.step, 0, row.max)}
                      className="w-5 h-5 rounded bg-slate-800 hover:bg-slate-700 flex items-center justify-center text-slate-300"
                    >
                      <Minus className="w-3 h-3" />
                    </button>
                    <span className="font-bold text-emerald-400 w-10 text-center">
                      {row.fmt(hVal)}
                    </span>
                    <button
                      type="button"
                      id={`inc-${row.hKey}`}
                      onClick={() => adjustStat(row.hKey, row.step, 0, row.max)}
                      className="w-5 h-5 rounded bg-slate-800 hover:bg-slate-700 flex items-center justify-center text-emerald-300"
                    >
                      <Plus className="w-3 h-3" />
                    </button>
                  </div>

                  <span className="text-slate-300 font-medium text-center">
                    {row.label}
                  </span>

                  <div className="inline-flex items-center gap-1.5 font-mono tabular-nums">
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
                      className="w-5 h-5 rounded bg-slate-800 hover:bg-slate-700 flex items-center justify-center text-slate-300"
                    >
                      <Minus className="w-3 h-3" />
                    </button>
                    <span className="font-bold text-orange-400 w-10 text-center">
                      {row.fmt(aVal)}
                    </span>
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
                      className="w-5 h-5 rounded bg-slate-800 hover:bg-slate-700 flex items-center justify-center text-orange-300"
                    >
                      <Plus className="w-3 h-3" />
                    </button>
                  </div>
                </div>
                <div className="w-full h-1.5 rounded-full bg-slate-900 overflow-hidden flex">
                  <div className="h-full bg-emerald-500 transition-all" style={{ width: `${hPct}%` }} />
                  <div className="h-full bg-orange-500 transition-all" style={{ width: `${100 - hPct}%` }} />
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* 3. Player Win-Probability Added (WPA) Leaderboard */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-bold text-white flex items-center gap-2">
            <Award className="w-4 h-4 text-amber-400" />
            <span>
              {lang === "vi"
                ? "Bảng Xếp Hạng WPA Cầu Thủ (Win-Probability Added)"
                : "Player Win-Probability Added (WPA) Leaderboard"}
            </span>
          </h2>
          {mvp && (
            <span className="px-2.5 py-1 rounded-lg bg-amber-500/15 border border-amber-500/35 text-xs font-semibold text-amber-300">
              🏆 MVP: {mvp.player} ({formatSignedDelta(mvp.total_wpa)})
            </span>
          )}
        </div>

        <div className="space-y-1.5 text-xs">
          {wpa_leaderboard.length === 0 ? (
            <p className="text-slate-400">
              {lang === "vi"
                ? "Chưa có sự kiện dứt điểm hoặc bàn thắng nào được ghi nhận."
                : "No shots or key events recorded yet."}
            </p>
          ) : (
            wpa_leaderboard.map((p, idx) => (
              <div
                key={`${p.player}-${p.team}`}
                className="rounded-xl px-3 py-2 surface-subtle flex flex-wrap items-center justify-between gap-2"
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <span className="font-mono font-bold text-slate-500 w-4">#{idx + 1}</span>
                  <span
                    className={`w-2 h-2 rounded-full shrink-0 ${
                      p.team === "home" ? "bg-emerald-400" : "bg-orange-400"
                    }`}
                  />
                  <div className="min-w-0">
                    <div className="font-semibold text-white truncate">{p.player}</div>
                    <div className="text-[11px] text-slate-400 truncate">
                      {lang === "vi" ? p.peak_moment_vi : p.peak_moment_en}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-3 font-mono tabular-nums shrink-0">
                  <span className="text-slate-400 text-[11px]">
                    {p.goals > 0 ? `⚽×${p.goals} ` : ""}
                    {p.red_cards > 0 ? `🟥×${p.red_cards} ` : ""}
                    xG {p.xg.toFixed(2)}
                  </span>
                  <span
                    className={`font-bold px-2 py-0.5 rounded ${
                      p.total_wpa >= 0
                        ? "bg-emerald-500/15 text-emerald-400"
                        : "bg-red-500/15 text-red-400"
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
