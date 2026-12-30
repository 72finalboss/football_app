"use client";

import React, { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import { Database, Globe, Link2, RefreshCw, Search, X } from "lucide-react";
import {
  EASE_EDITORIAL,
  MotionModal,
  SPRING_SNAPPY,
} from "@/components/motion/MotionPrimitives";
import {
  bundledStatsBombSeasons,
  fetchLiveFeedStatus,
  fetchMatchList,
  fetchStatsBombCatalog,
  fetchStatsBombCompetitions,
  fetchSyncCompetitions,
  importEspnMatch,
  importStatsBombMatch,
  syncExternalMatches,
} from "@/lib/apiClient";
import { loadMatchDates, sinceOf } from "@/lib/matchDates";
import { matchHref } from "@/lib/matchHref";
import { useMatchStore } from "@/store/useMatchStore";
import type { StatsBombCatalogEntry, StatsBombSeasonEntry, SyncCompetition } from "@/types/match";

interface RealDataImportModalProps {
  open: boolean;
  onClose: () => void;
}

export function RealDataImportModal({ open, onClose }: RealDataImportModalProps) {
  const router = useRouter();
  const lang = useMatchStore((s) => s.lang);
  const setMatches = useMatchStore((s) => s.setMatches);
  const setFullState = useMatchStore((s) => s.setFullState);

  const [tab, setTab] = useState<"espn_url" | "multi_sync" | "statsbomb">("espn_url");
  const [espnInput, setEspnInput] = useState("");
  // the competitions come from the backend's competition table; null selection = its default selection
  const [competitions, setCompetitions] = useState<SyncCompetition[] | null>(null);
  const [compsFailed, setCompsFailed] = useState(false);
  const [selectedSlugs, setSelectedSlugs] = useState<string[] | null>(null);
  const [espnFilter, setEspnFilter] = useState("");
  const [matchDate, setMatchDate] = useState("");

  const [sbSeasons, setSbSeasons] = useState<StatsBombSeasonEntry[]>(() =>
    bundledStatsBombSeasons()
  );
  const [sbSeasonKey, setSbSeasonKey] = useState("55:282");
  const [sbSeasonSearch, setSbSeasonSearch] = useState("");
  // one value, so "loading" always ends, and a failed load is not taken for a season without matches
  const [sbCatalog, setSbCatalog] = useState<StatsBombCatalogEntry[] | "loading" | "failed">([]);
  const [sbRetries, setSbRetries] = useState(0);
  const [sbSearch, setSbSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    if (!open || tab !== "statsbomb") return;
    let active = true;
    void fetchStatsBombCompetitions()
      .then((items) => {
        if (active && items.length > 0) {
          setSbSeasons(items);
        }
      })
      .catch((err: unknown) => console.warn("StatsBomb season list failed to load.", err));
    return () => {
      active = false;
    };
  }, [open, tab]);

  const filteredSeasons = useMemo(() => {
    const q = sbSeasonSearch.trim().toLowerCase();
    return q
      ? sbSeasons.filter((s) =>
          `${s.label} ${s.country_name} ${s.competition_name} ${s.season_name} ${s.competition_gender}`
            .toLowerCase()
            .includes(q)
        )
      : sbSeasons;
  }, [sbSeasons, sbSeasonSearch]);
  // the season shown: the one picked, or the filter's first match when it leaves that one out
  const seasonKey = (s: StatsBombSeasonEntry) => `${s.competition_id}:${s.season_id}`;
  const activeSeason = filteredSeasons.find((s) => seasonKey(s) === sbSeasonKey) ?? filteredSeasons[0];
  const activeSeasonKey = activeSeason ? seasonKey(activeSeason) : "";

  // an error belongs to what was tried: another tab, or the window opened again, starts clean
  useEffect(() => setErrorMsg(""), [open, tab]);

  useEffect(() => {
    if (!open || tab !== "statsbomb") return;
    setSbCatalog(activeSeasonKey ? "loading" : []);
    if (!activeSeasonKey) return;
    const [competitionId, seasonId] = activeSeasonKey.split(":").map(Number);
    let active = true;
    // the filter picks a season at each key pressed: only the one it settles on is fetched
    const timer = setTimeout(() => {
      void fetchStatsBombCatalog(competitionId, seasonId)
        .then((items) => {
          if (active) setSbCatalog(items);
        })
        .catch((err: unknown) => {
          console.warn("StatsBomb match catalog failed to load.", err);
          if (active) setSbCatalog("failed");
        });
    }, 250);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [open, tab, activeSeasonKey, sbRetries]);

  useEffect(() => {
    if (!open || competitions) return;
    let active = true;
    void fetchSyncCompetitions().then((items) => {
      if (!active) return;
      if (items) setCompetitions(items);
      else setCompsFailed(true);
    });
    return () => {
      active = false;
    };
  }, [open, competitions]);

  const comps = competitions ?? [];
  const nLabel = competitions ? `${competitions.length} ` : "";
  const compName = (c: SyncCompetition) => (lang === "vi" ? c.name_vi : c.name_en);
  const selected = selectedSlugs ?? comps.filter((c) => c.default_selected).map((c) => c.slug);
  const pick = (keep: (c: SyncCompetition) => boolean) => setSelectedSlugs(comps.filter(keep).map((c) => c.slug));

  const toggleSlug = (slug: string) => {
    setSelectedSlugs(selected.includes(slug) ? selected.filter((s) => s !== slug) : [...selected, slug]);
  };

  const filteredEspnComps = useMemo(() => {
    const all = competitions ?? [];
    const q = espnFilter.trim().toLowerCase();
    if (!q) return all;
    return all.filter((c) => `${c.name_en} ${c.name_vi} ${c.slug}`.toLowerCase().includes(q));
  }, [espnFilter, competitions]);

  const handleImportEspn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!espnInput.trim() || busy) return;
    setBusy(true);
    setErrorMsg("");
    try {
      const res = await importEspnMatch(espnInput.trim());
      const imported = res.data;
      if (!imported) {
        setErrorMsg(
          res.error && !res.error.startsWith("Could not resolve")
            ? res.error
            : lang === "vi"
            ? "Không tìm thấy trận đấu ESPN từ mã ID / URL này. Hãy kiểm tra lại gameId."
            : "Could not resolve an ESPN soccer match from that ID or URL."
        );
        return;
      }
      setFullState(imported);
      onClose();
      router.push(`/match/custom?id=${encodeURIComponent(imported.match.match_id)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleMultiSync = async () => {
    setBusy(true);
    setErrorMsg("");
    try {
      const ymd = matchDate ? matchDate.replace(/-/g, "") : undefined;
      const res = await syncExternalMatches({
        leagues: selected.length > 0 ? selected : undefined,
        date: ymd,
      });
      if (!res.data) {
        setErrorMsg(res.error ?? (lang === "vi" ? "Đồng bộ thất bại." : "Sync failed."));
        return;
      }
      const external = res.data.filter((m) => m.mode === "external").length;
      // the home screen: the shared list plus what this device follows, now including what this sync found
      const list = await fetchMatchList(sinceOf(loadMatchDates().range));
      if (!list.offline) setMatches(list.matches);
      if (external === 0) {
        const status = await fetchLiveFeedStatus();
        const hint = status ? (lang === "vi" ? status.hint_vi : status.hint_en) : null;
        setErrorMsg(
          hint ??
            (lang === "vi"
              ? "Không có trận nào của các giải đã chọn trong ngày này."
              : "No fixtures for the selected competitions on that day.")
        );
        return;
      }
      onClose();
    } finally {
      setBusy(false);
    }
  };

  const handleImportStatsBomb = async (entry: StatsBombCatalogEntry) => {
    setBusy(true);
    setErrorMsg("");
    try {
      // played and kept on this device (a bundled replay opens straight away: the app has it)
      if (entry.is_bundled) {
        onClose();
        router.push(matchHref(`sb-${entry.statsbomb_match_id}`));
        return;
      }
      const res = await importStatsBombMatch({
        statsbomb_match_id: entry.statsbomb_match_id,
        competition_id: entry.competition_id,
        season_id: entry.season_id,
      });
      if (!res.data) {
        const busy = res.error?.startsWith("statsbomb_busy");
        setErrorMsg(
          busy
            ? lang === "vi"
              ? "Máy chủ đang chuẩn bị một trận khác. Hãy thử lại sau một phút."
              : "The server is preparing another match. Try again in a minute."
            : (lang === "vi" ? "Không nhập được trận StatsBomb: " : "StatsBomb import failed: ") + (res.error ?? "")
        );
        return;
      }
      onClose();
      router.push(matchHref(res.data));
    } finally {
      setBusy(false);
    }
  };

  const filteredSb = (typeof sbCatalog === "string" ? [] : sbCatalog).filter((c) => {
    const q = sbSearch.trim().toLowerCase();
    if (!q) return true;
    return `${c.home_team} ${c.away_team} ${c.stage} ${c.match_date}`.toLowerCase().includes(q);
  });

  const tabs: { id: "espn_url" | "multi_sync" | "statsbomb"; domId: string; label: string; icon: React.ReactNode }[] = [
    { id: "espn_url", domId: "import-tab-espn-url", label: "ESPN ID / URL", icon: <Link2 className="w-3.5 h-3.5" /> },
    {
      id: "multi_sync",
      domId: "import-tab-multi-sync",
      label: lang === "vi" ? `${nLabel}Giải & Ngày` : `${nLabel}Leagues & Date`,
      icon: <Globe className="w-3.5 h-3.5" />,
    },
    {
      id: "statsbomb",
      domId: "import-tab-statsbomb",
      label: `StatsBomb (${sbSeasons.length})`,
      icon: <Database className="w-3.5 h-3.5" />,
    },
  ];

  return (
    <MotionModal open={open} onClose={onClose} id="real-data-import-modal" maxWidthClass="max-w-2xl">
      <div className="space-y-5">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold tracking-tight text-[#F5F6F8]">
              {lang === "vi"
                ? "Nhập trận đấu thực tế"
                : "Import Any Real Football Match"}
            </h2>
            <p className="text-xs text-[#9CA3AF] mt-1">
              {lang === "vi"
                ? `${nLabel}giải đấu ESPN toàn cầu (polling 20s) + kho Hudl/StatsBomb 80 mùa giải (3,961 trận đấu).`
                : `${nLabel}global ESPN competitions (20s live polling) + 80 Hudl/StatsBomb Open Data seasons (3,961 matches).`}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="p-2 rounded-full text-[#9CA3AF] hover:text-white hover:bg-white/[0.06] transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-white/[0.03] border border-white/[0.07] text-xs">
          {tabs.map((item) => {
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                id={item.domId}
                onClick={() => setTab(item.id)}
                className={`relative z-10 py-2 px-2 rounded-lg font-medium inline-flex items-center justify-center gap-1.5 transition-colors ${
                  active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="import-modal-tab-pill"
                    transition={SPRING_SNAPPY}
                    className="absolute inset-0 -z-10 rounded-lg bg-[#F5F6F8]"
                  />
                )}
                {item.icon}
                <span className="truncate">{item.label}</span>
              </button>
            );
          })}
        </div>

        {errorMsg && (
          <div className="rounded-xl p-3 bg-rose-500/10 border border-rose-500/25 text-xs text-rose-300">
            {errorMsg}
          </div>
        )}

        <AnimatePresence mode="wait">
          {tab === "espn_url" && (
            <motion.form
              key="espn_url"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
              onSubmit={(e) => void handleImportEspn(e)}
              className="space-y-4 text-xs"
            >
              <label className="block space-y-2">
                <span className="text-[#D1D5DB] font-medium">
                  {lang === "vi"
                    ? "Dán đường dẫn trận đấu ESPN hoặc mã gameId:"
                    : "Paste any ESPN Soccer Match URL or numeric Event ID:"}
                </span>
                <input
                  type="text"
                  id="espn-url-or-id-input"
                  value={espnInput}
                  onChange={(e) => setEspnInput(e.target.value)}
                  placeholder="https://www.espn.com/soccer/match/_/gameId/704279/... or 704279"
                  className="w-full rounded-xl px-3.5 py-2.5 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78] font-mono focus:outline-none focus:border-white/30 transition"
                />
              </label>

              <div className="py-3 hairline-t hairline-b text-[11px] text-[#9CA3AF] space-y-1.5 leading-relaxed">
                <p>
                  {lang === "vi"
                    ? "• Tự động lấy đội hình 20+ cầu thủ, bàn thắng, thẻ đỏ, thống kê trận & BXH giải đấu để tính λ₀."
                    : "• Automatically extracts 20+ squad rosters, goals, red cards, boxscore stats & league standings priors (λ₀)."}
                </p>
                <p>
                  {lang === "vi"
                    ? "• Trận đang LIVE tự động làm mới mỗi 20 giây (cache Redis 1 giờ chỉ áp dụng cho lịch chưa đá / đã kết thúc)."
                    : "• LIVE in-play matches auto-poll every 20 seconds (1-hour Redis cache applies only to finished/scheduled games)."}
                </p>
              </div>

              <button
                type="submit"
                id="submit-espn-import-btn"
                disabled={busy || !espnInput.trim()}
                className="w-full py-2.5 rounded-xl btn-editorial-primary disabled:opacity-40"
              >
                {busy
                  ? lang === "vi"
                    ? "Đang tải dữ liệu..."
                    : "Importing ESPN Match..."
                  : lang === "vi"
                  ? "Nhập trận đấu & Mở phòng phân tích"
                  : "Import Match & Open Tactical Room"}
              </button>
            </motion.form>
          )}

          {tab === "multi_sync" && (
            <motion.div
              key="multi_sync"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
              className="space-y-3 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="relative flex-1 min-w-[180px]">
                  <Search className="w-3.5 h-3.5 text-[#646B78] absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    id="espn-league-search"
                    value={espnFilter}
                    onChange={(e) => setEspnFilter(e.target.value)}
                    placeholder={lang === "vi" ? `Lọc trong ${nLabel}giải đấu...` : `Search ${nLabel}leagues...`}
                    className="w-full rounded-xl pl-8 pr-3 py-1.5 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78] focus:outline-none focus:border-white/30"
                  />
                </div>
                <div className="flex flex-wrap gap-1.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() =>
                      pick((c) => c.group === "top5" || c.slug === "uefa.champions" || c.slug === "uefa.europa")
                    }
                    className="px-2.5 py-1 rounded-full btn-editorial-ghost"
                  >
                    Top 5 + UCL
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      // European club competitions only (uefa.euro / uefa.nations are national-team ones)
                      pick((c) => c.group === "top5" || c.group === "euro_club" || (c.group === "cups_global" && c.slug.startsWith("uefa.")))
                    }
                    className="px-2.5 py-1 rounded-full btn-editorial-ghost"
                  >
                    {lang === "vi" ? "Châu Âu" : "Europe"}
                  </button>
                  <button
                    type="button"
                    onClick={() => pick((c) => c.group === "americas_asia")}
                    className="px-2.5 py-1 rounded-full btn-editorial-ghost"
                  >
                    MLS / LatAm / Asia
                  </button>
                  <button
                    type="button"
                    onClick={() => pick(() => true)}
                    className="px-2.5 py-1 rounded-full btn-editorial-ghost text-emerald-400"
                  >
                    {`All ${nLabel}`.trim()}
                  </button>
                </div>
              </div>

              <div className="max-h-56 overflow-y-auto pr-1 grid grid-cols-2 sm:grid-cols-3 gap-2">
                {!competitions && (
                  <p className="col-span-full text-[#646B78] py-2">
                    {compsFailed
                      ? lang === "vi"
                        ? "Không tải được danh sách giải: máy chủ không phản hồi."
                        : "Competition list unavailable: the backend did not answer."
                      : lang === "vi"
                      ? "Đang tải danh sách giải..."
                      : "Loading competitions..."}
                  </p>
                )}
                {filteredEspnComps.map((c) => {
                  const checked = selected.includes(c.slug);
                  return (
                    <button
                      key={c.slug}
                      type="button"
                      onClick={() => toggleSlug(c.slug)}
                      className={`px-2.5 py-2 rounded-xl border text-left font-medium transition-all ${
                        checked
                          ? "bg-white/[0.09] border-white/[0.24] text-[#F5F6F8]"
                          : "bg-white/[0.02] border-white/[0.06] text-[#9CA3AF] hover:text-white hover:border-white/[0.14]"
                      }`}
                    >
                      <span className="inline-flex items-center gap-2 w-full">
                        <span
                          className={`w-1.5 h-1.5 rounded-full shrink-0 transition-colors ${
                            checked ? "bg-emerald-400" : "bg-white/20"
                          }`}
                        />
                        <span className="truncate">{compName(c)}</span>
                      </span>
                    </button>
                  );
                })}
              </div>

              <label className="block space-y-1.5">
                <span className="text-[#9CA3AF]">
                  {lang === "vi"
                    ? "Ngày thi đấu tùy chọn (để trống = hôm nay / đang đá):"
                    : "Optional Matchday Date (leave blank for today / live):"}
                </span>
                <input
                  type="date"
                  id="sync-date-input"
                  value={matchDate}
                  onChange={(e) => setMatchDate(e.target.value)}
                  className="w-full sm:w-60 rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] font-mono focus:outline-none focus:border-white/30"
                />
              </label>

              <button
                type="button"
                id="run-multi-league-sync-btn"
                disabled={busy}
                onClick={() => void handleMultiSync()}
                className="w-full py-2.5 rounded-xl btn-editorial-primary inline-flex items-center justify-center gap-2 disabled:opacity-40"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} />
                <span>
                  {lang === "vi"
                    ? `Đồng bộ ${selected.length} giải đấu vào sảnh`
                    : `Sync ${selected.length} Competitions to Lobby`}
                </span>
              </button>
            </motion.div>
          )}

          {tab === "statsbomb" && (
            <motion.div
              key="statsbomb"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
              className="space-y-3 text-xs"
            >
              <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
                <div className="relative sm:col-span-4">
                  <Search className="w-3.5 h-3.5 text-[#646B78] absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    id="statsbomb-season-filter"
                    value={sbSeasonSearch}
                    onChange={(e) => setSbSeasonSearch(e.target.value)}
                    placeholder={lang === "vi" ? `Lọc ${sbSeasons.length} mùa...` : `Filter ${sbSeasons.length} seasons...`}
                    className="w-full rounded-xl pl-8 pr-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78] focus:outline-none focus:border-white/30"
                  />
                </div>
                <select
                  id="statsbomb-season-select"
                  value={activeSeasonKey}
                  onChange={(e) => setSbSeasonKey(e.target.value)}
                  className="sm:col-span-4 rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] font-medium focus:outline-none focus:border-white/30"
                >
                  {filteredSeasons.map((s) => (
                    <option
                      key={`${s.competition_id}:${s.season_id}`}
                      value={`${s.competition_id}:${s.season_id}`}
                    >
                      {s.is_featured ? "★ " : ""}
                      {s.label}
                      {s.competition_gender === "female" ? " (W)" : ""}
                    </option>
                  ))}
                </select>
                <div className="relative sm:col-span-4">
                  <Search className="w-3.5 h-3.5 text-[#646B78] absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    id="statsbomb-match-search"
                    value={sbSearch}
                    onChange={(e) => setSbSearch(e.target.value)}
                    placeholder={lang === "vi" ? "Tìm đội / vòng..." : "Filter match / stage..."}
                    className="w-full rounded-xl pl-8 pr-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78] focus:outline-none focus:border-white/30"
                  />
                </div>
              </div>

              <div className="max-h-72 overflow-y-auto divide-y divide-white/[0.06] pr-1">
                {filteredSb.length === 0 && (
                  <div className="py-2.5 flex items-center justify-between gap-3 text-[#646B78]">
                    <p role="status">
                      {sbCatalog === "loading"
                        ? lang === "vi"
                          ? "Đang tải danh sách trận..."
                          : "Loading matches..."
                        : sbCatalog === "failed"
                        ? lang === "vi"
                          ? "Không tải được danh sách trận."
                          : "The match list could not be loaded."
                        : lang === "vi"
                        ? "Không có trận nào."
                        : "No matches."}
                    </p>
                    {sbCatalog === "failed" && (
                      <button
                        type="button"
                        id="statsbomb-retry-btn"
                        onClick={() => setSbRetries(sbRetries + 1)}
                        className="px-3 py-1.5 rounded-full btn-editorial-ghost text-[11px] font-medium shrink-0"
                      >
                        {lang === "vi" ? "Thử lại" : "Try again"}
                      </button>
                    )}
                  </div>
                )}
                {filteredSb.map((item) => (
                  <div
                    key={item.statsbomb_match_id}
                    className="py-2.5 flex items-center justify-between gap-3"
                  >
                    <div className="min-w-0">
                      <div className="font-medium text-[#F5F6F8] truncate">
                        {/* no final score here: it would spoil the replay */}
                        {item.home_team} <span className="text-[#646B78] mx-1">vs</span> {item.away_team}
                      </div>
                      <div className="text-[11px] text-[#646B78] mt-0.5">
                        {item.stage} · {item.match_date} · #{item.statsbomb_match_id}
                      </div>
                    </div>
                    <button
                      type="button"
                      id={`statsbomb-load-${item.statsbomb_match_id}`}
                      disabled={busy}
                      onClick={() => void handleImportStatsBomb(item)}
                      className="px-3 py-1.5 rounded-full btn-editorial-ghost text-[11px] font-medium shrink-0"
                    >
                      {lang === "vi" ? "Mở trận" : "Load"}
                    </button>
                  </div>
                ))}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </MotionModal>
  );
}
