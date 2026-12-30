"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowUpRight,
  Award,
  ChevronDown,
  Database,
  Plus,
  Search,
  SlidersHorizontal,
  Target,
  Trash2,
  Tv,
} from "lucide-react";
import { ModelCalibrationModal } from "@/components/analytics/ModelCalibrationModal";
import { CustomMatchModal } from "@/components/match/CustomMatchModal";
import { MatchDatesButton } from "@/components/match/MatchDatesButton";
import { RealDataImportModal } from "@/components/match/RealDataImportModal";
import {
  AnimatedNumber,
  EASE_EDITORIAL,
  SPRING_SNAPPY,
  staggerContainerVariants,
  staggerItemVariants,
} from "@/components/motion/MotionPrimitives";
import { ANDROID_APK_URL, PwaInstallBanner } from "@/components/pwa/PwaInstallBanner";
import {
  deleteDeviceMatch,
  fetchLiveFeedStatus,
  fetchMatchList,
  listDeviceMatches,
  type DeviceMatch,
} from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import { liveSignals } from "@/lib/liveSignals";
import {
  byKickoff,
  DEFAULT_DATES,
  kickoffText,
  loadMatchDates,
  saveMatchDates,
  sinceOf,
  type MatchDates,
} from "@/lib/matchDates";
import { matchHref } from "@/lib/matchHref";
import { CALIBRATED } from "@/lib/offline/engine";
import { matchMinuteText } from "@/lib/probabilityFormatters";
import { xgKnown } from "@/lib/xg";
import { useMatchStore } from "@/store/useMatchStore";
import type { LiveFeedStatus } from "@/types/match";

type LobbyFilter = "all" | "live" | "knockout" | "replay" | "custom";

