"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  ArrowLeft,
  Check,
  Copy,
  FileText,
  Radio,
  Tv,
  Zap,
} from "lucide-react";
import {
  fetchBroadcastCasterDesk,
  fetchMatchAnalytics,
  fetchMatchFullState,
  fetchMatches,
} from "@/lib/apiClient";
import { formatMinuteDisplay, formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  BroadcastCasterDeskResponse,
  MatchAnalyticsResponse,
  MatchFullStateResponse,
  MatchSummary,
} from "@/types/match";

type OverlayTheme = "dark" | "chroma" | "transparent";

function BroadcastStudioContent() {
  const searchParams = useSearchParams();
  const initialMatch = searchParams.get("match") || "sb-3943043";
  const initialTheme = (searchParams.get("theme") as OverlayTheme) || "dark";
  const cleanMode = searchParams.get("clean") === "1";

  const lang = useMatchStore((s) => s.lang);
  const setLang = useMatchStore((s) => s.setLang);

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

  const loadAll = useCallback(async (matchId: string) => {
    const [list, state] = await Promise.all([
      fetchMatches(),
      fetchMatchFullState(matchId),
    ]);
    setMatches(list);
    if (state) {
      setFullState(state);
      const [an, bd] = await Promise.all([
        fetchMatchAnalytics(state),
        fetchBroadcastCasterDesk(state),
      ]);
      setAnalytics(an);
      setDesk(bd);
    }
  }, []);

  useEffect(() => {
    void loadAll(selectedId);
    const timer = setInterval(() => void loadAll(selectedId), 5000);
    return () => clearInterval(timer);
  }, [selectedId, loadAll]);

  const copyText = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // ignore clipboard errors in headless environments
    }
    setCopiedKey(key);
    setTimeout(() => setCopiedKey((p) => (p === key ? null : p)), 1800);
  };

  const obsUrl =
    typeof window !== "undefined"
      ? `${window.location.origin}/broadcast?match=${encodeURIComponent(selectedId)}&theme=${theme}&clean=1`
      : `/broadcast?match=${encodeURIComponent(selectedId)}&theme=${theme}&clean=1`;

  const stageBgClass =
    theme === "chroma"
      ? "bg-[#00FF00]"
      : theme === "transparent"
      ? "bg-transparent"
      : "bg-[radial-gradient(circle_at_top,_#162238_0%,_#070B12_75%)]";

  const renderLowerThird = () => {
    if (!fullState || !analytics || !desk) {
      return (
        <div className="rounded-2xl p-6 bg-slate-950/90 border border-slate-800 text-xs text-slate-400">
          Loading broadcast overlay telemetry...
        </div>
      );
    }
    const m = fullState.match;
    const p = fullState.current_query.probabilities;
    const sp = fullState.current_query.scoreline_prediction;
    const ko = analytics.knockout;
    const topPoint = desk.talking_points[0];

    return (
      <div
        id="broadcast-lower-third-graphic"
        className="w-full max-w-4xl mx-auto rounded-2xl overflow-hidden bg-slate-950/95 border border-slate-700/90 shadow-2xl"
      >
        {/* Top Broadcast Bar */}
        <div className="px-4 py-2 bg-gradient-to-r from-emerald-950/90 via-slate-900 to-orange-950/90 border-b border-slate-800 flex items-center justify-between text-[11px] font-mono">
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-500/20 text-rose-300 font-bold">
              <Radio className="w-3 h-3 animate-pulse" />
              <span>LIVEPROB BROADCAST</span>
            </span>
            <span className="text-slate-300 font-sans font-semibold">
              {lang === "vi" ? m.league_vi : m.league_en}
            </span>
          </div>
          <div className="flex items-center gap-2 text-slate-200 font-bold">
            <span>{formatMinuteDisplay(m.current_minute, m.total_minutes)}</span>
            {sp && (
              <span className="text-emerald-300">
                · #1 FT {sp.most_likely_score.score.replace("-", "–")} (
                {formatPct(sp.most_likely_score.probability, 0)})
              </span>
            )}
            <span className="text-amber-300">
              · 10&apos; Goal {formatPct(analytics.goal_threat.next_10m, 0)}
            </span>
          </div>
        </div>

        {/* Score + Win-Prob Ribbon Strip */}
        <div className="p-4 space-y-3">
          <div className="grid grid-cols-12 items-center gap-3">
            <div className="col-span-4 flex items-center gap-2.5">
              <span className="px-2.5 py-1.5 rounded-lg bg-emerald-500/20 border border-emerald-500/40 font-mono font-extrabold text-sm text-emerald-300">
                {m.home_short}
              </span>
              <div className="min-w-0">
                <div className="font-extrabold text-sm sm:text-base text-white truncate">
                  {m.home_team}
                </div>
                <div className="text-[11px] font-mono text-slate-400">
                  xG {m.live_stats.home_xg.toFixed(2)} · Bayes ×
                  {analytics.bayesian.multiplier_home.toFixed(2)}
                </div>
              </div>
            </div>

            <div className="col-span-4 text-center">
              <div className="text-3xl font-mono font-black text-white tabular-nums tracking-wider">
                {m.state.home_goals} – {m.state.away_goals}
              </div>
              {ko.enabled && (
                <div className="text-[11px] font-mono text-amber-300 font-bold mt-0.5">
                  Agg {ko.aggregate_home}–{ko.aggregate_away} · Qual{" "}
                  {formatPct(ko.home_qualify_prob, 0)} / {formatPct(ko.away_qualify_prob, 0)}
                </div>
              )}
            </div>

            <div className="col-span-4 flex items-center justify-end gap-2.5 text-right">
              <div className="min-w-0">
                <div className="font-extrabold text-sm sm:text-base text-white truncate">
                  {m.away_team}
                </div>
                <div className="text-[11px] font-mono text-slate-400">
                  xG {m.live_stats.away_xg.toFixed(2)} · Bayes ×
                  {analytics.bayesian.multiplier_away.toFixed(2)}
                </div>
              </div>
              <span className="px-2.5 py-1.5 rounded-lg bg-orange-500/20 border border-orange-500/40 font-mono font-extrabold text-sm text-orange-300">
                {m.away_short}
              </span>
            </div>
          </div>

          {/* Stacked Live Win-Probability Bar */}
          <div className="space-y-1">
            <div className="flex justify-between text-xs font-mono font-bold tabular-nums">
              <span className="text-emerald-400">
                {m.home_short} {formatPct(p.home_win)}
              </span>
              <span className="text-slate-300">
                {lang === "vi" ? "Hòa" : "Draw"} {formatPct(p.draw)}
              </span>
              <span className="text-orange-400">
                {m.away_short} {formatPct(p.away_win)}
              </span>
            </div>
            <div className="h-3 rounded-full overflow-hidden flex bg-slate-900">
              <div className="bg-emerald-500" style={{ width: `${p.home_win * 100}%` }} />
              <div className="bg-slate-400" style={{ width: `${p.draw * 100}%` }} />
              <div className="bg-orange-500" style={{ width: `${p.away_win * 100}%` }} />
            </div>
          </div>

          {/* Optional Caster Telemetry Row */}
          {(showNextGoal || showMvp) && (
            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800 text-[11px] font-mono">
              {showNextGoal && (
                <div className="flex items-center gap-1.5 text-amber-300">
                  <Zap className="w-3.5 h-3.5" />
                  <span>
                    {lang === "vi" ? "Bàn kế tiếp:" : "Next Goal Swing:"} {m.home_short} +
                    {desk.next_goal_swing.home_goal_swing_pct.toFixed(0)}% · {m.away_short} +
                    {desk.next_goal_swing.away_goal_swing_pct.toFixed(0)}%
                  </span>
                </div>
              )}
              {showMvp && analytics.mvp && (
                <div className="text-emerald-300">
                  ★ MVP: {analytics.mvp.player} (+{(analytics.mvp.total_wpa * 100).toFixed(1)}% WPA)
                </div>
              )}
            </div>
          )}
        </div>

        {/* Bottom On-Air Stat Ticker */}
        {showTicker && topPoint && (
          <div className="px-4 py-2 bg-slate-900/95 border-t border-slate-800 text-xs text-slate-200 flex items-center gap-2">
            <span className="px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 font-mono text-[10px] font-bold shrink-0">
              {lang === "vi" ? topPoint.badge_vi : topPoint.badge_en}
            </span>
            <span className="truncate">
              {lang === "vi" ? topPoint.script_vi : topPoint.script_en}
            </span>
          </div>
        )}
      </div>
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
    <main className="max-w-6xl mx-auto px-4 sm:px-6 py-6 sm:py-8 space-y-6">
      {/* Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-800/80">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl surface-subtle text-xs text-slate-300 hover:text-white font-semibold transition"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>{lang === "vi" ? "Sảnh trận đấu" : "All Matches"}</span>
          </Link>
          <div>
            <h1 className="text-xl sm:text-2xl font-extrabold text-white flex items-center gap-2">
              <Tv className="w-5 h-5 text-sky-400" />
              <span>
                {lang === "vi"
                  ? "OBS Broadcast Overlay Studio & Báo Cáo HLV"
                  : "OBS Broadcast Overlay Studio & Tactical Dossier"}
              </span>
            </h1>
            <p className="text-xs text-slate-400">
              {lang === "vi"
                ? "Xuất thanh đồ họa Lower-Third trực tiếp cho OBS / vMix (nền xanh Chroma hoặc trong suốt) & bản tóm tắt chiến thuật."
                : "Generate live TV lower-third graphics for OBS / vMix (Chroma Green or Transparent browser source) & coaching briefings."}
            </p>
          </div>
        </div>

        <div className="inline-flex rounded-xl p-0.5 surface-subtle text-xs">
          <button
            type="button"
            onClick={() => setLang("vi")}
            className={`px-3 py-1.5 rounded-lg font-bold ${
              lang === "vi" ? "bg-emerald-500 text-slate-950" : "text-slate-400"
            }`}
          >
            VI
          </button>
          <button
            type="button"
            onClick={() => setLang("en")}
            className={`px-3 py-1.5 rounded-lg font-bold ${
              lang === "en" ? "bg-emerald-500 text-slate-950" : "text-slate-400"
            }`}
          >
            EN
          </button>
        </div>
      </header>

      {/* Studio Controls */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-4 text-xs">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <label className="space-y-1">
            <span className="text-slate-400 font-semibold block">
              {lang === "vi" ? "Chọn trận đấu phát sóng" : "Select Live Match"}
            </span>
            <select
              id="broadcast-match-select"
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              className="w-full rounded-xl px-3 py-2 bg-slate-950 border border-slate-800 text-white font-semibold"
            >
              {matches.map((m) => (
                <option key={m.match_id} value={m.match_id}>
                  {m.home_team} vs {m.away_team} ({Math.round(m.current_minute)}&apos;)
                </option>
              ))}
            </select>
          </label>

          <div className="space-y-1">
            <span className="text-slate-400 font-semibold block">
              {lang === "vi" ? "Nền khung phát sóng (OBS Keying)" : "Stage Background (OBS Keying)"}
            </span>
            <div className="grid grid-cols-3 gap-1 p-1 rounded-xl surface-subtle">
              {(["dark", "chroma", "transparent"] as OverlayTheme[]).map((th) => (
                <button
                  key={th}
                  type="button"
                  id={`overlay-theme-${th}`}
                  onClick={() => setTheme(th)}
                  className={`py-1.5 rounded-lg font-bold capitalize transition ${
                    theme === th
                      ? "bg-sky-500 text-slate-950"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  {th === "chroma" ? "Chroma #0F0" : th}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-1">
            <span className="text-slate-400 font-semibold block">
              {lang === "vi" ? "Đường dẫn OBS Browser Source" : "OBS Browser Source URL"}
            </span>
            <div className="flex gap-1.5">
              <button
                type="button"
                id="copy-obs-url-btn"
                onClick={() => void copyText("obs", obsUrl)}
                className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold hover:bg-emerald-400 transition"
              >
                {copiedKey === "obs" ? (
                  <Check className="w-3.5 h-3.5" />
                ) : (
                  <Copy className="w-3.5 h-3.5" />
                )}
                <span>
                  {copiedKey === "obs"
                    ? "Copied OBS URL!"
                    : lang === "vi"
                    ? "Copy Link OBS Sạch"
                    : "Copy Clean OBS URL"}
                </span>
              </button>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-4 pt-2 border-t border-slate-800/80 text-slate-300">
          <label className="inline-flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={showNextGoal}
              onChange={(e) => setShowNextGoal(e.target.checked)}
              className="accent-emerald-500"
            />
            <span>{lang === "vi" ? "Hiện đòn bẩy Bàn kế tiếp" : "Show Next-Goal Leverage"}</span>
          </label>
          <label className="inline-flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={showMvp}
              onChange={(e) => setShowMvp(e.target.checked)}
              className="accent-emerald-500"
            />
            <span>{lang === "vi" ? "Hiện Broadcast MVP (WPA)" : "Show Broadcast MVP (WPA)"}</span>
          </label>
          <label className="inline-flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={showTicker}
              onChange={(e) => setShowTicker(e.target.checked)}
              className="accent-emerald-500"
            />
            <span>{lang === "vi" ? "Hiện thanh tin bình luận" : "Show On-Air Talking Ticker"}</span>
          </label>
        </div>
      </section>

      {/* Live Preview Stage */}
      <section
        className={`rounded-2xl p-6 sm:p-10 border border-slate-800 transition ${stageBgClass}`}
      >
        {renderLowerThird()}
      </section>

      {/* Printable / Copyable Halftime & Live Coaching Briefing */}
      {desk && (
        <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <FileText className="w-4 h-4 text-emerald-400" />
              <span>
                {lang === "vi"
                  ? "Báo Cáo Chiến Thuật & Bình Luận Trực Tiếp (Copyable Dossier)"
                  : "Live Coaching & Commentary Tactical Briefing"}
              </span>
            </h2>
            <button
              type="button"
              id="studio-copy-briefing-btn"
              onClick={() =>
                void copyText(
                  "dossier",
                  lang === "vi" ? desk.briefing_markdown_vi : desk.briefing_markdown_en
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-500/20 border border-emerald-500/35 text-emerald-300 text-xs font-bold hover:bg-emerald-500/30 transition"
            >
              {copiedKey === "dossier" ? (
                <Check className="w-3.5 h-3.5" />
              ) : (
                <Copy className="w-3.5 h-3.5" />
              )}
              <span>
                {copiedKey === "dossier"
                  ? "Copied!"
                  : lang === "vi"
                  ? "Copy Báo Cáo"
                  : "Copy Briefing"}
              </span>
            </button>
          </div>
          <pre className="rounded-xl p-4 bg-slate-950/80 border border-slate-800 text-xs text-slate-300 whitespace-pre-wrap font-mono leading-relaxed">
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
        <main className="max-w-6xl mx-auto px-4 py-10 text-sm text-slate-400">
          Loading Broadcast Studio...
        </main>
      }
    >
      <BroadcastStudioContent />
    </Suspense>
  );
}
