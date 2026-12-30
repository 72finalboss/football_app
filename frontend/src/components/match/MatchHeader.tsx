"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowLeft,
  Award,
  BellRing,
  FlaskConical,
  MoreHorizontal,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Undo2,
} from "lucide-react";
import { ModelCalibrationModal } from "@/components/analytics/ModelCalibrationModal";
import { MatchCardExporter } from "@/components/match/MatchCardExporter";
import {
  AnimatedNumber,
  LivePulseWave,
  SPRING_SNAPPY,
  ScoreDigit,
} from "@/components/motion/MotionPrimitives";
import type { DeviceMatchInfo } from "@/hooks/useMatchSource";
import { addMatchEvent, openSandbox, rollbackVar, type PlaybackAction } from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import { matchHref } from "@/lib/matchHref";
import { isWeakPrior, priorTagText, priorTagTitle } from "@/lib/priorProvenance";
import { formatMinuteDisplay, formatPct, matchMinuteText } from "@/lib/probabilityFormatters";
import { xgKnown } from "@/lib/xg";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  AlertRuleResponse,
  EventType,
  MatchAnalyticsResponse,
  MatchFullStateResponse,
  TeamSide,
} from "@/types/match";

interface MatchHeaderProps {
  data: MatchFullStateResponse;
  analytics: MatchAnalyticsResponse | null;
  alerts: AlertRuleResponse[];
  connected: boolean;
  /** a match played on this device (a replay, custom match or sandbox); null for a server match (read-only) */
  device: DeviceMatchInfo | null;
  /** playback for a match played on this device; null for a server match */
  onControl: ((action: PlaybackAction, opts?: { minute?: number; speed?: number }) => Promise<void>) | null;
  onJumpToAlerts?: () => void;
}