export default function LobbyPage() {
  const lang = useMatchStore((s) => s.lang);
  const setLang = useMatchStore((s) => s.setLang);
  const showProMetrics = useMatchStore((s) => s.showProMetrics);
  const setShowProMetrics = useMatchStore((s) => s.setShowProMetrics);
  const matches = useMatchStore((s) => s.matches);
  const setMatches = useMatchStore((s) => s.setMatches);

  const [customModalOpen, setCustomModalOpen] = useState(false);
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [calibrationOpen, setCalibrationOpen] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  const [filter, setFilter] = useState<LobbyFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [offline, setOffline] = useState(false);
  const [loaded, setLoaded] = useState(false);
  // which dates are listed: read once, after the first render (localStorage); nothing is asked for before
  const [dates, setDates] = useState<MatchDates | null>(null);
  const [feedStatus, setFeedStatus] = useState<LiveFeedStatus | null>(null);
  // this device's own matches: read once (they only change while open), after the first render (localStorage)
  const [deviceMatches, setDeviceMatches] = useState<DeviceMatch[]>([]);
  const toolsRef = useRef<HTMLDivElement | null>(null);

  const copy = t(lang);

  useEffect(() => {
    setDates(loadMatchDates());
  }, []);

  const handleDatesChange = (next: MatchDates) => {
    setDates(next);
    saveMatchDates(next);
  };

  const range = dates?.range;
  useEffect(() => {
    if (range === undefined) return;
    let active = true;
    const load = async () => {
      try {
        const res = await fetchMatchList(sinceOf(range));
        if (!active) return;
        if (!res.offline) setMatches(res.matches); // out of reach: the list loaded before stays
        setOffline(res.offline);
        setLoaded(true);
      } catch (err) {
        console.warn("Match list refresh failed; keeping the previous list.", err);
      }
    };
    void load();
    const timer = setInterval(() => void load(), 4500);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [setMatches, range]);

  useEffect(() => {
    let active = true;
    const loadStatus = async () => {
      const st = await fetchLiveFeedStatus();
      if (active) setFeedStatus(st);
    };
    void loadStatus();
    const statusTimer = setInterval(() => void loadStatus(), 10000);
    return () => {
      active = false;
      clearInterval(statusTimer);
    };
  }, []);

  useEffect(() => {
    setDeviceMatches(listDeviceMatches());
  }, []);

  const handleDeleteDeviceMatch = (id: string) => {
    deleteDeviceMatch(id);
    setDeviceMatches(listDeviceMatches());
  };

  // a replay played on this device shows where this viewer left it
  const listedMatches = useMemo(() => {
    const replays = new Map(deviceMatches.filter((d) => d.match.kind === "replay").map((d) => [d.match.id, d.summary]));
    return matches.map((m) => replays.get(m.match_id) ?? m);
  }, [matches, deviceMatches]);

  // this device's own matches: custom matches, sandboxes, and the replays the server does not list (StatsBomb
  // matches imported here; offline, every replay kept here)
  const ownMatches = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const serverIds = new Set(matches.map((m) => m.match_id));
    return deviceMatches.filter((d) => {
      if (d.match.kind === "replay") {
        if (serverIds.has(d.match.id) || (filter !== "all" && filter !== "replay")) return false;
      } else if (filter !== "all" && filter !== "custom") return false;
      if (!q) return true;
      const m = d.summary;
      return `${m.home_team} ${m.away_team} ${m.league_vi} ${m.league_en}`.toLowerCase().includes(q);
    });
  }, [deviceMatches, matches, filter, searchQuery]);

  useEffect(() => {
    if (!toolsOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (toolsRef.current && !toolsRef.current.contains(e.target as Node)) {
        setToolsOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setToolsOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      window.removeEventListener("keydown", onKey);
    };
  }, [toolsOpen]);

  const radarHighlights = useMemo(() => liveSignals(matches), [matches]);

  const filteredMatches = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return byKickoff(listedMatches, dates?.order ?? DEFAULT_DATES.order).filter((m) => {
      // "Live" means a real fixture in play right now, never a replay
      if (filter === "live" && !(m.mode === "external" && m.status === "live")) return false;
      if (filter === "knockout" && !m.knockout.enabled) return false;
      if (filter === "replay" && m.mode !== "replay") return false;
      if (filter === "custom" && m.mode !== "custom") return false;
      if (q) {
        const hay = `${m.home_team} ${m.away_team} ${m.league_vi} ${m.league_en}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [listedMatches, filter, searchQuery, dates?.order]);

  const filterItems: { id: LobbyFilter; lbl: string }[] = [
    { id: "all", lbl: copy.filterAll },
    { id: "live", lbl: copy.filterLive },
    { id: "knockout", lbl: copy.filterKnockout },
    { id: "replay", lbl: copy.filterReplay },
    { id: "custom", lbl: copy.filterCustom },
  ];

  return (
    <div className="min-h-screen flex flex-col">
      <nav className="sticky top-0 z-30 bg-[#090A0C]/80 backdrop-blur-xl hairline-b">
        <div className="max-w-[1120px] mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2.5 group">
            <span className="w-2 h-2 rounded-full bg-emerald-400 group-hover:scale-125 transition-transform" />
            <span className="text-[15px] font-semibold tracking-tight text-[#F5F6F8]">
              LiveProb
            </span>
            <span className="hidden sm:inline text-xs text-[#646B78] font-mono">
              / StatsBomb
            </span>
          </Link>

          <div className="flex items-center gap-2 text-xs">
            <button
              type="button"
              id="open-real-import-modal-btn"
              onClick={() => setImportModalOpen(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full btn-editorial-primary"
            >
              <Database className="w-3.5 h-3.5" />
              <span>{lang === "vi" ? "Nhập trận" : "Import Match"}</span>
            </button>

            <button
              type="button"
              id="open-custom-match-modal-btn"
              onClick={() => setCustomModalOpen(true)}
              className="hidden sm:inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full btn-editorial-ghost font-medium"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{lang === "vi" ? "Tự tạo" : "Custom"}</span>
            </button>

            {/* Simple / Pro metrics toggle */}
            <div
              className="hidden md:inline-flex relative items-center rounded-full p-0.5 bg-white/[0.04] border border-white/[0.08]"
              role="group"
              aria-label="Metrics Detail Level"
            >
              {(
                [
                  { val: false, id: "lobby-metrics-simple", lbl: copy.simpleMode },
                  { val: true, id: "lobby-metrics-pro", lbl: copy.proMode },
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
                        layoutId="lobby-metrics-pill"
                        transition={SPRING_SNAPPY}
                        className="absolute inset-0 -z-10 rounded-full bg-[#F5F6F8]"
                      />
                    )}
                    {opt.lbl}
                  </button>
                );
              })}
            </div>

            {/* VI / EN toggle */}
            <div
              className="relative inline-flex items-center rounded-full p-0.5 bg-white/[0.04] border border-white/[0.08]"
              role="group"
              aria-label="Language"
            >
              {(["vi", "en"] as const).map((code) => {
                const active = lang === code;
                return (
                  <button
                    key={code}
                    type="button"
                    id={`lobby-lang-${code}`}
                    onClick={() => setLang(code)}
                    className={`relative z-10 px-2.5 py-1 rounded-full font-mono text-[11px] font-semibold transition-colors ${
                      active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId="lobby-lang-pill"
                        transition={SPRING_SNAPPY}
                        className="absolute inset-0 -z-10 rounded-full bg-[#F5F6F8]"
                      />
                    )}
                    {code.toUpperCase()}
                  </button>
                );
              })}
            </div>

            {/* Tools menu */}
            <div className="relative" ref={toolsRef}>
              <button
                type="button"
                id="lobby-tools-menu-btn"
                onClick={() => setToolsOpen((p) => !p)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-full btn-editorial-ghost font-medium"
                aria-expanded={toolsOpen}
              >
                <SlidersHorizontal className="w-3.5 h-3.5" />
                <span className="hidden md:inline">{lang === "vi" ? "Tiện ích" : "Studio"}</span>
                <ChevronDown
                  className={`w-3 h-3 transition-transform duration-200 ${
                    toolsOpen ? "rotate-180" : ""
                  }`}
                />
              </button>

              <AnimatePresence>
                {toolsOpen && (
                  <motion.div
                    initial={{ opacity: 0, y: 8, scale: 0.97 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, y: 6, scale: 0.98 }}
                    transition={SPRING_SNAPPY}
                    id="lobby-tools-popover"
                    className="absolute right-0 mt-2 w-72 rounded-2xl surface-elevated p-2.5 z-40 space-y-1"
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setToolsOpen(false);
                        setCustomModalOpen(true);
                      }}
                      className="sm:hidden w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-left text-xs text-[#E5E7EB] hover:bg-white/[0.06] transition"
                    >
                      <span className="inline-flex items-center gap-2 font-medium">
                        <Plus className="w-3.5 h-3.5 text-[#9CA3AF]" />
                        <span>{copy.createCustomBtn}</span>
                      </span>
                    </button>

                    <button
                      type="button"
                      id="open-calibration-modal-btn"
                      onClick={() => {
                        setToolsOpen(false);
                        setCalibrationOpen(true);
                      }}
                      className="w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-left text-xs text-[#E5E7EB] hover:bg-white/[0.06] transition"
                    >
                      <span className="inline-flex items-center gap-2 font-medium">
                        <Award className="w-3.5 h-3.5 text-emerald-400" />
                        <span>{copy.calibrationBtn}</span>
                      </span>
                      <span className="font-mono text-[10px] text-[#646B78]">
                        AUC {CALIBRATED.backtest_metrics.macro_roc_auc_overall.toFixed(2)}
                      </span>
                    </button>

                    <Link
                      href="/broadcast"
                      id="lobby-broadcast-link"
                      onClick={() => setToolsOpen(false)}
                      className="w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-left text-xs text-[#E5E7EB] hover:bg-white/[0.06] transition"
                    >
                      <span className="inline-flex items-center gap-2 font-medium">
                        <Tv className="w-3.5 h-3.5 text-[#9CA3AF]" />
                        <span>{copy.broadcastStudioBtn}</span>
                      </span>
                      <ArrowUpRight className="w-3.5 h-3.5 text-[#646B78]" />
                    </Link>

                    <Link
                      href="/scorecard"
                      id="lobby-scorecard-link"
                      onClick={() => setToolsOpen(false)}
                      className="w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-left text-xs text-[#E5E7EB] hover:bg-white/[0.06] transition"
                    >
                      <span className="inline-flex items-center gap-2 font-medium">
                        <Target className="w-3.5 h-3.5 text-[#9CA3AF]" />
                        <span>{lang === "vi" ? "Bảng điểm dự báo" : "Prospective scorecard"}</span>
                      </span>
                      <ArrowUpRight className="w-3.5 h-3.5 text-[#646B78]" />
                    </Link>

                    <div className="my-1.5 hairline-t pt-2.5 px-1">
                      <div className="text-[10px] font-mono uppercase tracking-wider text-[#646B78] px-2 mb-2">
                        {lang === "vi" ? "Ứng dụng di động" : "Mobile Distribution"}
                      </div>
                      <PwaInstallBanner compact />
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          </div>
        </div>
      </nav>

      <main className="max-w-[1120px] w-full mx-auto px-4 sm:px-6 py-10 sm:py-14 space-y-10 flex-1">
        <motion.header
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.36, ease: EASE_EDITORIAL }}
          className="space-y-3 max-w-2xl"
        >
          <p className="font-mono text-[11px] uppercase tracking-[0.18em] text-[#646B78]">
            {lang === "vi"
              ? "Định Lượng Chiến Thuật & Tỉ Số Chính Xác · StatsBomb 1,940 Trận (80 Giải)"
              : "Live Football Probability · 1,940 Calibrated Matches & 80 Seasons"}
          </p>
          <h1 className="text-3xl sm:text-[42px] font-light tracking-[-0.03em] leading-[1.1] text-[#F5F6F8]">
            {lang === "vi"
              ? "Phân tích từng phút, dự báo từng tỉ số."
              : "Every minute modeled. Every scoreline quantified."}
          </h1>
          <p className="text-sm text-[#9CA3AF] leading-relaxed max-w-xl">
            {lang === "vi"
              ? "Mô hình Dixon-Coles hiệu chỉnh từ sự kiện StatsBomb thực tế, cập nhật ESPN trực tiếp mỗi 20 giây, thay người cầu thủ thực tế và mô phỏng What-If tức thì."
              : "Calibrated Dixon-Coles exact scorelines, 20-second live ESPN polling, real squad substitutions, geometric shot xG, and interactive counterfactual simulation."}
          </p>
        </motion.header>

        {(offline || (feedStatus && !feedStatus.live_available)) && (
          <div
            role="status"
            className="rounded-xl p-3 bg-amber-500/10 border border-amber-500/25 text-xs text-amber-200 space-y-1"
          >
            {offline ? (
              <p>
                {matches.length > 0
                  ? lang === "vi"
                    ? "Mất kết nối với máy chủ: danh sách dưới đây là của lần tải trước. Trang sẽ tự kết nối lại."
                    : "The server is not answering: the list below is from the last update. This page reconnects by itself."
                  : lang === "vi"
                  ? "Không kết nối được máy chủ nên chưa có trận trực tiếp hay trận mới. Trang sẽ tự kết nối lại. Trong lúc chờ, các trận trên máy này (tự tạo, Sandbox, phát lại đã mở) vẫn chạy ngoại tuyến."
                  : "The server cannot be reached, so there are no live or new matches. This page reconnects by itself. Meanwhile, the matches on this device (custom, sandboxes, replays opened before) run offline."}
              </p>
            ) : (
              <>
                <p className="font-medium">
                  {lang === "vi" ? "Chưa có tỉ số trực tiếp." : "Live scores are unavailable."}
                </p>
                <p className="text-amber-200/80 break-words">
                  {lang === "vi" ? feedStatus?.hint_vi : feedStatus?.hint_en}
                </p>
              </>
            )}
          </div>
        )}

        {/* Match-day radar highlights */}
        {radarHighlights && (
          <motion.section
            id="match-day-radar-strip"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.34, delay: 0.06, ease: EASE_EDITORIAL }}
            className="py-3.5 hairline-t hairline-b flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs"
          >
            <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-[0.14em] text-[#646B78] shrink-0">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
              <span>{lang === "vi" ? "Tín hiệu trực tiếp" : "Live Signals"}</span>
            </div>

            <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
              <Link
                href={matchHref(radarHighlights.hottestTension.match_id)}
                className="group inline-flex items-center gap-2 hover:text-white transition"
              >
                <span className="text-[#646B78]">
                  {lang === "vi" ? "Bàn 10' tới" : "10' Goal Threat"}
                </span>
                <span className="font-medium text-[#E5E7EB] group-hover:text-white">
                  {radarHighlights.hottestTension.home_short}{" "}
                  {radarHighlights.hottestTension.state.home_goals}–
                  {radarHighlights.hottestTension.state.away_goals}{" "}
                  {radarHighlights.hottestTension.away_short}
                </span>
                <span className="font-mono font-semibold text-amber-400">
                  <AnimatedNumber
                    value={radarHighlights.hottestTension.radar.late_goal_tension_10m * 100}
                    decimals={0}
                    suffix="%"
                  />
                </span>
              </Link>

              <span className="hidden md:inline-block w-px h-3.5 bg-white/[0.1]" />

              <Link
                href={matchHref(radarHighlights.topSurge.match_id)}
                className="group inline-flex items-center gap-2 hover:text-white transition"
              >
                <span className="text-[#646B78]">
                  {showProMetrics
                    ? lang === "vi"
                      ? "Áp lực Bayesian"
                      : "Bayesian Surge"
                    : lang === "vi"
                    ? "Đang ép sân"
                    : "Momentum"}
                </span>
                <span className="font-medium text-[#E5E7EB] group-hover:text-white">
                  {radarHighlights.topSurge.radar.tactical_surge_team ||
                    radarHighlights.topSurge.home_short}
                </span>
                {showProMetrics && (
                  <span className="font-mono font-semibold text-emerald-400">
                    ×
                    <AnimatedNumber
                      value={radarHighlights.topSurge.radar.tactical_surge_mult}
                      decimals={2}
                    />
                  </span>
                )}
              </Link>

              <span className="hidden md:inline-block w-px h-3.5 bg-white/[0.1]" />

              <Link
                href={matchHref(radarHighlights.biggestUpset.match_id)}
                className="group inline-flex items-center gap-2 hover:text-white transition"
              >
                <span className="text-[#646B78]">
                  {lang === "vi" ? "Đảo chiều" : "Upset Index"}
                </span>
                <span className="font-medium text-[#E5E7EB] group-hover:text-white">
                  {radarHighlights.biggestUpset.home_short} vs{" "}
                  {radarHighlights.biggestUpset.away_short}
                </span>
                <span className="font-mono font-semibold text-[#F5F6F8]">
                  <AnimatedNumber
                    value={radarHighlights.biggestUpset.radar.upset_score}
                    decimals={0}
                  />
                  <span className="text-[#646B78]">/100</span>
                </span>
              </Link>
            </div>
          </motion.section>
        )}

        {/* Filters and search */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 hairline-b">
          <div className="flex items-center gap-5 overflow-x-auto no-scrollbar">
            {filterItems.map((f) => {
              const active = filter === f.id;
              return (
                <button
                  key={f.id}
                  type="button"
                  id={`lobby-filter-${f.id}`}
                  onClick={() => setFilter(f.id)}
                  className={`relative pb-3 text-xs font-medium whitespace-nowrap transition-colors ${
                    active ? "text-[#F5F6F8]" : "text-[#646B78] hover:text-[#D1D5DB]"
                  }`}
                >
                  {f.lbl}
                  {active && (
                    <motion.span
                      layoutId="lobby-filter-underline"
                      transition={SPRING_SNAPPY}
                      className="absolute left-0 right-0 bottom-0 h-[1.5px] bg-[#F5F6F8]"
                    />
                  )}
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-5 pb-2.5 sm:pb-2">
            <MatchDatesButton dates={dates ?? DEFAULT_DATES} onChange={handleDatesChange} lang={lang} />
            <label className="relative flex-1 min-w-0 sm:flex-none sm:w-56">
              <Search className="w-3.5 h-3.5 text-[#646B78] absolute left-0 top-1" />
              <input
                type="text"
                id="lobby-search-input"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={copy.searchPlaceholder}
                className="w-full pl-6 pr-2 py-0.5 bg-transparent text-xs text-[#F5F6F8] placeholder:text-[#646B78] focus:outline-none"
              />
            </label>
          </div>
        </div>

        {/* This device's own matches: nobody else sees them */}
        {ownMatches.length > 0 && (
          <section id="device-matches" className="space-y-2.5">
            <div className="flex items-baseline justify-between gap-3">
              <h2 className="text-[11px] font-mono uppercase tracking-[0.14em] text-[#646B78]">
                {lang === "vi" ? "Trên máy này" : "On this device"}
              </h2>
              <span className="text-[11px] text-[#646B78]">
                {lang === "vi" ? "Chỉ bạn thấy các trận này" : "Only you see these"}
              </span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              {ownMatches.map(({ match: lm, summary: m }) => (
                <div
                  key={lm.id}
                  id={`device-match-${lm.id}`}
                  className="surface-card rounded-xl px-4 py-3 flex items-center gap-3 text-xs"
                >
                  <Link href={matchHref(lm.id)} className="flex-1 min-w-0 flex items-center gap-3 group">
                    <span className="font-mono text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-violet-400/15 text-violet-200 shrink-0">
                      {lm.kind === "sandbox"
                        ? "Sandbox"
                        : lm.kind === "replay"
                        ? "StatsBomb"
                        : lang === "vi"
                        ? "Tự tạo"
                        : "Custom"}
                    </span>
                    <span className="truncate text-[#E5E7EB] group-hover:text-white">
                      {m.home_team}{" "}
                      <span className="font-mono tabular-nums text-[#F5F6F8]">
                        {m.state.home_goals}–{m.state.away_goals}
                      </span>{" "}
                      {m.away_team}
                    </span>
                    <span className="font-mono tabular-nums text-[#9CA3AF] shrink-0">
                      {matchMinuteText(m)}
                    </span>
                    <span className="hidden sm:inline font-mono tabular-nums text-[#646B78] shrink-0">
                      {Math.round(m.probabilities.home_win * 100)}/{Math.round(m.probabilities.draw * 100)}/
                      {Math.round(m.probabilities.away_win * 100)}
                    </span>
                  </Link>
                  <button
                    type="button"
                    id={`delete-device-match-${lm.id}`}
                    onClick={() => handleDeleteDeviceMatch(lm.id)}
                    aria-label={lang === "vi" ? "Xóa khỏi máy này" : "Delete from this device"}
                    title={lang === "vi" ? "Xóa khỏi máy này" : "Delete from this device"}
                    className="p-1.5 rounded-full btn-editorial-ghost text-[#9CA3AF] hover:text-rose-300 shrink-0"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </section>
        )}

        {loaded && !offline && filteredMatches.length === 0 && ownMatches.length === 0 && (
          <div id="no-matches" className="py-6 text-center text-xs text-[#9CA3AF] space-y-3">
            <p>{lang === "vi" ? "Không có trận nào phù hợp." : "No matches fit."}</p>
            {/* other tabs do not depend on the dates */}
            {range !== "all" && (filter === "all" || filter === "knockout") && (
              <button
                type="button"
                id="show-all-dates-btn"
                onClick={() => handleDatesChange({ ...(dates ?? DEFAULT_DATES), range: "all" })}
                className="px-3.5 py-2 rounded-full btn-editorial-ghost font-medium"
              >
                {lang === "vi" ? "Tìm trong tất cả các ngày" : "Look in all dates"}
              </button>
            )}
          </div>
        )}

        {/* Match cards */}
        <motion.section
          variants={staggerContainerVariants}
          initial="hidden"
          animate="visible"
          className="grid grid-cols-1 md:grid-cols-2 gap-4 sm:gap-5"
        >
          {filteredMatches.map((m) => {
            const statusLabel = m.auto_polling_seconds
              ? m.feed_stale_seconds
                ? `LIVE · ${Math.max(1, Math.round(m.feed_stale_seconds / 60))}m OLD`
                : `LIVE · ${m.auto_polling_seconds}s`
              : m.called_off
              ? `${copy.calledOff[m.called_off]}${m.kickoff ? ` · ${kickoffText(m.kickoff, lang)}` : ""}`
              : m.kickoff
              ? `${m.knockout.enabled ? "KNOCKOUT · " : ""}${kickoffText(m.kickoff, lang)}`
              : m.knockout.enabled
              ? "KNOCKOUT"
              : m.mode === "custom"
              ? "CUSTOM"
              : "STATSBOMB";

            return (
              <motion.div
                key={m.match_id}
                variants={staggerItemVariants}
                whileHover={{ y: -2 }}
                transition={SPRING_SNAPPY}
              >
                <Link
                  href={matchHref(m.match_id)}
                  id={`match-card-${m.match_id}`}
                  className="group surface-card hover:border-white/[0.16] rounded-2xl p-5 sm:p-6 flex flex-col justify-between gap-6 transition-colors h-full"
                >
                  <div className="flex items-center justify-between gap-3 text-[11px]">
                    <span className="text-[#9CA3AF] truncate">
                      {lang === "vi" ? m.league_vi : m.league_en}
                    </span>
                    <div className="flex items-center gap-2.5 shrink-0 font-mono tabular-nums">
                      <span className="text-[10px] tracking-wider text-[#646B78]">
                        {statusLabel}
                      </span>
                      <span className="inline-flex items-center gap-1.5 text-[#F5F6F8]">
                        {m.status === "live" && (
                          <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                        )}
                        {matchMinuteText(m)}
                      </span>
                    </div>
                  </div>

                  <div className="grid grid-cols-12 items-center gap-2">
                    <div className="col-span-5 min-w-0">
                      <div className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] truncate">
                        {m.home_team}
                      </div>
                      {(showProMetrics || m.state.home_reds > 0) && (
                        <div className="mt-1 flex items-center gap-2 text-[11px] font-mono text-[#646B78] tabular-nums">
                          {showProMetrics && <span>xG {xgKnown(m.live_stats, m.state) ? m.live_stats.home_xg.toFixed(2) : "—"}</span>}
                          {m.state.home_reds > 0 && (
                            <span className="text-rose-400">RC ×{m.state.home_reds}</span>
                          )}
                        </div>
                      )}
                    </div>

                    <div className="col-span-2 text-center font-mono text-2xl sm:text-3xl font-light tracking-tight tabular-nums text-[#F5F6F8]">
                      {m.state.home_goals}
                      <span className="text-[#4B5260] mx-0.5">–</span>
                      {m.state.away_goals}
                    </div>

                    <div className="col-span-5 min-w-0 text-right">
                      <div className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] truncate">
                        {m.away_team}
                      </div>
                      {(showProMetrics || m.state.away_reds > 0) && (
                        <div className="mt-1 flex items-center justify-end gap-2 text-[11px] font-mono text-[#646B78] tabular-nums">
                          {m.state.away_reds > 0 && (
                            <span className="text-rose-400">RC ×{m.state.away_reds}</span>
                          )}
                          {showProMetrics && <span>xG {xgKnown(m.live_stats, m.state) ? m.live_stats.away_xg.toFixed(2) : "—"}</span>}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Win / draw / loss probabilities */}
                  <div className="space-y-2">
                    <div className="grid grid-cols-3 text-[11px] font-mono tabular-nums">
                      <span className="text-emerald-400">
                        {m.home_short}{" "}
                        <AnimatedNumber value={m.probabilities.home_win * 100} decimals={1} suffix="%" />
                      </span>
                      <span className="text-center text-[#9CA3AF]">
                        <AnimatedNumber value={m.probabilities.draw * 100} decimals={1} suffix="%" />
                      </span>
                      <span className="text-right text-amber-400">
                        {m.away_short}{" "}
                        <AnimatedNumber value={m.probabilities.away_win * 100} decimals={1} suffix="%" />
                      </span>
                    </div>

                    <div className="w-full h-[3px] rounded-full overflow-hidden flex bg-white/[0.06] gap-[2px]">
                      <motion.div
                        className="h-full bg-emerald-400 rounded-l-full"
                        animate={{ width: `${(m.probabilities.home_win * 100).toFixed(2)}%` }}
                        transition={SPRING_SNAPPY}
                      />
                      <motion.div
                        className="h-full bg-white/35"
                        animate={{ width: `${(m.probabilities.draw * 100).toFixed(2)}%` }}
                        transition={SPRING_SNAPPY}
                      />
                      <motion.div
                        className="h-full bg-amber-400 rounded-r-full"
                        animate={{ width: `${(m.probabilities.away_win * 100).toFixed(2)}%` }}
                        transition={SPRING_SNAPPY}
                      />
                    </div>
                  </div>

                  <div className="pt-3.5 hairline-t flex items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-3 font-mono text-[11px] tabular-nums">
                      {m.most_likely_score && (
                        <span className="text-[#9CA3AF]">
                          {lang === "vi" ? "Tỉ số FT #1" : "#1 FT"}{" "}
                          <strong className="text-[#F5F6F8] font-semibold">
                            {m.most_likely_score.score.replace("-", "–")}
                          </strong>{" "}
                          <span className="text-emerald-400">
                            ({Math.round(m.most_likely_score.probability * 100)}%)
                          </span>
                        </span>
                      )}
                      {/* a goal in the next 10 minutes is likelier than in an average 10 minutes of this match */}
                      {m.radar.tags.includes("goal_tension") && (
                        <span className="text-amber-400/90">
                          10&apos; {Math.round(m.radar.late_goal_tension_10m * 100)}%
                        </span>
                      )}
                    </div>

                    <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[#9CA3AF] group-hover:text-[#F5F6F8] transition-colors">
                      <span>{lang === "vi" ? "Mở" : "Open"}</span>
                      <ArrowUpRight className="w-3.5 h-3.5 transition-transform duration-200 group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
                    </span>
                  </div>
                </Link>
              </motion.div>
            );
          })}
        </motion.section>
      </main>

      <footer className="max-w-[1120px] w-full mx-auto px-4 sm:px-6 py-6 hairline-t flex flex-wrap items-center justify-between gap-3 text-[11px] text-[#646B78]">
        <span>LiveProb · Dixon-Coles · StatsBomb Open Data Calibration</span>
        <div className="flex items-center gap-4">
          <button
            type="button"
            onClick={() => setCalibrationOpen(true)}
            className="hover:text-[#F5F6F8] transition-colors"
          >
            {copy.calibrationBtn}
          </button>
          <Link href="/broadcast" className="hover:text-[#F5F6F8] transition-colors">
            OBS Studio
          </Link>
          <Link href="/scorecard" className="hover:text-[#F5F6F8] transition-colors">
            {lang === "vi" ? "Bảng điểm dự báo" : "Scorecard"}
          </Link>
          <a
            href={ANDROID_APK_URL}
            className="hover:text-[#F5F6F8] transition-colors"
          >
            Android .APK
          </a>
        </div>
      </footer>

      <CustomMatchModal open={customModalOpen} onClose={() => setCustomModalOpen(false)} />
      <RealDataImportModal open={importModalOpen} onClose={() => setImportModalOpen(false)} />
      <ModelCalibrationModal open={calibrationOpen} onClose={() => setCalibrationOpen(false)} />
    </div>
  );
}
