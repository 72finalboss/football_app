"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Award,
  BellRing,
  Clock,
  Crosshair,
  Flame,
  Pause,
  Play,
  Plus,
  Radio,
  RotateCcw,
  Sparkles,
  Trophy,
  Wifi,
} from "lucide-react";
import { ModelCalibrationModal } from "@/components/analytics/ModelCalibrationModal";
import { MatchCardExporter } from "@/components/match/MatchCardExporter";
import { t } from "@/lib/i18n";
import { formatMinuteDisplay, formatPct } from "@/lib/probabilityFormatters";
import { postLiveMatchEvent } from "@/lib/apiClient";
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
  onControl: (
    action: "play" | "pause" | "reset" | "seek" | "speed",
    opts?: { minute?: number; speed?: number }
  ) => Promise<void>;
  onOpenMobileWhatIf?: () => void;
  onJumpToAlerts?: () => void;
}

export function MatchHeader({
  data,
  analytics,
  alerts,
  connected,
  onControl,
  onOpenMobileWhatIf,
  onJumpToAlerts,
}: MatchHeaderProps) {
  const lang = useMatchStore((s) => s.lang);
  const setLang = useMatchStore((s) => s.setLang);
  const scrubbedMinute = useMatchStore((s) => s.scrubbedMinute);
  const scrubbedQuery = useMatchStore((s) => s.scrubbedQuery);
  const setFullState = useMatchStore((s) => s.setFullState);
  const [calibrationOpen, setCalibrationOpen] = useState(false);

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
  const tension10m = analytics?.goal_threat.next_10m ?? match.radar.late_goal_tension_10m;
  const ko = analytics?.knockout;

  const handleInjectEvent = async (type: EventType, team: TeamSide) => {
    const updated = await postLiveMatchEvent(match.match_id, {
      minute: match.current_minute,
      type,
      team,
    });
    if (updated) {
      setFullState(updated);
    }
  };

  return (
    <header className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
      {/* Top Navigation, Calibration Report, PNG Export, Alert Bell & Language Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2.5 min-w-0">
          <Link
            href="/"
            id="back-to-lobby-link"
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg surface-subtle text-slate-300 hover:text-white hover:bg-slate-800/80 transition"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>{copy.backToLobby}</span>
          </Link>
          <span className="text-slate-400 font-medium truncate">
            {lang === "vi" ? match.league_vi : match.league_en}
          </span>
          {match.auto_polling_seconds && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-rose-500/20 border border-rose-500/40 font-mono text-[10px] font-bold text-rose-300 shrink-0">
              <Radio className="w-3 h-3 animate-pulse" />
              <span>AUTO {match.auto_polling_seconds}s</span>
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            id="header-calibration-btn"
            onClick={() => setCalibrationOpen(true)}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg surface-subtle text-amber-300 hover:text-amber-200 font-semibold transition"
          >
            <Award className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">{copy.calibrationBtn}</span>
          </button>

          <MatchCardExporter data={data} analytics={analytics} />

          {onJumpToAlerts && (
            <button
              type="button"
              id="header-alerts-btn"
              onClick={onJumpToAlerts}
              className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border text-xs font-semibold transition ${
                triggeredAlertsCount > 0
                  ? "bg-amber-500/20 border-amber-500/45 text-amber-300"
                  : "surface-subtle text-slate-300 hover:text-white"
              }`}
            >
              <BellRing className="w-3.5 h-3.5" />
              <span>{triggeredAlertsCount > 0 ? `${triggeredAlertsCount} Alert` : "Alerts"}</span>
            </button>
          )}

          <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg surface-subtle text-slate-300">
            <Wifi
              className={`w-3.5 h-3.5 ${
                connected ? "text-emerald-400" : "text-amber-400"
              }`}
            />
            <span>{connected ? "WS Live" : "Sync"}</span>
          </span>

          <div
            className="inline-flex rounded-lg p-0.5 surface-subtle"
            role="group"
            aria-label="Language Switcher"
          >
            <button
              type="button"
              id="header-lang-vi"
              onClick={() => setLang("vi")}
              className={`px-2.5 py-1 rounded-md font-semibold transition ${
                lang === "vi"
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              VI
            </button>
            <button
              type="button"
              id="header-lang-en"
              onClick={() => setLang("en")}
              className={`px-2.5 py-1 rounded-md font-semibold transition ${
                lang === "en"
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              EN
            </button>
          </div>
        </div>
      </div>

      {/* Main Scoreboard Row */}
      <div className="grid grid-cols-3 items-center gap-2 sm:gap-6 py-1">
        {/* Home Team */}
        <div className="flex flex-col items-start sm:flex-row sm:items-center sm:justify-end gap-2 sm:gap-3 text-left sm:text-right min-w-0">
          <div className="min-w-0 order-2 sm:order-1">
            <div className="text-sm sm:text-lg font-bold text-white truncate">
              {match.home_team}
            </div>
            <div className="flex flex-wrap items-center sm:justify-end gap-1.5 mt-0.5 text-xs text-slate-400 font-mono tabular-nums">
              <span>xG {match.live_stats.home_xg.toFixed(2)}</span>
              {Math.abs(activeQuery.bayesian_multiplier_home - 1) >= 0.03 && (
                <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 text-[10px]">
                  Bayes ×{activeQuery.bayesian_multiplier_home.toFixed(2)}
                </span>
              )}
              {st.home_reds > 0 && (
                <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-red-500/20 text-red-300 font-semibold">
                  🟥 ×{st.home_reds}
                </span>
              )}
            </div>
          </div>
          <div className="order-1 sm:order-2 w-10 h-10 sm:w-12 sm:h-12 rounded-xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center font-mono font-bold text-sm text-emerald-300 shrink-0">
            {match.home_short}
          </div>
        </div>

        {/* Center Score, Clock, #1 Predicted Final Score & Knockout Aggregate */}
        <div className="flex flex-col items-center justify-center text-center">
          <div className="flex flex-wrap items-center justify-center gap-1.5 mb-1.5">
            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-slate-800/90 border border-slate-700/70 text-xs font-mono tabular-nums text-emerald-300">
              <Clock className="w-3 h-3" />
              <span>{formatMinuteDisplay(displayMin, match.total_minutes)}</span>
              {scrubbedMinute !== null && (
                <span className="text-amber-300 font-sans font-semibold ml-1">(Scrub)</span>
              )}
            </span>

            {tension10m > 0.05 && (
              <span className="hidden sm:inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-500/15 border border-amber-500/35 text-[11px] font-mono tabular-nums text-amber-300">
                <Flame className="w-3 h-3" />
                <span>10&apos; Goal {formatPct(tension10m, 0)}</span>
              </span>
            )}
          </div>

          <div className="text-3xl sm:text-5xl font-mono font-extrabold tracking-tight tabular-nums text-white flex items-center gap-2 sm:gap-3">
            <span>{st.home_goals}</span>
            <span className="text-slate-600 text-2xl sm:text-3xl">–</span>
            <span>{st.away_goals}</span>
          </div>

          {bestScore && (
            <div
              id="header-predicted-score-pill"
              className="mt-1.5 inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-lg bg-emerald-500/12 border border-emerald-500/35 text-[11px] font-mono font-bold text-emerald-300"
            >
              <Crosshair className="w-3 h-3" />
              <span>
                {lang === "vi" ? "Dự báo FT #1:" : "#1 Predicted FT:"}{" "}
                {bestScore.score.replace("-", "–")} ({formatPct(bestScore.probability)})
              </span>
            </div>
          )}

          {ko?.enabled ? (
            <div className="mt-1 inline-flex items-center gap-2 px-2.5 py-0.5 rounded-lg bg-amber-500/12 border border-amber-500/30 text-[11px] font-mono text-amber-200">
              <Trophy className="w-3 h-3 text-amber-400" />
              <span>
                {ko.is_two_leg ? `Agg ${ko.aggregate_home}–${ko.aggregate_away} · ` : ""}
                Qual {match.home_short} {formatPct(ko.home_qualify_prob, 0)} /{" "}
                {match.away_short} {formatPct(ko.away_qualify_prob, 0)} · ET{" "}
                {formatPct(ko.extra_time_prob, 0)}
              </span>
            </div>
          ) : (
            <div className="mt-1 text-[11px] font-mono tabular-nums text-slate-400">
              {copy.remainingXG}:{" "}
              <span className="text-emerald-400">{activeQuery.remaining_xg.home.toFixed(2)}</span> –{" "}
              <span className="text-orange-400">{activeQuery.remaining_xg.away.toFixed(2)}</span>
            </div>
          )}
        </div>

        {/* Away Team */}
        <div className="flex flex-col items-end sm:flex-row sm:items-center sm:justify-start gap-2 sm:gap-3 text-right sm:text-left min-w-0">
          <div className="w-10 h-10 sm:w-12 sm:h-12 rounded-xl bg-orange-500/15 border border-orange-500/30 flex items-center justify-center font-mono font-bold text-sm text-orange-300 shrink-0">
            {match.away_short}
          </div>
          <div className="min-w-0">
            <div className="text-sm sm:text-lg font-bold text-white truncate">
              {match.away_team}
            </div>
            <div className="flex flex-wrap items-center justify-end sm:justify-start gap-1.5 mt-0.5 text-xs text-slate-400 font-mono tabular-nums">
              <span>xG {match.live_stats.away_xg.toFixed(2)}</span>
              {Math.abs(activeQuery.bayesian_multiplier_away - 1) >= 0.03 && (
                <span className="px-1.5 py-0.5 rounded bg-orange-500/15 text-orange-300 text-[10px]">
                  Bayes ×{activeQuery.bayesian_multiplier_away.toFixed(2)}
                </span>
              )}
              {st.away_reds > 0 && (
                <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-red-500/20 text-red-300 font-semibold">
                  🟥 ×{st.away_reds}
                </span>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Live 3-Way Probability Stacked Bar */}
      <div className="space-y-1.5">
        <div className="grid grid-cols-3 text-xs sm:text-sm font-mono tabular-nums">
          <div className="text-left">
            <span className="text-slate-400 font-sans mr-1.5">{copy.homeWin}</span>
            <span className="font-bold text-emerald-400">{formatPct(probs.home_win)}</span>
          </div>
          <div className="text-center">
            <span className="text-slate-400 font-sans mr-1.5">{copy.draw}</span>
            <span className="font-bold text-slate-200">{formatPct(probs.draw)}</span>
          </div>
          <div className="text-right">
            <span className="text-slate-400 font-sans mr-1.5">{copy.awayWin}</span>
            <span className="font-bold text-orange-400">{formatPct(probs.away_win)}</span>
          </div>
        </div>

        <div className="w-full h-3 rounded-full overflow-hidden flex bg-slate-900 border border-slate-800">
          <div
            className="h-full bg-emerald-500 transition-all duration-300"
            style={{ width: `${(probs.home_win * 100).toFixed(2)}%` }}
          />
          <div
            className="h-full bg-slate-400 transition-all duration-300"
            style={{ width: `${(probs.draw * 100).toFixed(2)}%` }}
          />
          <div
            className="h-full bg-orange-500 transition-all duration-300"
            style={{ width: `${(probs.away_win * 100).toFixed(2)}%` }}
          />
        </div>
      </div>

      {/* Playback Controls & Live Event Logger Strip */}
      <div className="pt-2 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            id="playback-toggle-btn"
            onClick={() => void onControl(isPlaying ? "pause" : "play")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-semibold transition ${
              isPlaying
                ? "bg-amber-500/20 text-amber-300 border border-amber-500/30 hover:bg-amber-500/30"
                : "bg-emerald-500 text-slate-950 hover:bg-emerald-400"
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

          {[1, 5, 10].map((spd) => (
            <button
              key={spd}
              type="button"
              id={`speed-${spd}x-btn`}
              onClick={() => void onControl("speed", { speed: spd })}
              className={`px-2 py-1.5 rounded-lg font-mono font-semibold transition ${
                Math.abs(match.playback_speed - spd) < 0.1
                  ? "bg-slate-700 text-white"
                  : "surface-subtle text-slate-400 hover:text-white"
              }`}
            >
              {spd}x
            </button>
          ))}

          <button
            type="button"
            id="playback-reset-btn"
            onClick={() => void onControl("reset")}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg surface-subtle text-slate-300 hover:text-white transition"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Reset</span>
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            id="inject-home-goal-btn"
            onClick={() => void handleInjectEvent("goal", "home")}
            className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/25 transition font-medium"
          >
            <Plus className="w-3 h-3" />
            <span>⚽ {match.home_short}</span>
          </button>
          <button
            type="button"
            id="inject-away-goal-btn"
            onClick={() => void handleInjectEvent("goal", "away")}
            className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg bg-orange-500/15 border border-orange-500/30 text-orange-300 hover:bg-orange-500/25 transition font-medium"
          >
            <Plus className="w-3 h-3" />
            <span>⚽ {match.away_short}</span>
          </button>
          <button
            type="button"
            id="inject-home-red-btn"
            onClick={() => void handleInjectEvent("red_card", "home")}
            className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg bg-red-500/15 border border-red-500/30 text-red-300 hover:bg-red-500/25 transition font-medium"
          >
            <span>🟥 {match.home_short}</span>
          </button>
          <button
            type="button"
            id="inject-away-red-btn"
            onClick={() => void handleInjectEvent("red_card", "away")}
            className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg bg-red-500/15 border border-red-500/30 text-red-300 hover:bg-red-500/25 transition font-medium"
          >
            <span>🟥 {match.away_short}</span>
          </button>

          {onOpenMobileWhatIf && (
            <button
              type="button"
              id="open-mobile-whatif-btn"
              onClick={onOpenMobileWhatIf}
              className="lg:hidden inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-500 text-slate-950 font-semibold shadow-sm"
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>What-If</span>
            </button>
          )}
        </div>
      </div>

      <ModelCalibrationModal open={calibrationOpen} onClose={() => setCalibrationOpen(false)} />
    </header>
  );
}
