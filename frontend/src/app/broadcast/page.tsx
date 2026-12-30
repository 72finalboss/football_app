"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowLeft,
  Check,
  Copy,
  FileText,
  RotateCcw,
  Sparkles,
  Tv,
  Zap,
} from "lucide-react";
import {
  AnimatedNumber,
  LivePulseWave,
  ScoreDigit,
  SPRING_SMOOTH,
  SPRING_SNAPPY,
} from "@/components/motion/MotionPrimitives";
import {
  fetchBroadcastCasterDesk,
  fetchMatchAnalytics,
  fetchMatchFullState,
  fetchMatchList,
  fetchTrajectoryQuery,
} from "@/lib/apiClient";
import { loadMatchDates, sinceOf } from "@/lib/matchDates";
import { formatMinuteDisplay, formatPct } from "@/lib/probabilityFormatters";
import { xgKnown } from "@/lib/xg";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  BroadcastCasterDeskResponse,
  MatchAnalyticsResponse,
  MatchFullStateResponse,
  MatchProbabilities,
  MatchSummary,
} from "@/types/match";

type OverlayTheme = "dark" | "chroma" | "transparent";
type DemoBoost = "none" | "home_goal" | "away_goal";

const PICKER_REFRESH_MS = 30_000;

function BroadcastStudioContent() {
  const searchParams = useSearchParams();
  const initialMatch = searchParams.get("match") || "sb-3943043";
  const initialTheme = (searchParams.get("theme") as OverlayTheme) || "dark";
  const cleanMode = searchParams.get("clean") === "1";
  const urlProParam = searchParams.get("pro");

  const lang = useMatchStore((s) => s.lang);
  const setLang = useMatchStore((s) => s.setLang);
  const showProMetrics = useMatchStore((s) => s.showProMetrics);
  const setShowProMetrics = useMatchStore((s) => s.setShowProMetrics);

  const effectiveShowPro =
    urlProParam === "0" ? false : urlProParam === "1" ? true : showProMetrics;

  const [matches, setMatches] = useState<MatchSummary[]>([]);
  const [selectedId, setSelectedId] = useState(initialMatch);
  const [fullState, setFullState] = useState<MatchFullStateResponse | null>(null);
  const [analytics, setAnalytics] = useState<MatchAnalyticsResponse | null>(null);
  const [desk, setDesk] = useState<BroadcastCasterDeskResponse | null>(null);

  const [theme, setTheme] = useState<OverlayTheme>(initialTheme);
  const [showNextGoal, setShowNextGoal] = useState(true);
  const [showMvp, setShowMvp] = useState(true);
  const [showTicker, setShowTicker] = useState(true);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [demoBoost, setDemoBoost] = useState<DemoBoost>("none");

  const loadAll = useCallback(async (matchId: string) => {
    // a panel whose request fails keeps showing its previous data
    let state: MatchFullStateResponse | null;
    try {
      state = await fetchMatchFullState(matchId);
    } catch (err) {
      console.warn("Match state refresh failed.", err);
      return;
    }
    if (state) {
      setFullState(state);
      const [an, bd] = await Promise.allSettled([
        fetchMatchAnalytics(state),
        fetchBroadcastCasterDesk(state),
      ]);
      if (an.status === "fulfilled") setAnalytics(an.value);
      else console.warn("Analytics refresh failed.", an.reason);
      if (bd.status === "fulfilled") setDesk(bd.value);
      else console.warn("Broadcast desk refresh failed.", bd.reason);
    }
  }, []);

  // Studio preview of the ScoreDigit flip & probability wipe: the model re-queried with one more goal now
  const activeDemo: DemoBoost = !cleanMode ? demoBoost : "none";
  const demoMatchId = fullState?.match.match_id;
  const demoMinute = fullState?.current_query.minute;
  const demoHomeGoals = fullState ? fullState.match.state.home_goals + (activeDemo === "home_goal" ? 1 : 0) : 0;
  const demoAwayGoals = fullState ? fullState.match.state.away_goals + (activeDemo === "away_goal" ? 1 : 0) : 0;
  const demoHomeReds = fullState?.match.state.home_reds ?? 0;
  const demoAwayReds = fullState?.match.state.away_reds ?? 0;
  const demoKey = `${demoMatchId}|${demoMinute}|${demoHomeGoals}-${demoAwayGoals}|${demoHomeReds}-${demoAwayReds}`;
  const [demoPreview, setDemoPreview] = useState<{ key: string; probabilities: MatchProbabilities } | null>(null);

  useEffect(() => {
    if (activeDemo === "none" || !fullState || demoMinute === undefined) return;
    const ctrl = new AbortController();
    fetchTrajectoryQuery(
      fullState,
      {
        minute: demoMinute,
        home_goals: demoHomeGoals,
        away_goals: demoAwayGoals,
        home_reds: demoHomeReds,
        away_reds: demoAwayReds,
      },
      ctrl.signal
    )
      .then((q) => setDemoPreview({ key: demoKey, probabilities: q.probabilities }))
      .catch((err: unknown) => {
        if (!ctrl.signal.aborted) console.warn("Demo goal preview failed.", err);
      });
    return () => ctrl.abort();
    // fullState changes every poll; the preview only depends on the match, minute and demo score
  }, [activeDemo, demoKey]);

  useEffect(() => {
    setDemoBoost("none");
    void loadAll(selectedId);
    const timer = setInterval(() => void loadAll(selectedId), 5000);
    return () => clearInterval(timer);
  }, [selectedId, loadAll]);

  // The match picker: as far back as this viewer's lobby goes. The overlay itself (clean mode) has none
  useEffect(() => {
    if (cleanMode) return;
    let active = true;
    const load = async () => {
      try {
        const list = await fetchMatchList(sinceOf(loadMatchDates().range));
        if (active && !list.offline) setMatches(list.matches); // out of reach: the matches known so far stay
      } catch (err) {
        console.warn("Match list refresh failed.", err);
      }
    };
    void load();
    const timer = setInterval(() => void load(), PICKER_REFRESH_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [cleanMode]);

  // Enable true alpha-transparent compositing in OBS Browser Source clean mode
  useEffect(() => {
    if (cleanMode && theme === "transparent") {
      document.documentElement.style.background = "transparent";
      document.body.style.background = "transparent";
      return () => {
        document.documentElement.style.background = "";
        document.body.style.background = "";
      };
    }
    return undefined;
  }, [cleanMode, theme]);

  const copyText = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // ignore clipboard errors in headless environments
    }
    setCopiedKey(key);
    setTimeout(() => setCopiedKey((p) => (p === key ? null : p)), 1800);
  };

  // the match on air stays in the picker when it is older than the list goes
  const onAir = fullState?.match;
  const pickable = onAir && !matches.some((m) => m.match_id === onAir.match_id) ? [onAir, ...matches] : matches;

  const obsPath = `/broadcast?match=${encodeURIComponent(selectedId)}&theme=${theme}&pro=${effectiveShowPro ? "1" : "0"}&clean=1`;
  const obsUrl = typeof window !== "undefined" ? `${window.location.origin}${obsPath}` : obsPath;

  const stageBgClass =
    theme === "chroma"
      ? "bg-[#00FF00]"
      : theme === "transparent"
      ? "bg-transparent"
      : "bg-[radial-gradient(ellipse_at_top,_#141821_0%,_#090A0C_75%)]";

  const renderLowerThird = () => {
    if (!fullState || !analytics || !desk) {
      return (
        <div className="rounded-2xl p-6 bg-[#0B0D11]/95 border border-white/[0.08] font-mono text-xs text-[#9CA3AF]">
          {lang === "vi" ? "Đang tải đồ họa phát sóng..." : "Loading broadcast overlay telemetry..."}
        </div>
      );
    }

    const m = fullState.match;
    const baseP = fullState.current_query.probabilities;
    const sp = fullState.current_query.scoreline_prediction;
    const ko = analytics.knockout;
    const topPoint = desk.talking_points[0];
    const nextGoalShown = showNextGoal && m.status !== "ft";

    const dispHomeGoals = demoHomeGoals;
    const dispAwayGoals = demoAwayGoals;

    // until the preview query answers, the bar keeps the live probabilities
    const preview = activeDemo !== "none" && demoPreview?.key === demoKey ? demoPreview.probabilities : baseP;
    const dispHomeWin = preview.home_win;
    const dispDraw = preview.draw;
    const dispAwayWin = preview.away_win;

    const pulseTone: "emerald" | "amber" | "rose" =
      activeDemo === "away_goal"
        ? "amber"
        : m.state.home_reds + m.state.away_reds > 0 && activeDemo === "none"
        ? "rose"
        : "emerald";

    const previewMostLikelyScore =
      activeDemo === "none" && sp
        ? sp.most_likely_score.score.replace("-", "–")
        : `${dispHomeGoals}–${dispAwayGoals}`;

    return (
      <motion.div
        id="broadcast-lower-third-graphic"
        initial={{ opacity: 0, y: 14, scale: 0.985 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={SPRING_SMOOTH}
        className="w-full max-w-4xl mx-auto rounded-2xl overflow-hidden bg-[#0B0D11]/95 backdrop-blur-xl border border-white/[0.11] shadow-[0_24px_60px_-15px_rgba(0,0,0,0.88)]"
      >
        <div className="px-4 sm:px-5 py-2.5 bg-white/[0.025] border-b border-white/[0.08] flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <div className="flex items-center gap-2.5">
            <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-white/[0.06] border border-white/[0.1] font-mono text-[10px] tracking-[0.14em] text-[#F5F6F8]">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
              <span>LIVEPROB BROADCAST</span>
            </span>
            <span className="text-[#9CA3AF] font-medium truncate">
              {lang === "vi" ? m.league_vi : m.league_en}
            </span>
            {activeDemo !== "none" && (
              <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400 font-mono text-[10px]">
                {lang === "vi" ? "MÔ PHỎNG LẬT TỈ SỐ" : "DEMO GOAL FLIP"}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2.5 font-mono text-[#D1D5DB]">
            <span className="text-[#F5F6F8] font-semibold">
              {formatMinuteDisplay(m.current_minute, m.total_minutes)}
            </span>
            {sp && (
              <span className="text-emerald-400">
                · #1 FT {previewMostLikelyScore} (
                {formatPct(sp.most_likely_score.probability, 0)})
              </span>
            )}
            {effectiveShowPro && (
              <span className="text-amber-400">
                · 10&apos; Goal {formatPct(analytics.goal_threat.next_10m, 0)}
              </span>
            )}
          </div>
        </div>

        {/* Score and probability strip */}
        <div className="px-5 py-4 sm:px-6 sm:py-5 space-y-4">
          <div className="grid grid-cols-12 items-center gap-3">
            <div className="col-span-4 flex items-center gap-3 min-w-0">
              <span className="px-2.5 py-1.5 rounded-xl bg-white/[0.04] border border-white/[0.10] font-mono font-semibold text-xs text-emerald-400 shrink-0">
                {m.home_short}
              </span>
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="font-semibold text-sm sm:text-base text-[#F5F6F8] truncate">
                    {m.home_team}
                  </span>
                  {m.state.home_reds > 0 && (
                    <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-400 font-mono text-[10px] shrink-0">
                      <span className="w-1.5 h-2 rounded-[1px] bg-rose-500" />
                      {m.state.home_reds}
                    </span>
                  )}
                </div>
                {effectiveShowPro && (
                  <div className="text-[11px] font-mono text-[#9CA3AF] mt-0.5">
                    xG {xgKnown(m.live_stats, m.state) ? <AnimatedNumber value={m.live_stats.home_xg} decimals={2} /> : "—"} ·{" "}
                    <span className="text-emerald-400">
                      ×{analytics.bayesian.multiplier_home.toFixed(2)}
                    </span>
                  </div>
                )}
              </div>
            </div>

            {/* Score flip */}
            <div className="col-span-4 flex flex-col items-center justify-center">
              <div className="relative inline-flex items-center justify-center px-3 py-1">
                <LivePulseWave
                  triggerKey={`${dispHomeGoals}-${dispAwayGoals}`}
                  tone={pulseTone}
                />
                <div className="text-3xl sm:text-4xl font-mono font-bold text-[#F5F6F8] tabular-nums tracking-tight flex items-center gap-2">
                  <ScoreDigit value={dispHomeGoals} />
                  <span className="text-[#4B5563] text-2xl">–</span>
                  <ScoreDigit value={dispAwayGoals} />
                </div>
              </div>
              {ko.enabled && (
                <div className="text-[11px] font-mono text-[#9CA3AF] mt-0.5">
                  Agg {ko.aggregate_home}–{ko.aggregate_away} ·{" "}
                  <span className="text-emerald-400">
                    {formatPct(ko.home_qualify_prob, 0)}
                  </span>{" "}
                  /{" "}
                  <span className="text-amber-400">
                    {formatPct(ko.away_qualify_prob, 0)}
                  </span>
                </div>
              )}
            </div>

            <div className="col-span-4 flex items-center justify-end gap-3 min-w-0 text-right">
              <div className="min-w-0">
                <div className="flex items-center justify-end gap-1.5">
                  {m.state.away_reds > 0 && (
                    <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-400 font-mono text-[10px] shrink-0">
                      <span className="w-1.5 h-2 rounded-[1px] bg-rose-500" />
                      {m.state.away_reds}
                    </span>
                  )}
                  <span className="font-semibold text-sm sm:text-base text-[#F5F6F8] truncate">
                    {m.away_team}
                  </span>
                </div>
                {effectiveShowPro && (
                  <div className="text-[11px] font-mono text-[#9CA3AF] mt-0.5">
                    xG {xgKnown(m.live_stats, m.state) ? <AnimatedNumber value={m.live_stats.away_xg} decimals={2} /> : "—"} ·{" "}
                    <span className="text-amber-400">
                      ×{analytics.bayesian.multiplier_away.toFixed(2)}
                    </span>
                  </div>
                )}
              </div>
              <span className="px-2.5 py-1.5 rounded-xl bg-white/[0.04] border border-white/[0.10] font-mono font-semibold text-xs text-amber-400 shrink-0">
                {m.away_short}
              </span>
            </div>
          </div>

          {/* 1X2 probability wipe */}
          <div className="space-y-1.5">
            <div className="grid grid-cols-3 text-xs font-mono tabular-nums">
              <div className="text-emerald-400 font-semibold">
                {m.home_short}{" "}
                <AnimatedNumber value={dispHomeWin * 100} decimals={1} suffix="%" />
              </div>
              <div className="text-center text-[#D1D5DB]">
                {lang === "vi" ? "Hòa" : "Draw"}{" "}
                <AnimatedNumber value={dispDraw * 100} decimals={1} suffix="%" />
              </div>
              <div className="text-right text-amber-400 font-semibold">
                {m.away_short}{" "}
                <AnimatedNumber value={dispAwayWin * 100} decimals={1} suffix="%" />
              </div>
            </div>
            <div className="h-2 rounded-full overflow-hidden flex bg-white/[0.06] gap-[1px]">
              <motion.div
                className="h-full bg-emerald-400"
                animate={{ width: `${dispHomeWin * 100}%` }}
                transition={SPRING_SMOOTH}
              />
              <motion.div
                className="h-full bg-white/30"
                animate={{ width: `${dispDraw * 100}%` }}
                transition={SPRING_SMOOTH}
              />
              <motion.div
                className="h-full bg-amber-400"
                animate={{ width: `${dispAwayWin * 100}%` }}
                transition={SPRING_SMOOTH}
              />
            </div>
          </div>

          {/* Optional caster row */}
          {(nextGoalShown || showMvp) && (
            <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-white/[0.07] text-[11px] font-mono">
              {nextGoalShown && (
                <div className="flex items-center gap-1.5 text-[#D1D5DB]">
                  <Zap className="w-3.5 h-3.5 text-amber-400" />
                  <span>
                    <span className="text-[#646B78] mr-1">
                      {lang === "vi" ? "Bàn kế tiếp:" : "Next Goal Swing:"}
                    </span>
                    <span className="text-emerald-400">
                      {m.home_short} +{desk.next_goal_swing.home_goal_swing_pct.toFixed(0)}%
                    </span>
                    <span className="text-[#4B5563] mx-1.5">·</span>
                    <span className="text-amber-400">
                      {m.away_short} +{desk.next_goal_swing.away_goal_swing_pct.toFixed(0)}%
                    </span>
                  </span>
                </div>
              )}
              {showMvp && analytics.mvp && (
                <div className="text-emerald-400">
                  ★ MVP: {analytics.mvp.player}
                  {effectiveShowPro && (
                    <span className="text-[#9CA3AF] ml-1.5">
                      (+{(analytics.mvp.total_wpa * 100).toFixed(1)}% WPA)
                    </span>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Talking point ticker */}
        <AnimatePresence mode="wait">
          {showTicker && topPoint && (
            <motion.div
              key={topPoint.badge_en + topPoint.script_en}
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={SPRING_SNAPPY}
              className="px-5 py-2.5 bg-white/[0.02] border-t border-white/[0.07] text-xs text-[#D1D5DB] flex items-center gap-2.5"
            >
              <span className="px-2 py-0.5 rounded-full bg-white/[0.06] border border-white/[0.08] font-mono text-[10px] tracking-wider uppercase text-[#F5F6F8] shrink-0">
                {lang === "vi" ? topPoint.badge_vi : topPoint.badge_en}
              </span>
              <span className="truncate">
                {lang === "vi" ? topPoint.script_vi : topPoint.script_en}
              </span>
            </motion.div>
          )}
        </AnimatePresence>
      </motion.div>
    );
  };

  if (cleanMode) {
    return (
      <div className={`min-h-screen flex items-end justify-center p-6 ${stageBgClass}`}>
        {renderLowerThird()}
      </div>
    );
  }

  return (
    <main className="max-w-5xl mx-auto px-4 sm:px-6 py-6 sm:py-10 space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4 pb-5 border-b border-white/[0.07]">
        <div className="flex items-start gap-3">
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full btn-editorial-ghost text-xs font-medium mt-0.5 shrink-0"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>{lang === "vi" ? "Tất cả trận" : "Matches"}</span>
          </Link>
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-[#646B78] flex items-center gap-1.5">
              <Tv className="w-3.5 h-3.5 text-emerald-400" />
              <span>OBS / vMix Broadcast Graphics</span>
            </p>
            <h1 className="text-xl sm:text-2xl font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
              {lang === "vi"
                ? "Broadcast Studio & Báo Cáo Chiến Thuật"
                : "OBS Broadcast Studio & Tactical Dossier"}
            </h1>
            <p className="text-xs text-[#9CA3AF] mt-1">
              {lang === "vi"
                ? "Đồ họa Lower-Third chuyển động mượt cho OBS / vMix (nền Tối, Chroma #0F0 hoặc Trong suốt)."
                : "Animated TV lower-third graphics for OBS / vMix (Obsidian Dark, Chroma #0F0, or Alpha Transparent browser source)."}
            </p>
          </div>
        </div>

        {/* Simple | Pro and VI | EN toggles */}
        <div className="flex items-center gap-2">
          <div className="inline-flex items-center p-0.5 rounded-full bg-white/[0.03] border border-white/[0.08] text-xs">
            {(
              [
                { val: false, lbl: lang === "vi" ? "Cơ bản" : "Simple", id: "broadcast-metrics-simple" },
                { val: true, lbl: lang === "vi" ? "Chuyên sâu" : "Pro", id: "broadcast-metrics-pro" },
              ] as const
            ).map((opt) => {
              const active = effectiveShowPro === opt.val;
              return (
                <button
                  key={opt.id}
                  type="button"
                  id={opt.id}
                  onClick={() => setShowProMetrics(opt.val)}
                  className={`relative px-2.5 py-1 rounded-full font-medium transition-colors ${
                    active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="broadcast-metrics-pill"
                      transition={SPRING_SNAPPY}
                      className="absolute inset-0 rounded-full bg-[#F5F6F8]"
                    />
                  )}
                  <span className="relative z-10">{opt.lbl}</span>
                </button>
              );
            })}
          </div>

          <div className="inline-flex items-center p-0.5 rounded-full bg-white/[0.03] border border-white/[0.08] text-xs">
            {(["vi", "en"] as const).map((code) => {
              const active = lang === code;
              return (
                <button
                  key={code}
                  type="button"
                  onClick={() => setLang(code)}
                  className={`relative px-2.5 py-1 rounded-full font-semibold uppercase transition-colors ${
                    active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="broadcast-lang-pill"
                      transition={SPRING_SNAPPY}
                      className="absolute inset-0 rounded-full bg-[#F5F6F8]"
                    />
                  )}
                  <span className="relative z-10">{code}</span>
                </button>
              );
            })}
          </div>
        </div>
      </header>

      <section className="surface-card rounded-2xl p-5 space-y-5 text-xs">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <label className="space-y-1.5">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-[#646B78] block">
              {lang === "vi" ? "Trận đấu phát sóng" : "Broadcast Fixture"}
            </span>
            <select
              id="broadcast-match-select"
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              className="w-full rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] font-medium focus:outline-none focus:border-white/25"
            >
              {pickable.map((m) => (
                <option key={m.match_id} value={m.match_id}>
                  {m.home_team} vs {m.away_team} ({Math.round(m.current_minute)}&apos;)
                </option>
              ))}
            </select>
          </label>

          <div className="space-y-1.5">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-[#646B78] block">
              {lang === "vi" ? "Nền khung hình (OBS Keying)" : "Stage Keying Mode"}
            </span>
            <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-white/[0.03] border border-white/[0.07]">
              {(["dark", "chroma", "transparent"] as OverlayTheme[]).map((th) => {
                const active = theme === th;
                return (
                  <button
                    key={th}
                    type="button"
                    id={`overlay-theme-${th}`}
                    onClick={() => setTheme(th)}
                    className={`relative py-1.5 rounded-lg font-medium capitalize transition-colors ${
                      active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId="broadcast-theme-pill"
                        transition={SPRING_SNAPPY}
                        className="absolute inset-0 rounded-lg bg-[#F5F6F8]"
                      />
                    )}
                    <span className="relative z-10">
                      {th === "chroma" ? "Chroma" : th}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-1.5">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-[#646B78] block">
              OBS Browser Source URL
            </span>
            <button
              type="button"
              id="copy-obs-url-btn"
              onClick={() => void copyText("obs", obsUrl)}
              className="w-full inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl btn-editorial-primary text-xs font-medium"
            >
              {copiedKey === "obs" ? (
                <Check className="w-3.5 h-3.5" />
              ) : (
                <Copy className="w-3.5 h-3.5" />
              )}
              <span>
                {copiedKey === "obs"
                  ? "Copied Clean OBS URL"
                  : lang === "vi"
                  ? "Copy Link OBS Sạch"
                  : "Copy Clean OBS URL"}
              </span>
            </button>
          </div>
        </div>

        {/* Lower-third switches and demo triggers */}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-white/[0.07]">
          <div className="flex flex-wrap items-center gap-4 text-[#D1D5DB]">
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={showNextGoal}
                onChange={(e) => setShowNextGoal(e.target.checked)}
                className="accent-emerald-400"
              />
              <span>{lang === "vi" ? "Đòn bẩy bàn kế tiếp" : "Next-Goal Swing"}</span>
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={showMvp}
                onChange={(e) => setShowMvp(e.target.checked)}
                className="accent-emerald-400"
              />
              <span>{lang === "vi" ? "Hiện MVP trận đấu" : "Broadcast MVP"}</span>
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={showTicker}
                onChange={(e) => setShowTicker(e.target.checked)}
                className="accent-emerald-400"
              />
              <span>{lang === "vi" ? "Thanh tin bình luận" : "On-Air Ticker"}</span>
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-[10px] text-[#646B78] mr-1 flex items-center gap-1">
              <Sparkles className="w-3 h-3 text-emerald-400" />
              <span>{lang === "vi" ? "Thử hiệu ứng:" : "Test Wipe:"}</span>
            </span>
            <button
              type="button"
              id="broadcast-demo-home-goal-btn"
              onClick={() => setDemoBoost("home_goal")}
              className={`px-2.5 py-1 rounded-full text-[11px] font-mono border transition ${
                demoBoost === "home_goal"
                  ? "bg-emerald-500/15 border-emerald-400/50 text-emerald-400"
                  : "border-white/[0.08] text-[#9CA3AF] hover:text-white"
              }`}
            >
              +1 {fullState?.match.home_short ?? "HOME"}
            </button>
            <button
              type="button"
              id="broadcast-demo-away-goal-btn"
              onClick={() => setDemoBoost("away_goal")}
              className={`px-2.5 py-1 rounded-full text-[11px] font-mono border transition ${
                demoBoost === "away_goal"
                  ? "bg-amber-500/15 border-amber-400/50 text-amber-400"
                  : "border-white/[0.08] text-[#9CA3AF] hover:text-white"
              }`}
            >
              +1 {fullState?.match.away_short ?? "AWAY"}
            </button>
            {demoBoost !== "none" && (
              <button
                type="button"
                id="broadcast-demo-reset-btn"
                onClick={() => setDemoBoost("none")}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] border border-white/[0.08] text-[#9CA3AF] hover:text-white"
              >
                <RotateCcw className="w-3 h-3" />
                <span>{lang === "vi" ? "Gốc" : "Reset"}</span>
              </button>
            )}
          </div>
        </div>
      </section>

      <section
        className={`rounded-2xl p-6 sm:p-10 border border-white/[0.08] transition-colors ${stageBgClass}`}
      >
        {renderLowerThird()}
      </section>

      {/* Copyable briefing */}
      {desk && (
        <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
                On-Air Briefing Script
              </p>
              <h2 className="text-base font-semibold text-[#F5F6F8] flex items-center gap-2 mt-0.5">
                <FileText className="w-4 h-4 text-emerald-400" />
                <span>
                  {lang === "vi"
                    ? "Báo Cáo Chiến Thuật & Bình Luận Trực Tiếp"
                    : "Live Coaching & Commentary Tactical Briefing"}
                </span>
              </h2>
            </div>
            <button
              type="button"
              id="studio-copy-briefing-btn"
              onClick={() =>
                void copyText(
                  "dossier",
                  lang === "vi" ? desk.briefing_markdown_vi : desk.briefing_markdown_en
                )
              }
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full btn-editorial-ghost text-xs font-medium"
            >
              {copiedKey === "dossier" ? (
                <Check className="w-3.5 h-3.5 text-emerald-400" />
              ) : (
                <Copy className="w-3.5 h-3.5" />
              )}
              <span>
                {copiedKey === "dossier"
                  ? "Copied"
                  : lang === "vi"
                  ? "Copy Báo Cáo"
                  : "Copy Briefing"}
              </span>
            </button>
          </div>
          <pre className="rounded-xl p-4 bg-[#090A0C] border border-white/[0.07] text-xs text-[#D1D5DB] whitespace-pre-wrap font-mono leading-relaxed">
            {lang === "vi" ? desk.briefing_markdown_vi : desk.briefing_markdown_en}
          </pre>
        </section>
      )}
    </main>
  );
}

export default function BroadcastStudioPage() {
  return (
    <Suspense
      fallback={
        <main className="max-w-5xl mx-auto px-4 py-10 font-mono text-xs text-[#646B78]">
          Loading Broadcast Studio...
        </main>
      }
    >
      <BroadcastStudioContent />
    </Suspense>
  );
}
