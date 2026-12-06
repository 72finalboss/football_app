"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  Award,
  Clock,
  Crosshair,
  Database,
  Flame,
  PlusCircle,
  Radio,
  Search,
  Tv,
} from "lucide-react";
import { ModelCalibrationModal } from "@/components/analytics/ModelCalibrationModal";
import { CustomMatchModal } from "@/components/match/CustomMatchModal";
import { RealDataImportModal } from "@/components/match/RealDataImportModal";
import { PwaInstallBanner } from "@/components/pwa/PwaInstallBanner";
import { fetchMatches } from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import { formatMinuteDisplay, formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";

type LobbyFilter = "all" | "live" | "knockout" | "replay" | "custom";

export default function LobbyPage() {
  const lang = useMatchStore((s) => s.lang);
  const setLang = useMatchStore((s) => s.setLang);
  const matches = useMatchStore((s) => s.matches);
  const setMatches = useMatchStore((s) => s.setMatches);

  const [customModalOpen, setCustomModalOpen] = useState(false);
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [calibrationOpen, setCalibrationOpen] = useState(false);
  const [filter, setFilter] = useState<LobbyFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");

  const copy = t(lang);

  useEffect(() => {
    let active = true;
    const load = async () => {
      const list = await fetchMatches();
      if (active) setMatches(list);
    };
    void load();
    const timer = setInterval(() => void load(), 4500);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [setMatches]);

  const radarHighlights = useMemo(() => {
    if (matches.length === 0) return null;
    const hottestTension = [...matches].sort(
      (a, b) => (b.radar?.late_goal_tension_10m ?? 0) - (a.radar?.late_goal_tension_10m ?? 0)
    )[0];
    const biggestUpset = [...matches].sort(
      (a, b) => (b.radar?.upset_score ?? 0) - (a.radar?.upset_score ?? 0)
    )[0];
    const topSurge = [...matches].sort(
      (a, b) => (b.radar?.tactical_surge_mult ?? 1) - (a.radar?.tactical_surge_mult ?? 1)
    )[0];
    return { hottestTension, biggestUpset, topSurge };
  }, [matches]);

  const filteredMatches = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return matches.filter((m) => {
      if (filter === "live" && m.mode !== "live" && m.mode !== "external") return false;
      if (filter === "knockout" && !m.knockout?.enabled) return false;
      if (filter === "replay" && m.mode !== "replay") return false;
      if (filter === "custom" && m.mode !== "custom") return false;
      if (q) {
        const hay = `${m.home_team} ${m.away_team} ${m.league_vi} ${m.league_en}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [matches, filter, searchQuery]);

  const STATIC_BUNDLED_IDS = new Set([
    "sb-3943043",
    "sb-3942226",
    "sb-3869685",
    "sb-2302764",
    "sb-18245",
  ]);

  return (
    <main className="max-w-6xl mx-auto px-4 sm:px-6 py-6 sm:py-9 space-y-6">
      {/* Top Header Bar */}
      <header className="flex flex-col lg:flex-row lg:items-end justify-between gap-5 pb-6 border-b border-slate-800/80">
        <div className="space-y-2.5 max-w-2xl">
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-emerald-500/15 border border-emerald-500/35 flex items-center justify-center text-emerald-400">
              <Activity className="w-5 h-5" />
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight text-white">
              {copy.appTitle}
            </h1>
            <span className="px-2 py-0.5 rounded-md bg-emerald-500/15 border border-emerald-500/35 font-mono text-[11px] font-bold text-emerald-300">
              v3.0 · StatsBomb Calibrated
            </span>
          </div>
          <p className="text-sm text-slate-400 leading-relaxed">{copy.appSubtitle}</p>
          <PwaInstallBanner />
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <button
            type="button"
            id="open-real-import-modal-btn"
            onClick={() => setImportModalOpen(true)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-bold hover:bg-emerald-400 transition"
          >
            <Database className="w-4 h-4" />
            <span>{copy.syncLiveBtn}</span>
          </button>

          <button
            type="button"
            id="open-custom-match-modal-btn"
            onClick={() => setCustomModalOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-2.5 rounded-xl surface-subtle text-slate-200 hover:text-white font-semibold transition"
          >
            <PlusCircle className="w-4 h-4 text-emerald-400" />
            <span>{copy.createCustomBtn}</span>
          </button>

          <button
            type="button"
            id="open-calibration-modal-btn"
            onClick={() => setCalibrationOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-2.5 rounded-xl bg-amber-500/12 border border-amber-500/35 text-amber-200 hover:bg-amber-500/20 font-semibold transition"
          >
            <Award className="w-4 h-4 text-amber-400" />
            <span>{copy.calibrationBtn}</span>
          </button>

          <Link
            href="/broadcast"
            id="lobby-broadcast-link"
            className="inline-flex items-center gap-1.5 px-3 py-2.5 rounded-xl bg-sky-500/15 border border-sky-500/35 text-sky-200 hover:bg-sky-500/25 font-semibold transition"
          >
            <Tv className="w-4 h-4 text-sky-400" />
            <span>{copy.broadcastStudioBtn}</span>
          </Link>

          <div
            className="inline-flex rounded-xl p-0.5 surface-subtle"
            role="group"
            aria-label="Language"
          >
            <button
              type="button"
              id="lobby-lang-vi"
              onClick={() => setLang("vi")}
              className={`px-3 py-2 rounded-lg font-bold transition ${
                lang === "vi"
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              VI
            </button>
            <button
              type="button"
              id="lobby-lang-en"
              onClick={() => setLang("en")}
              className={`px-3 py-2 rounded-lg font-bold transition ${
                lang === "en"
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              EN
            </button>
          </div>
        </div>
      </header>

      {/* Match-Day Broadcast Drama, Tactical Pressure Surge & Upset Radar */}
      {radarHighlights && (
        <section
          id="match-day-radar-strip"
          className="surface-card rounded-2xl p-4 space-y-3"
        >
          <div className="flex items-center gap-2 text-xs font-bold text-emerald-300 uppercase tracking-wider">
            <Radio className="w-3.5 h-3.5" />
            <span>{copy.radarTitle}</span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
            {[
              {
                m: radarHighlights.hottestTension,
                title: `⚡ ${copy.next10mTension}`,
                tCls: "text-amber-300",
                bCls: "hover:border-amber-500/40",
                val: formatPct(radarHighlights.hottestTension.radar?.late_goal_tension_10m ?? 0, 0),
                sub: `${radarHighlights.hottestTension.home_short} ${radarHighlights.hottestTension.state.home_goals}–${radarHighlights.hottestTension.state.away_goals} ${radarHighlights.hottestTension.away_short}`,
              },
              {
                m: radarHighlights.topSurge,
                title: `📈 ${lang === "vi" ? "Áp Lực Ép Sân (Bayesian)" : "Peak Tactical Surge (Bayesian)"}`,
                tCls: "text-emerald-400",
                bCls: "hover:border-emerald-500/40",
                val: `×${(radarHighlights.topSurge.radar?.tactical_surge_mult ?? 1).toFixed(2)}`,
                sub: `${radarHighlights.topSurge.radar?.tactical_surge_team || radarHighlights.topSurge.home_short} (${radarHighlights.topSurge.home_short} vs ${radarHighlights.topSurge.away_short})`,
              },
              {
                m: radarHighlights.biggestUpset,
                title: `🔥 ${lang === "vi" ? "Chỉ Số Đảo Chiều / Bất Ngờ" : "Live Upset Watch"}`,
                tCls: "text-orange-400",
                bCls: "hover:border-orange-500/40",
                val: `${Math.round(radarHighlights.biggestUpset.radar?.upset_score ?? 0)}/100`,
                sub: `${radarHighlights.biggestUpset.home_short} vs ${radarHighlights.biggestUpset.away_short}`,
              },
            ].map((item, idx) => {
              const rHref = STATIC_BUNDLED_IDS.has(item.m.match_id)
                ? `/match/${item.m.match_id}`
                : `/match/custom?id=${encodeURIComponent(item.m.match_id)}`;
              return (
                <Link
                  key={idx}
                  href={rHref}
                  className={`rounded-xl p-3 surface-subtle ${item.bCls} transition flex items-center justify-between gap-2`}
                >
                  <div className="min-w-0">
                    <div className={`text-[11px] font-semibold ${item.tCls}`}>{item.title}</div>
                    <div className="font-bold text-white truncate mt-0.5">{item.sub}</div>
                  </div>
                  <div className={`font-mono font-extrabold text-lg shrink-0 ${item.tCls}`}>
                    {item.val}
                  </div>
                </Link>
              );
            })}
          </div>
        </section>
      )}

      {/* Filter Pills + Search Input */}
      <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-1.5">
          {(
            [
              { id: "all", lbl: copy.filterAll },
              { id: "live", lbl: copy.filterLive },
              { id: "knockout", lbl: copy.filterKnockout },
              { id: "replay", lbl: copy.filterReplay },
              { id: "custom", lbl: copy.filterCustom },
            ] as { id: LobbyFilter; lbl: string }[]
          ).map((f) => (
            <button
              key={f.id}
              type="button"
              id={`lobby-filter-${f.id}`}
              onClick={() => setFilter(f.id)}
              className={`px-3 py-1.5 rounded-xl font-semibold transition ${
                filter === f.id
                  ? "bg-emerald-500 text-slate-950"
                  : "surface-subtle text-slate-300 hover:text-white"
              }`}
            >
              {f.lbl}
            </button>
          ))}
        </div>

        <label className="relative flex-1 min-w-[200px] max-w-xs">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            id="lobby-search-input"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder={copy.searchPlaceholder}
            className="w-full rounded-xl pl-8 pr-3 py-2 bg-slate-950/85 border border-slate-800 text-white placeholder:text-slate-500 focus:outline-none focus:border-emerald-500/60"
          />
        </label>
      </div>

      {/* Match Cards Grid */}
      <section className="grid grid-cols-1 md:grid-cols-2 gap-4 sm:gap-5">
        {filteredMatches.map((m) => {
          const href = STATIC_BUNDLED_IDS.has(m.match_id)
            ? `/match/${m.match_id}`
            : `/match/custom?id=${encodeURIComponent(m.match_id)}`;

          const modeBadge = m.auto_polling_seconds
            ? {
                text: `LIVE AUTO ${m.auto_polling_seconds}s`,
                cls: "bg-rose-500/20 text-rose-300 border-rose-500/40",
              }
            : m.knockout?.enabled
            ? { text: copy.knockoutTag, cls: "bg-amber-500/15 text-amber-300 border-amber-500/35" }
            : m.mode === "live"
            ? { text: copy.liveTag, cls: "bg-emerald-500/15 text-emerald-300 border-emerald-500/35" }
            : m.mode === "replay"
            ? { text: copy.replayTag, cls: "bg-slate-700/60 text-slate-200 border-slate-600" }
            : m.mode === "custom"
            ? { text: copy.customTag, cls: "bg-sky-500/15 text-sky-300 border-sky-500/35" }
            : { text: copy.externalTag, cls: "bg-slate-700/60 text-slate-200 border-slate-600" };

          return (
            <Link
              key={m.match_id}
              href={href}
              id={`match-card-${m.match_id}`}
              className="group surface-card rounded-2xl p-5 flex flex-col justify-between gap-4 hover:border-slate-600/80 transition"
            >
              {/* Card Top Meta */}
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="text-slate-400 font-medium truncate">
                  {lang === "vi" ? m.league_vi : m.league_en}
                </span>
                <div className="flex items-center gap-1.5 shrink-0">
                  <span
                    className={`px-2 py-0.5 rounded-md border text-[10px] font-bold tracking-wide ${modeBadge.cls}`}
                  >
                    {modeBadge.text}
                  </span>
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-900 font-mono tabular-nums text-slate-200">
                    <Clock className="w-3 h-3 text-emerald-400" />
                    {formatMinuteDisplay(m.current_minute, m.total_minutes)}
                  </span>
                </div>
              </div>

              {/* Scoreboard Line */}
              <div className="grid grid-cols-12 items-center gap-2">
                <div className="col-span-5 flex items-center gap-2.5 min-w-0">
                  <div className="w-9 h-9 rounded-lg bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center font-mono font-bold text-xs text-emerald-300 shrink-0">
                    {m.home_short}
                  </div>
                  <div className="min-w-0">
                    <div className="font-bold text-white text-sm sm:text-base truncate">
                      {m.home_team}
                    </div>
                    <div className="text-[11px] font-mono text-slate-400 flex items-center gap-1.5">
                      <span>xG {m.live_stats?.home_xg?.toFixed(2) ?? "0.00"}</span>
                      {m.state.home_reds > 0 && (
                        <span className="text-red-400">🟥×{m.state.home_reds}</span>
                      )}
                    </div>
                  </div>
                </div>

                <div className="col-span-2 text-center font-mono font-extrabold text-xl sm:text-2xl tabular-nums text-white">
                  {m.state.home_goals}–{m.state.away_goals}
                </div>

                <div className="col-span-5 flex items-center justify-end gap-2.5 min-w-0 text-right">
                  <div className="min-w-0">
                    <div className="font-bold text-white text-sm sm:text-base truncate">
                      {m.away_team}
                    </div>
                    <div className="text-[11px] font-mono text-slate-400 flex items-center justify-end gap-1.5">
                      {m.state.away_reds > 0 && (
                        <span className="text-red-400">🟥×{m.state.away_reds}</span>
                      )}
                      <span>xG {m.live_stats?.away_xg?.toFixed(2) ?? "0.00"}</span>
                    </div>
                  </div>
                  <div className="w-9 h-9 rounded-lg bg-orange-500/15 border border-orange-500/30 flex items-center justify-center font-mono font-bold text-xs text-orange-300 shrink-0">
                    {m.away_short}
                  </div>
                </div>
              </div>

              {/* 3-Way Probability Strip */}
              <div className="space-y-1.5">
                <div className="grid grid-cols-3 text-xs font-mono tabular-nums">
                  <span className="text-emerald-400 font-semibold">
                    {m.home_short} {formatPct(m.probabilities.home_win)}
                  </span>
                  <span className="text-center text-slate-300">
                    {copy.draw} {formatPct(m.probabilities.draw)}
                  </span>
                  <span className="text-right text-orange-400 font-semibold">
                    {m.away_short} {formatPct(m.probabilities.away_win)}
                  </span>
                </div>
                <div className="w-full h-2 rounded-full overflow-hidden flex bg-slate-900">
                  <div
                    className="h-full bg-emerald-500"
                    style={{ width: `${(m.probabilities.home_win * 100).toFixed(1)}%` }}
                  />
                  <div
                    className="h-full bg-slate-400"
                    style={{ width: `${(m.probabilities.draw * 100).toFixed(1)}%` }}
                  />
                  <div
                    className="h-full bg-orange-500"
                    style={{ width: `${(m.probabilities.away_win * 100).toFixed(1)}%` }}
                  />
                </div>
              </div>

              {/* Exact Scoreline Forecast Pill + Headline CTA */}
              <div className="pt-2 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex flex-wrap items-center gap-1.5">
                  {m.most_likely_score && (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/12 border border-emerald-500/30 font-mono text-[11px] font-bold text-emerald-300">
                      <Crosshair className="w-3 h-3" />
                      <span>
                        {lang === "vi" ? "Dự báo FT #1:" : "#1 FT Score:"}{" "}
                        {m.most_likely_score.score.replace("-", "–")} (
                        {formatPct(m.most_likely_score.probability, 0)})
                      </span>
                    </span>
                  )}
                  {(m.radar?.late_goal_tension_10m ?? 0) >= 0.25 && (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-amber-500/12 border border-amber-500/30 font-mono text-[11px] text-amber-300">
                      <Flame className="w-3 h-3" />
                      <span>10&apos; {formatPct(m.radar.late_goal_tension_10m, 0)}</span>
                    </span>
                  )}
                </div>

                <span className="inline-flex items-center gap-1 font-semibold text-emerald-400 group-hover:translate-x-0.5 transition ml-auto">
                  <span>{copy.openMatch}</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </span>
              </div>
            </Link>
          );
        })}
      </section>

      <CustomMatchModal open={customModalOpen} onClose={() => setCustomModalOpen(false)} />
      <RealDataImportModal open={importModalOpen} onClose={() => setImportModalOpen(false)} />
      <ModelCalibrationModal open={calibrationOpen} onClose={() => setCalibrationOpen(false)} />
    </main>
  );
}