export function MatchHeader({
  data,
  analytics,
  alerts,
  connected,
  device,
  onControl,
  onJumpToAlerts,
}: MatchHeaderProps) {
  const router = useRouter();
  const lang = useMatchStore((s) => s.lang);
  const setLang = useMatchStore((s) => s.setLang);
  const showProMetrics = useMatchStore((s) => s.showProMetrics);
  const setShowProMetrics = useMatchStore((s) => s.setShowProMetrics);
  const scrubbedMinute = useMatchStore((s) => s.scrubbedMinute);
  const scrubbedQuery = useMatchStore((s) => s.scrubbedQuery);
  const setScrubbedMinute = useMatchStore((s) => s.setScrubbedMinute);
  const setFullState = useMatchStore((s) => s.setFullState);

  const [calibrationOpen, setCalibrationOpen] = useState(false);
  const [sandboxBusy, setSandboxBusy] = useState(false);
  const [sandboxError, setSandboxError] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [pulseState, setPulseState] = useState<{ key: number; tone: "emerald" | "amber" | "rose" } | null>(
    null
  );
  const prevScoreRef = useRef<string>("");
  const menuRef = useRef<HTMLDivElement | null>(null);

  const copy = t(lang);
  const { match, current_query } = data;
  const activeQuery = scrubbedQuery ?? current_query;
  const displayMin = scrubbedMinute ?? match.current_minute;
  const probs = activeQuery.probabilities;
  const st = activeQuery.state;
  const bestScore =
    activeQuery.scoreline_prediction?.most_likely_score ?? activeQuery.top_exact_scores[0];

  const isPlaying = match.status === "live";
  const triggeredAlertsCount = alerts.filter((a) => a.triggered).length;
  // the threat, qualification and xG figures are the match's now: not shown beside an earlier minute's score
  const atNow = scrubbedMinute === null;
  const tension10m = analytics?.goal_threat.next_10m ?? match.radar.late_goal_tension_10m;
  const ko = analytics?.knockout;

  // Pulse when score or red cards change
  useEffect(() => {
    const sig = `${st.home_goals}-${st.away_goals}-${st.home_reds}-${st.away_reds}`;
    if (prevScoreRef.current && prevScoreRef.current !== sig) {
      const [pH, pA, pHR, pAR] = prevScoreRef.current.split("-").map(Number);
      if (st.home_reds > pHR || st.away_reds > pAR) {
        setPulseState({ key: Date.now(), tone: "rose" });
      } else if (st.home_goals > pH) {
        setPulseState({ key: Date.now(), tone: "emerald" });
      } else if (st.away_goals > pA) {
        setPulseState({ key: Date.now(), tone: "amber" });
      }
    }
    prevScoreRef.current = sig;
  }, [st.home_goals, st.away_goals, st.home_reds, st.away_reds]);

  useEffect(() => {
    if (!menuOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [menuOpen]);

  const handleInjectEvent = async (type: EventType, team: TeamSide) => {
    // at the minute shown: the match goes there first when an earlier one is previewed
    if (scrubbedMinute !== null) await onControl?.("seek", { minute: scrubbedMinute });
    const updated = addMatchEvent(match.match_id, { minute: displayMin, type, team });
    if (updated) setFullState(updated);
  };

  const handleVarRollback = () => {
    setScrubbedMinute(null);
    const updated = rollbackVar(match.match_id, lang === "vi" ? "VAR hủy quyết định" : "VAR Disallowed / Overturned");
    if (updated) setFullState(updated);
  };

  // a private copy of this server match on this device, at the minute it is at now
  const handleOpenSandbox = async () => {
    if (sandboxBusy) return;
    setSandboxBusy(true);
    setSandboxError(null);
    try {
      const res = await openSandbox(match.match_id);
      if (res.data) router.push(matchHref(res.data));
      else setSandboxError(res.error ?? "");
    } finally {
      setSandboxBusy(false);
    }
  };

  return (
    <header className="space-y-6">
      <div className="flex items-center justify-between gap-3 py-3 hairline-b text-xs">
        <div className="flex items-center gap-3 min-w-0">
          <Link
            href="/"
            id="back-to-lobby-link"
            className="inline-flex items-center gap-1.5 text-[#9CA3AF] hover:text-[#F5F6F8] transition-colors shrink-0"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span className="font-medium">{lang === "vi" ? "Tất cả trận" : "Matches"}</span>
          </Link>

          <span className="text-white/15">/</span>

          <span className="text-[#9CA3AF] truncate">
            {lang === "vi" ? match.league_vi : match.league_en}
          </span>

          <span className="hidden sm:inline-flex items-center gap-1.5 font-mono text-[10px] text-[#646B78] shrink-0">
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                device || (connected && !match.feed_stale_seconds) ? "bg-emerald-400" : "bg-amber-400"
              }`}
            />
            <span>
              {device
                ? lang === "vi"
                  ? "TRÊN MÁY NÀY"
                  : "ON THIS DEVICE"
                : match.auto_polling_seconds
                ? match.feed_stale_seconds
                  ? lang === "vi"
                    ? "CHƯA CẬP NHẬT"
                    : "NOT UPDATED"
                  : `AUTO ${match.auto_polling_seconds}s`
                : match.status === "ft"
                ? lang === "vi"
                  ? "KẾT THÚC"
                  : "FINISHED"
                : connected
                ? "LIVE SYNC"
                : "SYNC"}
            </span>
          </span>

          {match.prior && (
            <span
              id="prior-source-tag"
              title={priorTagTitle(match.prior, lang)}
              className={`hidden sm:inline-flex items-center gap-1.5 px-1.5 py-0.5 rounded border font-mono text-[10px] min-w-0 ${
                isWeakPrior(match.prior)
                  ? "border-amber-400/30 bg-amber-500/10 text-amber-300"
                  : "border-white/[0.08] bg-white/[0.03] text-[#9CA3AF]"
              }`}
            >
              <span className="text-[#646B78] shrink-0">{lang === "vi" ? "TIỀN TRẬN" : "PRIOR"}</span>
              <span className="truncate">{priorTagText(match.prior, lang)}</span>
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <div
            className="relative inline-flex items-center rounded-full p-0.5 bg-white/[0.04] border border-white/[0.08]"
            role="group"
            aria-label="Metrics Detail Level"
          >
            {(
              [
                { val: false, id: "header-metrics-simple", lbl: copy.simpleMode },
                { val: true, id: "header-metrics-pro", lbl: copy.proMode },
              ] as const
            ).map((opt) => {
              const active = showProMetrics === opt.val;
              return (
                <button
                  key={opt.id}
                  type="button"
                  id={opt.id}
                  onClick={() => setShowProMetrics(opt.val)}
                  className={`relative z-10 px-2.5 py-1 rounded-full text-[11px] font-medium transition-colors ${
                    active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="header-metrics-pill"
                      transition={SPRING_SNAPPY}
                      className="absolute inset-0 -z-10 rounded-full bg-[#F5F6F8]"
                    />
                  )}
                  {opt.lbl}
                </button>
              );
            })}
          </div>

          <div
            className="relative inline-flex items-center rounded-full p-0.5 bg-white/[0.04] border border-white/[0.08]"
            role="group"
            aria-label="Language Switcher"
          >
            {(["vi", "en"] as const).map((code) => {
              const active = lang === code;
              return (
                <button
                  key={code}
                  type="button"
                  id={`header-lang-${code}`}
                  onClick={() => setLang(code)}
                  className={`relative z-10 px-2.5 py-1 rounded-full font-mono text-[11px] font-semibold transition-colors ${
                    active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="header-lang-pill"
                      transition={SPRING_SNAPPY}
                      className="absolute inset-0 -z-10 rounded-full bg-[#F5F6F8]"
                    />
                  )}
                  {code.toUpperCase()}
                </button>
              );
            })}
          </div>

          <div className="relative" ref={menuRef}>
            <button
              type="button"
              id="header-utilities-menu-btn"
              onClick={() => setMenuOpen((p) => !p)}
              aria-label="Match Tools"
              className="relative p-2 rounded-full btn-editorial-ghost"
            >
              <MoreHorizontal className="w-4 h-4" />
              {triggeredAlertsCount > 0 && (
                <span className="absolute -top-0.5 -right-0.5 w-2 h-2 rounded-full bg-amber-400" />
              )}
            </button>

            <AnimatePresence>
              {menuOpen && (
                <motion.div
                  initial={{ opacity: 0, y: 8, scale: 0.97 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 6, scale: 0.98 }}
                  transition={SPRING_SNAPPY}
                  className="absolute right-0 mt-2 w-60 rounded-2xl surface-elevated p-2 z-40 space-y-1"
                >
                  <button
                    type="button"
                    id="header-calibration-btn"
                    onClick={() => {
                      setMenuOpen(false);
                      setCalibrationOpen(true);
                    }}
                    className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs text-[#E5E7EB] hover:bg-white/[0.06] transition text-left font-medium"
                  >
                    <Award className="w-3.5 h-3.5 text-emerald-400" />
                    <span>{copy.calibrationBtn}</span>
                  </button>

                  <MatchCardExporter data={data} analytics={analytics} menuItem />

                  {onJumpToAlerts && (
                    <button
                      type="button"
                      id="header-alerts-btn"
                      onClick={() => {
                        setMenuOpen(false);
                        onJumpToAlerts();
                      }}
                      className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl text-xs text-[#E5E7EB] hover:bg-white/[0.06] transition text-left font-medium"
                    >
                      <span className="inline-flex items-center gap-2.5">
                        <BellRing className="w-3.5 h-3.5 text-amber-400" />
                        <span>{lang === "vi" ? "Cảnh báo HLV" : "Alerts"}</span>
                      </span>
                      {triggeredAlertsCount > 0 && (
                        <span className="font-mono text-[10px] text-amber-400">
                          {triggeredAlertsCount}
                        </span>
                      )}
                    </button>
                  )}
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>
      </div>

      <div className="space-y-6">
        <div className="grid grid-cols-12 items-center gap-2 sm:gap-6">
          <div className="col-span-4 text-left sm:text-right min-w-0">
            <div className="text-lg sm:text-2xl font-semibold tracking-tight text-[#F5F6F8] truncate">
              {match.home_team}
            </div>
            {(showProMetrics || st.home_reds > 0) && (
              <div className="mt-1 flex flex-wrap items-center sm:justify-end gap-2 text-xs font-mono tabular-nums text-[#9CA3AF]">
                {showProMetrics && (
                  <>
                    {atNow && (
                    <span>
                      xG {xgKnown(match.live_stats, match.state) ? <AnimatedNumber value={match.live_stats.home_xg} decimals={2} /> : "—"}
                    </span>
                    )}
                    {Math.abs(activeQuery.bayesian_multiplier_home - 1) >= 0.03 && (
                      <span className="text-emerald-400 text-[11px]">
                        ×{activeQuery.bayesian_multiplier_home.toFixed(2)}
                      </span>
                    )}
                  </>
                )}
                {st.home_reds > 0 && (
                  <span className="text-rose-400 font-semibold">RC ×{st.home_reds}</span>
                )}
              </div>
            )}
          </div>

          <div className="col-span-4 flex flex-col items-center justify-center text-center">
            <div className="flex items-center gap-2 font-mono text-xs tabular-nums text-[#9CA3AF] mb-1">
              <span className="inline-flex items-center gap-1.5 text-[#F5F6F8]">
                {isPlaying && <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />}
                {atNow ? matchMinuteText(match) : formatMinuteDisplay(displayMin, match.total_minutes)}
              </span>
              {scrubbedMinute !== null && (
                <span className="text-amber-400 font-sans text-[11px]">Scrub</span>
              )}
              {atNow && tension10m > 0.08 && (
                <span className="hidden sm:inline text-[#646B78]">
                  · 10&apos; <span className="text-amber-400">{formatPct(tension10m, 0)}</span>
                </span>
              )}
            </div>

            <div className="relative inline-flex items-center justify-center px-4 py-0.5">
              {pulseState && (
                <LivePulseWave triggerKey={pulseState.key} tone={pulseState.tone} />
              )}
              <div className="text-4xl sm:text-6xl font-mono font-light tracking-[-0.04em] tabular-nums text-[#F5F6F8] flex items-center gap-2 sm:gap-3">
                <ScoreDigit value={st.home_goals} />
                <span className="text-white/20 text-2xl sm:text-4xl">–</span>
                <ScoreDigit value={st.away_goals} />
              </div>
            </div>

            <div className="mt-2 flex flex-wrap items-center justify-center gap-x-3 gap-y-1 font-mono text-[11px] tabular-nums">
              {bestScore && (
                <span id="header-predicted-score-pill" className="text-[#9CA3AF]">
                  {lang === "vi" ? "FT #1" : "#1 FT"}{" "}
                  <strong className="text-[#F5F6F8] font-medium">
                    {bestScore.score.replace("-", "–")}
                  </strong>{" "}
                  <span className="text-emerald-400">
                    (<AnimatedNumber value={bestScore.probability * 100} decimals={1} suffix="%" />)
                  </span>
                </span>
              )}

              {atNow && ko?.enabled ? (
                <span className="text-[#9CA3AF]">
                  {ko.is_two_leg ? `Agg ${ko.aggregate_home}–${ko.aggregate_away} · ` : ""}
                  Qual {match.home_short}{" "}
                  <span className="text-[#F5F6F8]">{formatPct(ko.home_qualify_prob, 0)}</span>
                  {" / "}
                  {match.away_short}{" "}
                  <span className="text-[#F5F6F8]">{formatPct(ko.away_qualify_prob, 0)}</span>
                </span>
              ) : showProMetrics ? (
                <span className="text-[#646B78]">
                  Rem xG{" "}
                  <span className="text-emerald-400">{activeQuery.remaining_xg.home.toFixed(2)}</span>
                  –
                  <span className="text-amber-400">{activeQuery.remaining_xg.away.toFixed(2)}</span>
                </span>
              ) : null}
            </div>
          </div>

          <div className="col-span-4 text-right sm:text-left min-w-0">
            <div className="text-lg sm:text-2xl font-semibold tracking-tight text-[#F5F6F8] truncate">
              {match.away_team}
            </div>
            {(showProMetrics || st.away_reds > 0) && (
              <div className="mt-1 flex flex-wrap items-center justify-end sm:justify-start gap-2 text-xs font-mono tabular-nums text-[#9CA3AF]">
                {showProMetrics && (
                  <>
                    {atNow && (
                    <span>
                      xG {xgKnown(match.live_stats, match.state) ? <AnimatedNumber value={match.live_stats.away_xg} decimals={2} /> : "—"}
                    </span>
                    )}
                    {Math.abs(activeQuery.bayesian_multiplier_away - 1) >= 0.03 && (
                      <span className="text-amber-400 text-[11px]">
                        ×{activeQuery.bayesian_multiplier_away.toFixed(2)}
                      </span>
                    )}
                  </>
                )}
                {st.away_reds > 0 && (
                  <span className="text-rose-400 font-semibold">RC ×{st.away_reds}</span>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="space-y-2">
          <div className="grid grid-cols-3 text-xs font-mono tabular-nums">
            <div className="text-left">
              <span className="text-[#646B78] font-sans mr-2">{copy.homeWin}</span>
              <span className="text-sm font-medium text-emerald-400">
                <AnimatedNumber value={probs.home_win * 100} decimals={1} suffix="%" />
              </span>
            </div>
            <div className="text-center">
              <span className="text-[#646B78] font-sans mr-2">{copy.draw}</span>
              <span className="text-sm font-medium text-[#E5E7EB]">
                <AnimatedNumber value={probs.draw * 100} decimals={1} suffix="%" />
              </span>
            </div>
            <div className="text-right">
              <span className="text-[#646B78] font-sans mr-2">{copy.awayWin}</span>
              <span className="text-sm font-medium text-amber-400">
                <AnimatedNumber value={probs.away_win * 100} decimals={1} suffix="%" />
              </span>
            </div>
          </div>

          <div className="w-full h-[4px] rounded-full overflow-hidden flex bg-white/[0.06] gap-[2px]">
            <motion.div
              className="h-full bg-emerald-400 rounded-l-full"
              animate={{ width: `${(probs.home_win * 100).toFixed(2)}%` }}
              transition={SPRING_SNAPPY}
            />
            <motion.div
              className="h-full bg-white/35"
              animate={{ width: `${(probs.draw * 100).toFixed(2)}%` }}
              transition={SPRING_SNAPPY}
            />
            <motion.div
              className="h-full bg-amber-400 rounded-r-full"
              animate={{ width: `${(probs.away_win * 100).toFixed(2)}%` }}
              transition={SPRING_SNAPPY}
            />
          </div>
        </div>

        {device && (
          <div
            id="device-match-banner"
            className="px-3 py-2 rounded-xl border border-violet-400/25 bg-violet-500/[0.07] text-[11px] text-violet-200 flex flex-wrap items-center gap-x-3 gap-y-1"
          >
            <span className="font-mono text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-violet-400/20 text-violet-200 shrink-0">
              {device.kind === "sandbox" ? "Sandbox" : lang === "vi" ? "Trên máy này" : "On this device"}
            </span>
            <span className="min-w-0">
              {device.kind === "sandbox"
                ? lang === "vi"
                  ? `Bản sao riêng của trận thật lúc ${formatMinuteDisplay(device.origin?.minute ?? 0, match.total_minutes)}: mọi thay đổi chỉ có trên máy này, không ai khác thấy.`
                  : `Your private copy of the real match at ${formatMinuteDisplay(device.origin?.minute ?? 0, match.total_minutes)}: changes stay on this device and nobody else sees them.`
                : device.kind === "replay"
                ? lang === "vi"
                  ? "Phát lại trên máy này: tua, tốc độ và mọi thay đổi chỉ ảnh hưởng đến bạn."
                  : "Replay played on this device: seeking, speed and changes affect only you."
                : lang === "vi"
                ? "Trận tự tạo, lưu trên máy này: không ai khác thấy."
                : "Custom match kept on this device: nobody else sees it."}
              {device.unsaved &&
                (lang === "vi"
                  ? " Bộ nhớ máy đầy: thay đổi mới nhất sẽ mất khi đóng ứng dụng."
                  : " Device storage is full: the latest change is lost when the app closes.")}
            </span>
            {device.kind === "sandbox" && device.origin && (
              <Link
                href={matchHref(device.origin.matchId)}
                id="back-to-live-link"
                className="ml-auto shrink-0 text-violet-100 underline underline-offset-4 hover:text-white"
              >
                {lang === "vi" ? "Về trận trực tiếp" : "Back to live"}
              </Link>
            )}
          </div>
        )}

        {onControl ? (
        <div className="pt-3 hairline-t flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              id="playback-toggle-btn"
              onClick={() => void onControl(isPlaying ? "pause" : "play")}
              className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full font-medium transition ${
                isPlaying ? "btn-editorial-ghost text-[#F5F6F8]" : "btn-editorial-primary"
              }`}
            >
              {isPlaying ? (
                <>
                  <Pause className="w-3.5 h-3.5" />
                  <span>Pause</span>
                </>
              ) : (
                <>
                  <Play className="w-3.5 h-3.5" />
                  <span>Play</span>
                </>
              )}
            </button>

            <div className="inline-flex items-center rounded-full p-0.5 bg-white/[0.03] border border-white/[0.07]">
              {[1, 5, 10].map((spd) => {
                const active = Math.abs(match.playback_speed - spd) < 0.1;
                return (
                  <button
                    key={spd}
                    type="button"
                    id={`speed-${spd}x-btn`}
                    onClick={() => void onControl("speed", { speed: spd })}
                    className={`relative z-10 px-2.5 py-1 rounded-full font-mono text-[11px] transition-colors ${
                      active ? "text-[#090A0C] font-semibold" : "text-[#9CA3AF] hover:text-white"
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId="playback-speed-pill"
                        transition={SPRING_SNAPPY}
                        className="absolute inset-0 -z-10 rounded-full bg-[#F5F6F8]"
                      />
                    )}
                    {spd}x
                  </button>
                );
              })}
            </div>

            <button
              type="button"
              id="playback-reset-btn"
              onClick={() => void onControl("reset")}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full btn-editorial-ghost text-[11px]"
              title="Reset"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Reset</span>
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
            <button
              type="button"
              id="inject-home-goal-btn"
              onClick={() => void handleInjectEvent("goal", "home")}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full btn-editorial-ghost hover:text-emerald-400"
            >
              <Plus className="w-3 h-3 text-emerald-400" />
              <span>G {match.home_short}</span>
            </button>
            <button
              type="button"
              id="inject-away-goal-btn"
              onClick={() => void handleInjectEvent("goal", "away")}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full btn-editorial-ghost hover:text-amber-400"
            >
              <Plus className="w-3 h-3 text-amber-400" />
              <span>G {match.away_short}</span>
            </button>
            <button
              type="button"
              id="inject-home-red-btn"
              onClick={() => void handleInjectEvent("red_card", "home")}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full btn-editorial-ghost hover:text-rose-400"
            >
              <span className="w-1.5 h-2 rounded-[1px] bg-rose-500 inline-block" />
              <span>{match.home_short}</span>
            </button>
            <button
              type="button"
              id="inject-away-red-btn"
              onClick={() => void handleInjectEvent("red_card", "away")}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full btn-editorial-ghost hover:text-rose-400"
            >
              <span className="w-1.5 h-2 rounded-[1px] bg-rose-500 inline-block" />
              <span>{match.away_short}</span>
            </button>
            {match.var_rollback_depth > 0 && (
              <button
                type="button"
                id="var-rollback-btn"
                onClick={() => handleVarRollback()}
                title={
                  lang === "vi"
                    ? "Hoàn tác trạng thái trước sự kiện lớn gần nhất (khôi phục tỉ số, xG & momentum)"
                    : "Roll back latest major event (restores exact score, xG counter & momentum)"
                }
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full border border-sky-400/30 bg-sky-500/10 text-sky-300 hover:bg-sky-500/20 transition-colors"
              >
                <Undo2 className="w-3 h-3" />
                <span>VAR Undo ({match.var_rollback_depth})</span>
              </button>
            )}
          </div>
        </div>
        ) : (
          <div className="pt-3 hairline-t flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="text-[11px] text-[#9CA3AF]">
              {lang === "vi"
                ? "Trận thật, mọi người cùng xem: chỉ đọc. Mở bản sao riêng để thử Play, bàn thắng, thẻ đỏ…"
                : "A real match everyone watches: read-only. Open a private copy to try Play, goals, red cards…"}
              {sandboxError && <span className="block text-rose-300 mt-1">{sandboxError}</span>}
            </span>
            <button
              type="button"
              id="open-sandbox-btn"
              disabled={sandboxBusy}
              onClick={() => void handleOpenSandbox()}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full btn-editorial-primary font-medium disabled:opacity-50"
            >
              <FlaskConical className="w-3.5 h-3.5" />
              <span>{lang === "vi" ? "Mở trong Sandbox" : "Open in Sandbox"}</span>
            </button>
          </div>
        )}

        {(match.feed_note_vi || match.feed_note_en) && (
          <div
            id="feed-note"
            className={`mt-3 px-3 py-2 rounded-xl border text-[11px] flex items-center gap-2 ${
              match.feed_stale_seconds
                ? "border-amber-400/30 bg-amber-500/[0.08] text-amber-200"
                : "border-white/10 bg-white/[0.03] text-[#9CA3AF]"
            }`}
          >
            <span className="font-mono text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-white/10 shrink-0">
              {lang === "vi" ? "NGUỒN" : "FEED"}
            </span>
            <span className="truncate">{lang === "vi" ? match.feed_note_vi : match.feed_note_en}</span>
          </div>
        )}

        {(match.last_var_notice_vi || match.last_var_notice_en) && (
          <div
            id="var-rollback-notice"
            className="mt-3 px-3 py-2 rounded-xl border border-sky-400/25 bg-sky-500/[0.07] text-[11px] text-sky-200 flex items-center gap-2"
          >
            <span className="font-mono text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-sky-400/20 text-sky-300 shrink-0">
              VAR
            </span>
            <span className="truncate">
              {lang === "vi" ? match.last_var_notice_vi : match.last_var_notice_en}
            </span>
          </div>
        )}
      </div>

      <ModelCalibrationModal open={calibrationOpen} onClose={() => setCalibrationOpen(false)} />
    </header>
  );
}
